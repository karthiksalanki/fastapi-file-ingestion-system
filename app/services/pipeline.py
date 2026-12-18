"""Ingestion and page processing.

Phase 1 syncs S3 and, in ONE transaction, records the changes and marks the
affected pages "pending". Phase 2 renders pages that are not "ok", committing
each one. A crash or render failure therefore loses nothing: the next run
picks up whatever is still pending or failed.
"""

import asyncio
import hashlib
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import ConflictError, NotFoundError, RenderError, StorageError
from app.models import FileChange, FileRecord, Page, PageDependency
from app.schemas import IngestionResult, ItemError
from app.services.changes import KnownObject, RemoteObject, diff_inventory
from app.services.dependencies import affected_pages, collect_dependencies
from app.services.mirror import Mirror, is_safe_key
from app.services.renderer import ORIGIN, Renderer
from app.services.s3 import S3Storage

logger = logging.getLogger(__name__)


def _is_page(key: str) -> bool:
    return key.lower().endswith((".html", ".htm"))


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Pipeline:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        storage: S3Storage,
        mirror: Mirror,
        renderer: Renderer,
        concurrency: int = 8,
    ) -> None:
        self._sessions = sessions
        self._storage = storage
        self._mirror = mirror
        self._renderer = renderer
        self._concurrency = concurrency
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def _exclusive(self) -> AsyncIterator[None]:
        # Single-process guard. Several workers would need a database lock.
        if self._lock.locked():
            raise ConflictError("Another ingestion or reprocess is already running")
        async with self._lock:
            yield

    async def run_ingestion(self) -> IngestionResult:
        async with self._exclusive():
            result = IngestionResult(run_id=str(uuid.uuid4()))
            logger.info("ingestion started", extra={"run_id": result.run_id})
            async with self._sessions() as db:
                await self._sync(db, result)
                await self._process_outstanding(db, result)
            logger.info("ingestion finished", extra={"result": result.model_dump(mode="json")})
            return result

    async def reprocess(self, page_id: int) -> Page:
        async with self._exclusive(), self._sessions() as db:
            page = await db.get(Page, page_id)
            if page is None:
                raise NotFoundError(f"Page {page_id} does not exist")
            await self._restore_missing(db)
            await self._process_page(db, page)
            if page.status == "failed":
                raise RenderError(page.error or "Rendering failed")
            return page

    # ---- phase 1: sync -------------------------------------------------

    async def _sync(self, db: AsyncSession, result: IngestionResult) -> None:
        records = {r.s3_key: r for r in await db.scalars(select(FileRecord))}
        async with self._storage.client() as client:
            listing = []
            for obj in await self._storage.list_objects(client):
                if is_safe_key(obj.key):
                    listing.append(obj)
                else:
                    result.errors.append(ItemError(key=obj.key, error="Unsafe key skipped"))

            changes = diff_inventory(
                listing, {k: KnownObject(r.etag, r.is_deleted) for k, r in records.items()}
            )
            # Unchanged files are downloaded only if the local copy was lost.
            missing = [o for o in changes.unchanged if not self._mirror.exists(o.key)]
            downloaded = await self._download_all(
                client, changes.created + changes.updated + missing, result
            )

            changed: set[str] = set()
            groups = (("created", changes.created), ("updated", changes.updated))
            for operation, objects in groups:
                for obj in objects:
                    # A failed download is not recorded, so the next run retries it.
                    if obj.key not in downloaded:
                        continue
                    self._record_change(
                        db, records, obj, operation, downloaded[obj.key], result.run_id
                    )
                    getattr(result, operation).append(obj.key)
                    changed.add(obj.key)

            for key in changes.deleted:
                record = records[key]
                deleted_at = await self._storage.deleted_at(client, key) or _now()
                record.operation, record.is_deleted = "deleted", True
                record.changed_at = deleted_at
                db.add(
                    FileChange(
                        run_id=result.run_id, s3_key=key, operation="deleted",
                        etag=record.etag, changed_at=deleted_at, detected_at=_now(),
                    )
                )
                self._mirror.remove(key)
                result.deleted.append(key)
                changed.add(key)

            result.unchanged_count = len(changes.unchanged)

        await self._invalidate_pages(db, changed, set(result.deleted), result)
        await db.commit()

    async def _download_all(
        self, client: Any, objects: list[RemoteObject], result: IngestionResult
    ) -> dict[str, str | None]:
        """Download into the mirror. Returns {key: version_id} for successes."""
        limit = asyncio.Semaphore(self._concurrency)
        done: dict[str, str | None] = {}

        async def fetch(obj: RemoteObject) -> None:
            async with limit:
                try:
                    body, version_id = await self._storage.download(client, obj.key)
                    await asyncio.to_thread(self._mirror.write, obj.key, body)
                    done[obj.key] = version_id
                except (StorageError, OSError, ValueError) as exc:
                    logger.warning("download failed", extra={"key": obj.key, "error": str(exc)})
                    result.errors.append(ItemError(key=obj.key, error=str(exc)))

        await asyncio.gather(*(fetch(obj) for obj in objects))
        return done

    def _record_change(
        self,
        db: AsyncSession,
        records: dict[str, FileRecord],
        obj: RemoteObject,
        operation: str,
        version_id: str | None,
        run_id: str,
    ) -> None:
        record = records.get(obj.key)
        if record is None:
            record = FileRecord(s3_key=obj.key)
            db.add(record)
        record.etag = obj.etag
        record.version_id = version_id
        record.size = obj.size
        record.last_modified = record.changed_at = obj.last_modified
        record.operation = operation
        record.is_deleted = False
        db.add(
            FileChange(
                run_id=run_id, s3_key=obj.key, operation=operation, etag=obj.etag,
                changed_at=obj.last_modified, detected_at=_now(),
            )
        )

    async def _invalidate_pages(
        self, db: AsyncSession, changed: set[str], deleted: set[str], result: IngestionResult
    ) -> None:
        pages = {p.path: p for p in await db.scalars(select(Page))}
        for path in [p for p in pages if p in deleted]:
            await db.delete(pages.pop(path))
            result.pages_removed.append(path)

        for key in changed - deleted:
            if _is_page(key) and key not in pages:
                pages[key] = Page(
                    path=key, url=f"{ORIGIN}/{key}", status="pending",
                    content="", content_version=0, dependencies=[],
                )
                db.add(pages[key])

        graph = {path: {d.asset_key for d in p.dependencies} for path, p in pages.items()}
        for path in affected_pages(changed, graph):
            pages[path].status = "pending"

    # ---- phase 2: render -----------------------------------------------

    async def _process_outstanding(self, db: AsyncSession, result: IngestionResult) -> None:
        pages = await db.scalars(select(Page).where(Page.status != "ok").order_by(Page.path))
        for page in pages.all():
            await self._process_page(db, page)
            if page.status == "ok":
                result.pages_processed.append(page.path)
            else:
                result.errors.append(ItemError(key=page.path, error=page.error or "failed"))

    async def _process_page(self, db: AsyncSession, page: Page) -> None:
        dependencies: set[str] = set()
        try:
            dependencies = await asyncio.to_thread(
                collect_dependencies, page.path, self._mirror.read_text
            )
            rendered = await self._renderer.render(self._mirror, page.path)
        except Exception as exc:  # one broken page must not stop the others
            logger.exception("page processing failed", extra={"page": page.path})
            page.status = "failed"
            page.error = str(exc)[:2000]
        else:
            dependencies |= rendered.requested
            digest = hashlib.sha256(f"{rendered.title}\n{rendered.content}".encode()).hexdigest()
            if digest != page.content_hash:
                page.content_version += 1
            page.title, page.content, page.content_hash = rendered.title, rendered.content, digest
            page.status, page.error, page.extracted_at = "ok", None, _now()

        self._set_dependencies(page, dependencies - {page.path})
        await db.commit()

    @staticmethod
    def _set_dependencies(page: Page, keys: set[str]) -> None:
        # Keep existing rows: re-inserting the same primary key would conflict.
        existing = {d.asset_key: d for d in page.dependencies}
        page.dependencies = [
            existing.get(key) or PageDependency(asset_key=key)
            for key in sorted(keys)
            if len(key) <= 1024
        ]

    async def _restore_missing(self, db: AsyncSession) -> None:
        """Re-download files if the local workspace was wiped (new container)."""
        keys = await db.scalars(select(FileRecord.s3_key).where(FileRecord.is_deleted.is_(False)))
        missing = [k for k in keys if not self._mirror.exists(k)]
        if not missing:
            return
        async with self._storage.client() as client:
            for key in missing:
                body, _ = await self._storage.download(client, key)
                self._mirror.write(key, body)
