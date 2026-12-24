#!/usr/bin/env bash
# Puts a backup made by backup.sh back into the app. Use it through `make restore`, which
# also stops the app meanwhile and starts it again.
#
#   restore.sh list            show the backups there are
#   restore.sh confirm NAME    check that a backup can be read, and ask before going on
#   restore.sh now NAME        restore it
set -euo pipefail

DATA=${DATA:-/data}
BACKUPS=$DATA/backups
HERE=$(dirname "$0")

fail() {
	echo "$*" >&2
	exit 1
}

list() {
	local folder found=
	for folder in "$BACKUPS"/[0-9]*-[0-9]*-[0-9]*-[0-9]*/; do
		[[ -f $folder/database.dump ]] || continue
		found=yes
		echo "  $(basename "$folder")   $(find "$folder/uploads" -type f | wc -l) documents"
	done
	[[ $found ]] || echo "  There are no backups in data/backups."
}

# Sets `backup` to the folder of the backup with this name.
choose() {
	[[ $1 =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6}$ && -d $BACKUPS/$1 ]] ||
		fail "There is no backup called '$1'. Run make restore to see them."
	backup=$BACKUPS/$1
	pg_restore --list "$backup/database.dump" >/dev/null || fail "This backup can't be read."
}

has_data() {
	[[ $(psql -XAtc "SELECT to_regclass('public.documents') IS NOT NULL") == t ]] || return 1
	[[ $(psql -XAtc "SELECT EXISTS (SELECT FROM documents) OR EXISTS (SELECT FROM conversations)") == t ]]
}

confirm() {
	local answer
	echo "This replaces all documents and chats in the app with those from $1."
	echo "What is in the app now is backed up first."
	read -r -p "Type restore to go on: " answer || true
	[[ $answer == restore ]] || fail "Nothing was changed."
}

restore() {
	local file name sql
	if has_data; then
		# Deletes no old backups this time, since the one being restored may be the oldest.
		BACKUPS_KEPT=100000 bash "$HERE/backup.sh" || fail "The backup of the current data failed. Nothing was changed."
	fi

	# Written out in full first: a dump that turns out to be damaged then changes nothing.
	sql=$(mktemp)
	pg_restore --file="$sql" "$backup/database.dump" || fail "This backup is damaged. Nothing was changed."

	# Files that are already there are the same, because their names are fingerprints of their
	# contents. Files that this backup doesn't know are left alone; the app ignores them.
	mkdir -p "$DATA/uploads" "$DATA/evals"
	for file in "$backup"/uploads/*.*; do
		name=${file##*/}
		[[ -f $file && ! -e $DATA/uploads/$name ]] || continue
		cp "$file" "$DATA/uploads/.$name.part"
		mv "$DATA/uploads/.$name.part" "$DATA/uploads/$name"
	done
	# Test questions are only brought back if they are gone, never replaced.
	if [[ -d $backup/evals ]]; then cp -R --update=none "$backup/evals/." "$DATA/evals/"; fi

	# In one transaction: either all of it is replaced or, after any error, none of it.
	# Emptied first, or tables that are newer than the backup would be left over.
	psql -X --quiet --output=/dev/null --set=ON_ERROR_STOP=1 --single-transaction \
		--command="SET LOCAL lock_timeout = '10s'; SET LOCAL client_min_messages = warning" \
		--command="DROP SCHEMA IF EXISTS jobs CASCADE; DROP SCHEMA public CASCADE" \
		--command="CREATE SCHEMA public AUTHORIZATION pg_database_owner; GRANT USAGE ON SCHEMA public TO PUBLIC" \
		--file="$sql" || fail "Restoring failed. The database is as it was before."
	echo "Restored $1"
}

case ${1:-} in
list) list ;;
confirm)
	choose "${2:-}"
	confirm "$2"
	;;
now)
	choose "${2:-}"
	restore "$2"
	;;
*) fail "Usage: restore.sh list | confirm NAME | now NAME" ;;
esac
