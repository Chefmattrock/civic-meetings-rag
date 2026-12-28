"""Rename chats.anonymous_user_id to user_key and widen for email identities

Revision ID: 003
Revises: 002
Create Date: 2026-08-12

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("chats", "anonymous_user_id", type_=sa.String(255))
    op.alter_column("chats", "anonymous_user_id", new_column_name="user_key")
    op.drop_index("ix_chats_anonymous_user_id", table_name="chats")
    op.create_index("ix_chats_user_key", "chats", ["user_key"])


def downgrade() -> None:
    op.drop_index("ix_chats_user_key", table_name="chats")
    op.alter_column("chats", "user_key", new_column_name="anonymous_user_id")
    op.alter_column("chats", "anonymous_user_id", type_=sa.String(64))
    op.create_index("ix_chats_anonymous_user_id", "chats", ["anonymous_user_id"])
