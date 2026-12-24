#!/usr/bin/env bash
# Copies the database and your files into data/backups, and deletes the oldest copies.
#
#   backup.sh          make a backup now
#   backup.sh watch    make one every night, for as long as this runs
#   backup.sh due      only say, by its exit code, whether it is time for one
#
# Each backup is a folder named after the time it was made:
#   database.dump   everything in the database, for pg_restore
#   uploads/        your documents
#   evals/          test questions and scores
#
# These are on the same disk as the app. They protect you from mistakes, not from losing
# the computer: for that, copy data/backups somewhere else as well.
set -euo pipefail

DATA=${DATA:-/data}
BACKUPS=$DATA/backups
HOUR=03:00
CHECK_SECONDS=${CHECK_SECONDS:-300}
STATUS=/tmp/backup-status # read by the container's health check

# Only folders with this kind of name count as backups, and are ever deleted.
NAME='[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]'

KEEP=${BACKUPS_KEPT:-7}
if ! [[ $KEEP =~ ^[1-9][0-9]*$ ]]; then
	echo "BACKUPS_KEPT must be a whole number from 1, not '$KEEP'" >&2
	exit 1
fi

log() { echo "$(date '+%b %d %H:%M:%S') backup  $*"; }

now() { echo "${NOW:-now}"; } # tests set the clock

backups() { find "$BACKUPS" -mindepth 1 -maxdepth 1 -type d -name "$NAME" | sort; }

copy_uploads() {
	local target=$1 previous=$2 file name
	for file in "$DATA"/uploads/*.*; do
		name=${file##*/}
		[[ -f $file && ! -e $target/$name ]] || continue
		# A file's name is a fingerprint of its contents, so it never changes. One that is in
		# the last backup is shared with it, and takes no more space.
		ln "$previous/uploads/$name" "$target/$name" 2>/dev/null ||
			cp -p "$file" "$target/$name" ||
			[[ ! -e $file ]] || # deleted in the app just now
			return 1
	done
}

backup() (
	umask 077
	mkdir -p "$BACKUPS" || exit 1
	# Never two at once, for example the nightly one and one you asked for.
	exec 9>"$BACKUPS/.lock"
	flock 9

	name=$(date -d "$(now)" +%Y-%m-%d-%H%M%S)
	previous=$(backups | tail -n 1)
	work=$(mktemp -d "$BACKUPS/.unfinished-$name-XXXX") || exit 1
	mkdir "$work/uploads" || exit 1

	# Files both before and after the database: a document deleted or added meanwhile is
	# then never in the database without its file.
	copy_uploads "$work/uploads" "$previous" || exit 1
	pg_dump --format=custom --file="$work/database.dump" || exit 1
	copy_uploads "$work/uploads" "$previous" || exit 1
	pg_restore --list "$work/database.dump" >/dev/null || exit 1
	if [[ -d $DATA/evals ]]; then cp -Rp "$DATA/evals" "$work/evals" || exit 1; fi
	sync "$work/database.dump" || exit 1

	# Only a complete backup gets its real name.
	mv -T "$work" "$BACKUPS/$name" || exit 1
	size=$(du -sh "$BACKUPS/$name" | cut -f1)
	count=$(find "$BACKUPS/$name/uploads" -type f | wc -l)
	log "Saved $name ($size, $count documents)"
	delete_old
)

# Runs only after a new backup is safe, and while no other backup is being made.
delete_old() {
	local old
	# Left behind by a backup that was interrupted.
	find "$BACKUPS" -mindepth 1 -maxdepth 1 -type d -name ".unfinished-$NAME-????" \
		-exec rm -rf -- {} +
	backups | head -n "-$KEEP" | while read -r old; do
		rm -rf -- "${BACKUPS:?}/${old##*/}"
		log "Deleted ${old##*/}, keeping the newest $KEEP"
	done
}

# True if there has been no backup since the last time it was 3 in the morning. That way a
# computer that was asleep or off then makes it as soon as it is back.
is_due() {
	local today last newest
	today=$(date -d "$(now)" +%F)
	last="$today $HOUR"
	if (($(date -d "$(now)" +%s) < $(date -d "$last" +%s))); then
		last="$(date -d "$today -1 day" +%F) $HOUR"
	fi
	last=$(date -d "$last" +%Y-%m-%d-%H%M%S)
	newest=$(backups | tail -n 1)
	[[ ${newest##*/} < $last ]]
}

case ${1:-now} in
now) backup ;;
due) is_due ;;
watch)
	trap 'exit 0' TERM INT
	mkdir -p "$BACKUPS"
	echo ok >"$STATUS"
	log "Making a backup every night at $HOUR $(date +%Z)"
	while true; do
		if is_due; then
			if backup; then
				echo ok >"$STATUS"
			else
				echo failed >"$STATUS"
				log "The backup failed. Trying again soon" >&2
			fi
		fi
		sleep "$CHECK_SECONDS" &
		wait $!
	done
	;;
*)
	echo "Usage: backup.sh [watch|due]" >&2
	exit 2
	;;
esac
