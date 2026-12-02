"""add real-world statement spellings to the merchant rules

Revision ID: a9c3e5d71b42
Revises: d7f2c48a91b3
Create Date: 2026-12-02 10:00:00.000000

Rule matching moved from substring to whole words, which stopped
"PAYMENT THANK YOU-MOBILE" landing in Transport ("mobil") and "NECTAR" in
Transport ("cta"). It also means a brand that banks print as one word or
abbreviate needs that spelling as its own rule: "WHOLEFDS MKT", "TRADER JOE S",
"AMZN Mktp", "EXXONMOBIL", "PG&E", "AT&T", "STEAMGAMES" and so on.

Like d2f81b6c9a37 this carries a FROZEN SNAPSHOT, of the rules it adds, so it
produces the same rows whenever it runs. `tests/test_taxonomy_migration.py`
checks the two snapshots together still equal the canonical YAML.

Idempotent: rules conflict on the unique `pattern` column. The downgrade
removes only the patterns added here.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a9c3e5d71b42"
down_revision: str | None = "d7f2c48a91b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Fingerprint of the whole taxonomy once this migration has run.
TAXONOMY_FINGERPRINT = "a329c9719fa414cfcf9203fd6d50d33e56ec619446ded31cf9eaec7d1027d7f8"

ADDED_MERCHANT_RULES: list[dict] = [
    {
        "pattern": "wholefds",
        "merchant_name": "Wholefds",
        "category_slug": "groceries",
        "priority": 992
    },
    {
        "pattern": "trader joe s",
        "merchant_name": "Trader Joe S",
        "category_slug": "groceries",
        "priority": 988
    },
    {
        "pattern": "mcdonald s",
        "merchant_name": "Mcdonald S",
        "category_slug": "dining",
        "priority": 990
    },
    {
        "pattern": "exxonmobil",
        "merchant_name": "Exxonmobil",
        "category_slug": "transport",
        "priority": 990
    },
    {
        "pattern": "amzn mktp",
        "merchant_name": "Amzn Mktp",
        "category_slug": "shopping",
        "priority": 991
    },
    {
        "pattern": "wal mart",
        "merchant_name": "Wal Mart",
        "category_slug": "shopping",
        "priority": 992
    },
    {
        "pattern": "wm supercenter",
        "merchant_name": "Wm Supercenter",
        "category_slug": "shopping",
        "priority": 986
    },
    {
        "pattern": "apple com bill",
        "merchant_name": "Apple Com Bill",
        "category_slug": "subscriptions",
        "priority": 986
    },
    {
        "pattern": "pg e",
        "merchant_name": "Pg E",
        "category_slug": "utilities",
        "priority": 996
    },
    {
        "pattern": "at t",
        "merchant_name": "At T",
        "category_slug": "utilities",
        "priority": 996
    },
    {
        "pattern": "amc",
        "merchant_name": "Amc",
        "category_slug": "entertainment",
        "priority": 997
    },
    {
        "pattern": "steamgames",
        "merchant_name": "Steamgames",
        "category_slug": "entertainment",
        "priority": 990
    },
    {
        "pattern": "service fee",
        "merchant_name": "Service Fee",
        "category_slug": "fees",
        "priority": 989
    }
]


def upgrade() -> None:
    bind = op.get_bind()
    for rule in ADDED_MERCHANT_RULES:
        bind.execute(
            sa.text(
                """
                INSERT INTO merchant_rules
                    (id, pattern, merchant_name, category_slug, priority,
                     created_at, updated_at)
                VALUES
                    (:id, :pattern, :merchant_name, :category_slug, :priority,
                     NOW(), NOW())
                ON CONFLICT (pattern) DO NOTHING
                """
            ),
            {"id": uuid.uuid4(), **rule},
        )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text("DELETE FROM merchant_rules WHERE pattern = ANY(:patterns)"),
        {"patterns": [rule["pattern"] for rule in ADDED_MERCHANT_RULES]},
    )
