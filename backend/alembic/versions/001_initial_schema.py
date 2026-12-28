"""Initial schema with pgvector

Revision ID: 001
Revises:
Create Date: 2026-06-09

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    jurisdiction_type = postgresql.ENUM(
        "city", "town", "village", "borough", "county", "township",
        name="jurisdictiontype",
        create_type=False,
    )
    discovery_status = postgresql.ENUM(
        "pending", "in_progress", "completed", "no_channel_found", "failed",
        name="discoverystatus",
        create_type=False,
    )
    government_body_type = postgresql.ENUM(
        "city_council", "town_council", "village_council", "borough_council",
        "county_commission", "county_board_of_commissioners", "board_of_supervisors",
        "county_council", "township_board", "select_board", "board_of_aldermen",
        "city_commission",
        name="governmentbodytype",
        create_type=False,
    )
    verification_status = postgresql.ENUM(
        "pending", "verified", "needs_review", "rejected",
        name="verificationstatus",
        create_type=False,
    )
    transcript_status = postgresql.ENUM(
        "pending", "success", "no_captions", "failed",
        name="transcriptstatus",
        create_type=False,
    )
    message_role = postgresql.ENUM("user", "assistant", name="messagerole", create_type=False)

    for enum in (
        jurisdiction_type, discovery_status, government_body_type,
        verification_status, transcript_status, message_role,
    ):
        enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "jurisdictions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("state", sa.String(2), nullable=False),
        sa.Column("fips_code", sa.String(20), nullable=True),
        sa.Column("jurisdiction_type", jurisdiction_type, nullable=False),
        sa.Column("population", sa.Integer(), nullable=True),
        sa.Column("official_website", sa.String(512), nullable=True),
        sa.Column("discovery_status", discovery_status, nullable=False, server_default="pending"),
        sa.Column("discovery_attempted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("name", "state", "fips_code", name="uq_jurisdiction_identity"),
    )
    op.create_index("ix_jurisdictions_discovery_status", "jurisdictions", ["discovery_status"])
    op.create_index("ix_jurisdictions_state", "jurisdictions", ["state"])

    op.create_table(
        "government_bodies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("jurisdiction_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("jurisdictions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("body_type", government_body_type, nullable=False),
        sa.UniqueConstraint("jurisdiction_id", "body_type", name="uq_government_body_per_jurisdiction"),
    )

    op.create_table(
        "youtube_channels",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("channel_id", sa.String(64), unique=True, nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("url", sa.String(512), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("subscriber_count", sa.Integer(), nullable=True),
        sa.Column("video_count", sa.Integer(), nullable=True),
        sa.Column("discovery_method", sa.String(64), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("verification_status", verification_status, nullable=False, server_default="pending"),
        sa.Column("raw_metadata", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_youtube_channels_verification_status", "youtube_channels", ["verification_status"])

    op.create_table(
        "jurisdiction_channels",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("jurisdiction_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("jurisdictions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("youtube_channels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("government_body_type", government_body_type, nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.UniqueConstraint("jurisdiction_id", "channel_id", name="uq_jurisdiction_channel"),
    )

    op.create_table(
        "videos",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("video_id", sa.String(32), unique=True, nullable=False),
        sa.Column("channel_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("youtube_channels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("url", sa.String(512), nullable=False),
        sa.Column("has_transcript", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("transcript_status", transcript_status, nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_videos_transcript_status", "videos", ["transcript_status"])
    op.create_index("ix_videos_published_at", "videos", ["published_at"])

    op.create_table(
        "transcript_segments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("video_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=False),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
    )

    op.create_table(
        "transcript_chunks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("video_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=True),
        sa.Column("search_vector", postgresql.TSVECTOR(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=True),
    )
    op.create_index("ix_transcript_chunks_video_id", "transcript_chunks", ["video_id"])
    op.execute(
        """
        CREATE INDEX ix_transcript_chunks_embedding ON transcript_chunks
        USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
        """
    )
    op.execute(
        "CREATE INDEX ix_transcript_chunks_search_vector ON transcript_chunks USING gin (search_vector)"
    )

    op.create_table(
        "chats",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("anonymous_user_id", sa.String(64), nullable=False),
        sa.Column("title", sa.String(255), nullable=False, server_default="New chat"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_chats_anonymous_user_id", "chats", ["anonymous_user_id"])

    op.create_table(
        "chat_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("chat_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("chats.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", message_role, nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("chat_messages")
    op.drop_table("chats")
    op.drop_table("transcript_chunks")
    op.drop_table("transcript_segments")
    op.drop_table("videos")
    op.drop_table("jurisdiction_channels")
    op.drop_table("youtube_channels")
    op.drop_table("government_bodies")
    op.drop_table("jurisdictions")

    for name in (
        "messagerole", "transcriptstatus", "verificationstatus",
        "governmentbodytype", "discoverystatus", "jurisdictiontype",
    ):
        op.execute(f"DROP TYPE IF EXISTS {name}")
