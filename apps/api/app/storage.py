"""Picks where uploaded files are kept: in R2 once it is set up in .env, or else in a folder.

To copy the files in the folder to R2: python -m app.storage
"""

import asyncio

from app.files import Files, FilesError, LocalFiles
from app.r2 import R2Files, Signer
from app.settings import get_settings


def get_files() -> Files:
    settings = get_settings()
    account, key_id = settings.r2_account_id, settings.r2_access_key_id
    secret, bucket = settings.r2_secret_access_key, settings.r2_bucket
    if account and key_id and secret and bucket:
        return R2Files(account, bucket, Signer(key_id, secret.get_secret_value()))
    if account or key_id or secret:
        # Falling back to the folder would hide files, or leave them where they can get lost.
        raise FilesError("R2 is only partly set up. Fill in all four R2 settings in .env.")
    return LocalFiles(settings.uploads_dir)


async def _main() -> None:
    files = get_files()
    if isinstance(files, LocalFiles):
        raise FilesError("R2 isn't set up. Fill in the R2 settings in .env.")
    copied = there = 0
    for path in sorted(get_settings().uploads_dir.glob("[!.]*.*")):
        if await files.exists(path.name):
            there += 1
            continue
        with path.open("rb") as source:
            await files.save(path.name, source)
        copied += 1
    print(f"Copied {copied} files to R2. {there} were already there.")


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except FilesError as error:
        raise SystemExit(str(error)) from None
