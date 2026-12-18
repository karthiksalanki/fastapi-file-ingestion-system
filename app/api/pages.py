from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_pipeline
from app.errors import NotFoundError
from app.models import Page
from app.schemas import PageDetail, PageSummary
from app.services.pipeline import Pipeline

router = APIRouter(prefix="/pages", tags=["pages"])

PageId = Path(ge=1)


def _detail(page: Page) -> PageDetail:
    return PageDetail(
        **PageSummary.model_validate(page).model_dump(),
        content=page.content,
        error=page.error,
        dependencies=sorted(d.asset_key for d in page.dependencies),
    )


@router.get("", response_model=list[PageSummary])
async def list_pages(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[Page]:
    return list(await db.scalars(select(Page).order_by(Page.path).limit(limit).offset(offset)))


@router.get("/{page_id}", response_model=PageDetail)
async def get_page(page_id: int = PageId, db: AsyncSession = Depends(get_db)) -> PageDetail:
    page = await db.get(Page, page_id)
    if page is None:
        raise NotFoundError(f"Page {page_id} does not exist")
    return _detail(page)


@router.post("/{page_id}/reprocess", response_model=PageDetail)
async def reprocess_page(
    page_id: int = PageId, pipeline: Pipeline = Depends(get_pipeline)
) -> PageDetail:
    return _detail(await pipeline.reprocess(page_id))
