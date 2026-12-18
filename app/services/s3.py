"""Async S3 access. Every failure is reported as StorageError."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import aioboto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import Settings
from app.errors import StorageError
from app.services.changes import RemoteObject


class S3Storage:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._session = aioboto3.Session()

    @asynccontextmanager
    async def client(self) -> AsyncIterator[Any]:
        settings = self._settings
        config = Config(
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=5,
            read_timeout=30,
        )
        try:
            async with self._session.client(
                "s3",
                endpoint_url=settings.s3_endpoint_url,
                region_name=settings.aws_region,
                aws_access_key_id=settings.aws_access_key_id,
                aws_secret_access_key=settings.aws_secret_access_key,
                config=config,
            ) as client:
                yield client
        except (BotoCoreError, ClientError) as exc:
            raise StorageError(f"S3 request failed: {exc}") from exc

    async def list_objects(self, client: Any) -> list[RemoteObject]:
        """Full paginated listing. Any failed page raises, so a partial
        listing can never be mistaken for deletions."""
        objects: list[RemoteObject] = []
        try:
            paginator = client.get_paginator("list_objects_v2")
            async for page in paginator.paginate(Bucket=self._settings.s3_bucket):
                for item in page.get("Contents", []):
                    if item["Key"].endswith("/"):  # folder placeholder
                        continue
                    objects.append(
                        RemoteObject(
                            key=item["Key"],
                            etag=item["ETag"].strip('"'),
                            last_modified=item["LastModified"],
                            size=item["Size"],
                        )
                    )
        except (BotoCoreError, ClientError) as exc:
            raise StorageError(f"Could not list bucket: {exc}") from exc
        return objects

    async def download(self, client: Any, key: str) -> tuple[bytes, str | None]:
        """Return the object body and its version id (if versioning is on)."""
        try:
            response = await client.get_object(Bucket=self._settings.s3_bucket, Key=key)
            if response["ContentLength"] > self._settings.max_file_size_bytes:
                raise StorageError(f"Object is larger than the size limit: {key}")
            body = await response["Body"].read()
        except (BotoCoreError, ClientError, TimeoutError, OSError) as exc:
            raise StorageError(f"Could not download {key}: {exc}") from exc
        version_id = response.get("VersionId")
        return body, None if version_id == "null" else version_id

    async def deleted_at(self, client: Any, key: str) -> datetime | None:
        """Exact deletion time from the delete marker of a versioned bucket.

        Returns None when unavailable; the caller then uses the detection time.
        """
        try:
            response = await client.list_object_versions(
                Bucket=self._settings.s3_bucket, Prefix=key
            )
        except (BotoCoreError, ClientError):
            return None
        for marker in response.get("DeleteMarkers", []):
            if marker["Key"] == key and marker["IsLatest"]:
                return marker["LastModified"]
        return None
