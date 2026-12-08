"""Agrega modalidad de trabajo y puntaje de relevancia.

Revision ID: 0002_work_mode_relevance
Revises: 0001_initial
Create Date: 2026-12-08
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_work_mode_relevance"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "opportunities",
        sa.Column(
            "work_mode",
            sa.String(length=16),
            nullable=False,
            server_default="desconocido",
        ),
    )
    op.add_column(
        "opportunities",
        sa.Column(
            "relevance_score",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_index(
        "ix_opportunities_relevance_score",
        "opportunities",
        ["relevance_score"],
    )


def downgrade() -> None:
    op.drop_index("ix_opportunities_relevance_score", table_name="opportunities")
    with op.batch_alter_table("opportunities") as batch:
        batch.drop_column("relevance_score")
        batch.drop_column("work_mode")
