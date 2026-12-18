"""API request and response models."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Operation = Literal["created", "updated", "deleted"]


class ItemError(BaseModel):
    key: str
    error: str


class IngestionResult(BaseModel):
    run_id: str
    created: list[str] = Field(default_factory=list)
    updated: list[str] = Field(default_factory=list)
    deleted: list[str] = Field(default_factory=list)
    unchanged_count: int = 0
    pages_processed: list[str] = Field(default_factory=list)
    pages_removed: list[str] = Field(default_factory=list)
    errors: list[ItemError] = Field(default_factory=list)


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    s3_key: str
    etag: str
    version_id: str | None
    size: int
    last_modified: datetime
    operation: Operation
    changed_at: datetime
    is_deleted: bool


class PageSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    url: str
    title: str | None
    status: Literal["pending", "ok", "failed"]
    content_hash: str | None
    content_version: int
    extracted_at: datetime | None


class PageDetail(PageSummary):
    content: str
    error: str | None
    dependencies: list[str]
