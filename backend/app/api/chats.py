import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Identity, get_current_identity
from app.db.models import Chat, ChatMessage
from app.db.session import get_db

router = APIRouter()


class ChatCreate(BaseModel):
    title: str = Field(default="New chat", max_length=255)


class ChatUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=255)


class ChatOut(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    citations: list | None
    created_at: datetime

    model_config = {"from_attributes": True}


@router.get("/chats", response_model=list[ChatOut])
async def list_chats(
    db: AsyncSession = Depends(get_db),
    identity: Identity = Depends(get_current_identity),
):
    result = await db.execute(
        select(Chat)
        .where(Chat.user_key == identity.key)
        .order_by(Chat.updated_at.desc())
    )
    return result.scalars().all()


@router.post("/chats", response_model=ChatOut)
async def create_chat(
    body: ChatCreate,
    db: AsyncSession = Depends(get_db),
    identity: Identity = Depends(get_current_identity),
):
    chat = Chat(
        id=uuid.uuid4(),
        user_key=identity.key,
        title=body.title,
    )
    db.add(chat)
    await db.flush()
    await db.refresh(chat)
    return chat


@router.patch("/chats/{chat_id}", response_model=ChatOut)
async def update_chat(
    chat_id: uuid.UUID,
    body: ChatUpdate,
    db: AsyncSession = Depends(get_db),
    identity: Identity = Depends(get_current_identity),
):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_key != identity.key:
        raise HTTPException(status_code=404, detail="Chat not found")
    chat.title = body.title
    chat.updated_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(chat)
    return chat


@router.delete("/chats/{chat_id}", status_code=204)
async def delete_chat(
    chat_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    identity: Identity = Depends(get_current_identity),
):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_key != identity.key:
        raise HTTPException(status_code=404, detail="Chat not found")
    await db.delete(chat)
    await db.flush()
    return Response(status_code=204)


@router.get("/chats/{chat_id}/messages", response_model=list[MessageOut])
async def get_messages(
    chat_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    identity: Identity = Depends(get_current_identity),
):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_key != identity.key:
        raise HTTPException(status_code=404, detail="Chat not found")

    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.chat_id == chat_id)
        .order_by(ChatMessage.created_at)
    )
    messages = result.scalars().all()
    return [
        MessageOut(
            id=m.id,
            role=m.role.value,
            content=m.content,
            citations=m.citations,
            created_at=m.created_at,
        )
        for m in messages
    ]
