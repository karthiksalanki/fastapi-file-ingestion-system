"""Database tables. Keep in step with migrations/versions."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, UTCDateTime


class FileRecord(Base):
    """Current state of every object ever seen (deleted ones are kept)."""

    __tablename__ = "files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    s3_key: Mapped[str] = mapped_column(String(1024), unique=True)
    etag: Mapped[str] = mapped_column(String(128))
    version_id: Mapped[str | None] = mapped_column(String(1024))
    size: Mapped[int] = mapped_column(BigInteger)
    last_modified: Mapped[datetime] = mapped_column(UTCDateTime)
    operation: Mapped[str] = mapped_column(String(16))  # created | updated | deleted
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)


class FileChange(Base):
    """Append-only history. A row is written only when something changed."""

    __tablename__ = "file_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(36))
    s3_key: Mapped[str] = mapped_column(String(1024), index=True)
    operation: Mapped[str] = mapped_column(String(16))
    etag: Mapped[str] = mapped_column(String(128))
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    path: Mapped[str] = mapped_column(String(1024), unique=True)
    url: Mapped[str] = mapped_column(String(2048))
    title: Mapped[str | None] = mapped_column(String(1024))
    content: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str | None] = mapped_column(String(64))
    content_version: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | ok | failed
    error: Mapped[str | None] = mapped_column(Text)
    extracted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    dependencies: Mapped[list["PageDependency"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin"
    )


class PageDependency(Base):
    __tablename__ = "page_dependencies"

    page_id: Mapped[int] = mapped_column(
        ForeignKey("pages.id", ondelete="CASCADE"), primary_key=True
    )
    asset_key: Mapped[str] = mapped_column(String(1024), primary_key=True, index=True)
