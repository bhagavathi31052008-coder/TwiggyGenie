"""Ensure one cart per user"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7a1f2e3d4b5"
down_revision: Union[str, Sequence[str], None] = "c61d09a4f2b1"
branch_labels = None
depends_on = None

INDEX_NAME = "ix_carts_user_id"


def _unique_user_constraint(bind) -> bool:
    inspector = sa.inspect(bind)
    try:
        constraints = inspector.get_unique_constraints("carts")
    except NotImplementedError:
        return False
    return any(list(constraint.get("column_names", [])) == ["user_id"] for constraint in constraints)


def upgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(sa.text(
        "SELECT user_id FROM carts GROUP BY user_id HAVING COUNT(*) > 1"
    )).all()
    if duplicates:
        raise RuntimeError(
            "Cannot enforce one cart per user: duplicate carts exist. "
            f"user_ids={[row[0] for row in duplicates[:20]]}. "
            "No schema or data changes were made."
        )
    indexes = sa.inspect(bind).get_indexes("carts")
    if any(index["name"] == INDEX_NAME and index.get("unique") for index in indexes):
        return
    if _unique_user_constraint(bind):
        return
    if any(index["name"] == INDEX_NAME for index in indexes):
        op.drop_index(INDEX_NAME, table_name="carts")
    op.create_index(op.f(INDEX_NAME), "carts", ["user_id"], unique=True)


def downgrade() -> None:
    """This safety constraint is forward-only; dropping it would remove the guarantee."""
    return