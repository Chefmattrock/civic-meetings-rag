import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Identity, get_current_identity
from app.config import Settings, get_settings
from app.db.models import Chat, ChatMessage, MessageRole
from app.db.session import async_session_factory, get_db
from app.rag.retriever import hybrid_retrieve
from app.rag.synthesizer import build_citations, stream_answer, synthesize_answer

router = APIRouter()

# Sentinel queries_used/queries_remaining value for bypass-listed identities —
# they're not counted at all, so there's nothing meaningful to report.
UNLIMITED = -1


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    chat_id: uuid.UUID | None = None


class CitationOut(BaseModel):
    city: str
    state: str
    government_body: str | None = None
    summary: str
    video_title: str | None = None
    channel_url: str | None = None
    video_url: str | None = None
    video_url_ts: str | None = None
    timestamp: str | None = None
    excerpt: str | None = None


class ChatResponse(BaseModel):
    chat_id: uuid.UUID
    answer: str
    citations: list[CitationOut]
    queries_used: int
    queries_remaining: int


def _auto_title(message: str) -> str:
    title = message.strip().split("\n")[0]
    return (title[:60] + "…") if len(title) > 60 else title


async def _resolve_chat(
    db: AsyncSession,
    chat_id: uuid.UUID | None,
    user_key: str,
    message: str,
) -> Chat:
    if chat_id:
        chat = await db.get(Chat, chat_id)
        if not chat or chat.user_key != user_key:
            raise HTTPException(status_code=404, detail="Chat not found")
        return chat
    chat = Chat(
        id=uuid.uuid4(),
        user_key=user_key,
        title=_auto_title(message),
    )
    db.add(chat)
    await db.flush()
    return chat


def _is_bypassed(identity: Identity, settings: Settings) -> bool:
    """The query-limit bypass needs a verified email; the key's text alone is not enough."""
    return identity.verified_email and identity.key.lower() in settings.bypass_emails()


async def _count_user_queries(db: AsyncSession, user_key: str) -> int:
    result = await db.execute(
        select(func.count(ChatMessage.id))
        .join(Chat, Chat.id == ChatMessage.chat_id)
        .where(Chat.user_key == user_key, ChatMessage.role == MessageRole.user)
    )
    return result.scalar_one()


@router.post("/chat", response_model=ChatResponse)
async def send_message(
    body: ChatRequest,
    db: AsyncSession = Depends(get_db),
    identity: Identity = Depends(get_current_identity),
):
    settings = get_settings()
    user_key = identity.key
    bypassed = _is_bypassed(identity, settings)
    if not bypassed:
        used = await _count_user_queries(db, user_key)
        if used >= settings.query_limit:
            raise HTTPException(
                status_code=402,
                detail={
                    "message": "Query limit reached",
                    "queries_used": used,
                    "queries_remaining": 0,
                    "limit": settings.query_limit,
                },
            )

    chat = await _resolve_chat(db, body.chat_id, user_key, body.message)

    db.add(
        ChatMessage(
            id=uuid.uuid4(),
            chat_id=chat.id,
            role=MessageRole.user,
            content=body.message,
        )
    )

    chunks = await hybrid_retrieve(db, body.message)
    answer, citations = await synthesize_answer(body.message, chunks)

    db.add(
        ChatMessage(
            id=uuid.uuid4(),
            chat_id=chat.id,
            role=MessageRole.assistant,
            content=answer,
            citations=citations,
        )
    )
    if chat.title == "New chat":
        chat.title = _auto_title(body.message)
    chat.updated_at = datetime.now(UTC)
    await db.flush()

    if bypassed:
        queries_used, queries_remaining = UNLIMITED, UNLIMITED
    else:
        queries_used = used + 1
        queries_remaining = max(0, settings.query_limit - queries_used)

    return ChatResponse(
        chat_id=chat.id,
        answer=answer,
        citations=[CitationOut(**c) for c in citations],
        queries_used=queries_used,
        queries_remaining=queries_remaining,
    )


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/chat/stream")
async def stream_message(
    body: ChatRequest,
    identity: Identity = Depends(get_current_identity),
):
    settings = get_settings()
    user_key = identity.key
    bypassed = _is_bypassed(identity, settings)

    # Persist the chat + user message up front so the conversation survives even
    # if the client disconnects mid-stream.
    async with async_session_factory() as db:
        if not bypassed:
            used = await _count_user_queries(db, user_key)
            if used >= settings.query_limit:

                async def limit_stream() -> AsyncIterator[str]:
                    yield _sse(
                        "limit_reached",
                        {"queries_used": used, "limit": settings.query_limit},
                    )

                return StreamingResponse(
                    limit_stream(),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "Connection": "keep-alive",
                        "X-Accel-Buffering": "no",
                    },
                )

        chat = await _resolve_chat(db, body.chat_id, user_key, body.message)
        chat_id = chat.id
        db.add(
            ChatMessage(
                id=uuid.uuid4(),
                chat_id=chat_id,
                role=MessageRole.user,
                content=body.message,
            )
        )
        if chat.title == "New chat":
            chat.title = _auto_title(body.message)
        chat.updated_at = datetime.now(UTC)
        await db.commit()

    if bypassed:
        queries_used, queries_remaining = UNLIMITED, UNLIMITED
    else:
        queries_used = used + 1
        queries_remaining = max(0, settings.query_limit - queries_used)

    async def event_stream() -> AsyncIterator[str]:
        async with async_session_factory() as db:
            chunks = await hybrid_retrieve(db, body.message)
        citations = build_citations(chunks)

        yield _sse(
            "meta",
            {
                "chat_id": str(chat_id),
                "citations": citations,
                "queries_used": queries_used,
                "queries_remaining": queries_remaining,
            },
        )

        parts: list[str] = []
        async for token in stream_answer(body.message, chunks):
            parts.append(token)
            yield _sse("token", {"text": token})

        answer = "".join(parts)
        async with async_session_factory() as db:
            db.add(
                ChatMessage(
                    id=uuid.uuid4(),
                    chat_id=chat_id,
                    role=MessageRole.assistant,
                    content=answer,
                    citations=citations,
                )
            )
            await db.commit()

        yield _sse("done", {"chat_id": str(chat_id)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
