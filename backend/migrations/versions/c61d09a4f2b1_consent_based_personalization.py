"""Add opt-in soft preference memory.

Revision ID: c61d09a4f2b1
Revises: 4a949baa95e4
Create Date: 2026-12-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c61d09a4f2b1"
down_revision: Union[str, Sequence[str], None] = "4a949baa95e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("personalization_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("favorite_cuisines", sa.JSON(), nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    op.drop_column("users", "favorite_cuisines")
    op.drop_column("users", "personalization_enabled")
