from fastapi import APIRouter, Depends

from app.api.deps import get_pipeline
from app.schemas import IngestionResult
from app.services.pipeline import Pipeline

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


@router.post("/run", response_model=IngestionResult)
async def run_ingestion(pipeline: Pipeline = Depends(get_pipeline)) -> IngestionResult:
    """Sync the bucket and reprocess only the affected pages."""
    return await pipeline.run_ingestion()
