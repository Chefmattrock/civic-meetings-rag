import enum
import uuid
from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class JurisdictionType(str, enum.Enum):
    city = "city"
    town = "town"
    village = "village"
    borough = "borough"
    county = "county"
    township = "township"


class DiscoveryStatus(str, enum.Enum):
    pending = "pending"
    in_progress = "in_progress"
    completed = "completed"
    no_channel_found = "no_channel_found"
    failed = "failed"


class GovernmentBodyType(str, enum.Enum):
    city_council = "city_council"
    town_council = "town_council"
    village_council = "village_council"
    borough_council = "borough_council"
    county_commission = "county_commission"
    county_board_of_commissioners = "county_board_of_commissioners"
    board_of_supervisors = "board_of_supervisors"
    county_council = "county_council"
    township_board = "township_board"
    select_board = "select_board"
    board_of_aldermen = "board_of_aldermen"
    city_commission = "city_commission"


class VerificationStatus(str, enum.Enum):
    pending = "pending"
    verified = "verified"
    needs_review = "needs_review"
    rejected = "rejected"


class TranscriptStatus(str, enum.Enum):
    pending = "pending"
    success = "success"
    no_captions = "no_captions"
    failed = "failed"


class MessageRole(str, enum.Enum):
    user = "user"
    assistant = "assistant"


class Jurisdiction(Base):
    __tablename__ = "jurisdictions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    state: Mapped[str] = mapped_column(String(2), nullable=False)
    fips_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    jurisdiction_type: Mapped[JurisdictionType] = mapped_column(Enum(JurisdictionType), nullable=False)
    population: Mapped[int | None] = mapped_column(Integer, nullable=True)
    official_website: Mapped[str | None] = mapped_column(String(512), nullable=True)
    discovery_status: Mapped[DiscoveryStatus] = mapped_column(
        Enum(DiscoveryStatus), default=DiscoveryStatus.pending, nullable=False
    )
    discovery_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    government_bodies: Mapped[list["GovernmentBody"]] = relationship(back_populates="jurisdiction")
    channel_links: Mapped[list["JurisdictionChannel"]] = relationship(back_populates="jurisdiction")

    __table_args__ = (
        UniqueConstraint("name", "state", "fips_code", name="uq_jurisdiction_identity"),
        Index("ix_jurisdictions_discovery_status", "discovery_status"),
        Index("ix_jurisdictions_state", "state"),
    )


class GovernmentBody(Base):
    __tablename__ = "government_bodies"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    jurisdiction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jurisdictions.id", ondelete="CASCADE"), nullable=False
    )
    body_type: Mapped[GovernmentBodyType] = mapped_column(Enum(GovernmentBodyType), nullable=False)

    jurisdiction: Mapped["Jurisdiction"] = relationship(back_populates="government_bodies")

    __table_args__ = (
        UniqueConstraint("jurisdiction_id", "body_type", name="uq_government_body_per_jurisdiction"),
    )


class YoutubeChannel(Base):
    __tablename__ = "youtube_channels"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    channel_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    subscriber_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    video_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discovery_method: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus), default=VerificationStatus.pending, nullable=False
    )
    raw_metadata: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    jurisdiction_links: Mapped[list["JurisdictionChannel"]] = relationship(back_populates="channel")
    videos: Mapped[list["Video"]] = relationship(back_populates="channel")

    __table_args__ = (Index("ix_youtube_channels_verification_status", "verification_status"),)


class JurisdictionChannel(Base):
    """Many-to-many: jurisdictions can share one channel."""

    __tablename__ = "jurisdiction_channels"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    jurisdiction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jurisdictions.id", ondelete="CASCADE"), nullable=False
    )
    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("youtube_channels.id", ondelete="CASCADE"), nullable=False
    )
    government_body_type: Mapped[GovernmentBodyType | None] = mapped_column(
        Enum(GovernmentBodyType), nullable=True
    )
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    jurisdiction: Mapped["Jurisdiction"] = relationship(back_populates="channel_links")
    channel: Mapped["YoutubeChannel"] = relationship(back_populates="jurisdiction_links")

    __table_args__ = (
        UniqueConstraint("jurisdiction_id", "channel_id", name="uq_jurisdiction_channel"),
    )


class Video(Base):
    __tablename__ = "videos"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    video_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("youtube_channels.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    has_transcript: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    transcript_status: Mapped[TranscriptStatus] = mapped_column(
        Enum(TranscriptStatus), default=TranscriptStatus.pending, nullable=False
    )
    duration_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    transcript_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    channel: Mapped["YoutubeChannel"] = relationship(back_populates="videos")
    segments: Mapped[list["TranscriptSegment"]] = relationship(back_populates="video")
    chunks: Mapped[list["TranscriptChunk"]] = relationship(back_populates="video")

    __table_args__ = (
        Index("ix_videos_transcript_status", "transcript_status"),
        Index("ix_videos_published_at", "published_at"),
    )


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    video_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("videos.id", ondelete="CASCADE"), nullable=False
    )
    start_sec: Mapped[float] = mapped_column(Float, nullable=False)
    end_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    video: Mapped["Video"] = relationship(back_populates="segments")


class TranscriptChunk(Base):
    __tablename__ = "transcript_chunks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    video_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("videos.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding = mapped_column(Vector(1536), nullable=True)
    search_vector = mapped_column(TSVECTOR, nullable=True)
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSONB, nullable=True)

    video: Mapped["Video"] = relationship(back_populates="chunks")

    __table_args__ = (
        Index("ix_transcript_chunks_video_id", "video_id"),
        Index(
            "ix_transcript_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_transcript_chunks_search_vector", "search_vector", postgresql_using="gin"),
    )


class Chat(Base):
    __tablename__ = "chats"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_key: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(255), default="New chat", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # The foreign key is ON DELETE CASCADE, so deleting a chat must leave its messages to the
    # database. Without passive_deletes the ORM first tries to set chat_messages.chat_id to NULL,
    # which the NOT NULL constraint rejects (a 500 from DELETE /api/chats/{id}).
    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="chat",
        order_by="ChatMessage.created_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (Index("ix_chats_user_key", "user_key"),)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    chat_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chats.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[MessageRole] = mapped_column(Enum(MessageRole), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    chat: Mapped["Chat"] = relationship(back_populates="messages")


class AccessRequest(Base):
    """One claimed "request access" email per identity per UTC day.

    The row is the throttle: a request may send its email only if its INSERT for
    (user_key, requested_on) succeeds, and the row count for a day is the global cap.
    See app/api/request_access.py.
    """

    __tablename__ = "access_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_key: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_on: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_key", "requested_on", name="uq_access_requests_user_day"),
        Index("ix_access_requests_requested_on", "requested_on"),
    )
