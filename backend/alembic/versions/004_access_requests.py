"""Add access_requests, the throttle state for POST /api/request-access

Revision ID: 004
Revises: 003
Create Date: 2026-12-10

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "access_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_key", sa.String(length=255), nullable=False),
        sa.Column("requested_on", sa.Date(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_key", "requested_on", name="uq_access_requests_user_day"),
    )
    op.create_index("ix_access_requests_requested_on", "access_requests", ["requested_on"])


def downgrade() -> None:
    op.drop_index("ix_access_requests_requested_on", table_name="access_requests")
    op.drop_table("access_requests")
