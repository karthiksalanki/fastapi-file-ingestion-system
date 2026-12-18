"""Initial schema."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "files",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("s3_key", sa.String(1024), nullable=False, unique=True),
        sa.Column("etag", sa.String(128), nullable=False),
        sa.Column("version_id", sa.String(1024)),
        sa.Column("size", sa.BigInteger, nullable=False),
        sa.Column("last_modified", sa.DateTime, nullable=False),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("changed_at", sa.DateTime, nullable=False),
        sa.Column("is_deleted", sa.Boolean, nullable=False),
    )
    op.create_index("ix_files_changed_at", "files", ["changed_at"])
    op.create_table(
        "file_changes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("s3_key", sa.String(1024), nullable=False),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("etag", sa.String(128), nullable=False),
        sa.Column("changed_at", sa.DateTime, nullable=False),
        sa.Column("detected_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_file_changes_s3_key", "file_changes", ["s3_key"])
    op.create_index("ix_file_changes_changed_at", "file_changes", ["changed_at"])
    op.create_table(
        "pages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("path", sa.String(1024), nullable=False, unique=True),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("title", sa.String(1024)),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("content_hash", sa.String(64)),
        sa.Column("content_version", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.Text),
        sa.Column("extracted_at", sa.DateTime),
    )
    op.create_table(
        "page_dependencies",
        sa.Column(
            "page_id", sa.Integer,
            sa.ForeignKey("pages.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column("asset_key", sa.String(1024), primary_key=True),
    )
    op.create_index("ix_page_dependencies_asset_key", "page_dependencies", ["asset_key"])


def downgrade() -> None:
    for table in ("page_dependencies", "pages", "file_changes", "files"):
        op.drop_table(table)
