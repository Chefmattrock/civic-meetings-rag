"""Add duration_sec and transcript_attempts to videos

Revision ID: 002
Revises: 001
Create Date: 2026-06-09

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("videos", sa.Column("duration_sec", sa.Integer(), nullable=True))
    op.add_column(
        "videos",
        sa.Column("transcript_attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_index("ix_videos_duration_sec", "videos", ["duration_sec"])


def downgrade() -> None:
    op.drop_index("ix_videos_duration_sec", table_name="videos")
    op.drop_column("videos", "transcript_attempts")
    op.drop_column("videos", "duration_sec")
