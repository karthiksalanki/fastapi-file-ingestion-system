from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.models import FileRecord
from app.schemas import FileOut, Operation

router = APIRouter(prefix="/files", tags=["files"])


@router.get("", response_model=list[FileOut])
async def list_files(
    request: Request,
    operation: Operation | None = None,
    recent_only: bool = Query(False, description="Only changes inside the 24 hour window"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[FileRecord]:
    query = select(FileRecord).order_by(FileRecord.s3_key).limit(limit).offset(offset)
    if operation:
        query = query.where(FileRecord.operation == operation)
    if recent_only:
        hours = request.app.state.settings.change_window_hours
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        query = query.where(FileRecord.changed_at >= since)
    return list(await db.scalars(query))
