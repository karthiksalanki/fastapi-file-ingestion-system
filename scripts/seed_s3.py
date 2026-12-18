"""Manage the demo bucket (works the same on Windows, macOS and Linux).

    python -m scripts.seed_s3                              upload sample_site/
    python -m scripts.seed_s3 append css/products.css "/* v2 */"
    python -m scripts.seed_s3 delete about.html
"""

import argparse
import asyncio
import mimetypes
from pathlib import Path

from botocore.exceptions import ClientError

from app.config import Settings, get_settings
from app.services.s3 import S3Storage

SITE = Path(__file__).resolve().parents[1] / "sample_site"


async def seed(settings: Settings, source: Path = SITE) -> int:
    async with S3Storage(settings).client() as s3:
        options = {}
        if settings.aws_region != "us-east-1":
            options["CreateBucketConfiguration"] = {"LocationConstraint": settings.aws_region}
        try:
            await s3.create_bucket(Bucket=settings.s3_bucket, **options)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
                raise
        # Versioning provides delete markers with exact deletion times.
        await s3.put_bucket_versioning(
            Bucket=settings.s3_bucket, VersioningConfiguration={"Status": "Enabled"}
        )
        files = [p for p in source.rglob("*") if p.is_file() and p.name != "LICENSE.txt"]
        for path in files:
            await s3.put_object(
                Bucket=settings.s3_bucket,
                Key=path.relative_to(source).as_posix(),
                Body=path.read_bytes(),
                ContentType=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
            )
        return len(files)


async def append(settings: Settings, key: str, text: str) -> None:
    storage = S3Storage(settings)
    async with storage.client() as s3:
        body, _ = await storage.download(s3, key)
        await s3.put_object(
            Bucket=settings.s3_bucket,
            Key=key,
            Body=body + f"\n{text}\n".encode(),
            ContentType=mimetypes.guess_type(key)[0] or "application/octet-stream",
        )


async def delete(settings: Settings, key: str) -> None:
    async with S3Storage(settings).client() as s3:
        await s3.delete_object(Bucket=settings.s3_bucket, Key=key)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    append_parser = commands.add_parser("append")
    append_parser.add_argument("key")
    append_parser.add_argument("text")
    commands.add_parser("delete").add_argument("key")
    args = parser.parse_args()
    settings = get_settings()

    if args.command == "append":
        asyncio.run(append(settings, args.key, args.text))
    elif args.command == "delete":
        asyncio.run(delete(settings, args.key))
    else:
        print(f"Uploaded {asyncio.run(seed(settings))} files to {settings.s3_bucket}")


if __name__ == "__main__":
    main()
