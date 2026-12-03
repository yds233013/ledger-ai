"""let the uploader choose which account a file belongs to

Revision ID: b4d2e6f81c35
Revises: a9c3e5d71b42
Create Date: 2026-12-03 01:00:00.000000

Every import used to land in the file's own account column or, failing that,
the user's first account: an Amex statement became "Everyday Checking". The
upload now records the account the user picked or created.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4d2e6f81c35"
down_revision: str | None = "a9c3e5d71b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("uploads", sa.Column("account_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_uploads_account_id", "uploads", "accounts", ["account_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_uploads_account_id", "uploads", ["account_id"])


def downgrade() -> None:
    op.drop_index("ix_uploads_account_id", table_name="uploads")
    op.drop_constraint("fk_uploads_account_id", "uploads", type_="foreignkey")
    op.drop_column("uploads", "account_id")
