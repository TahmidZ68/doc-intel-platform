"""Initial 15-table versioned schema with pgvector, FTS, and append-only triggers.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-02
"""
from alembic import op
from app.db.base import Base
from app.db.models import POSTGRES_APPEND_ONLY_SQL
import app.db.models  # noqa: F401

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    Base.metadata.create_all(bind=bind)
    if bind.dialect.name == "postgresql":
        op.execute(POSTGRES_APPEND_ONLY_SQL)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
