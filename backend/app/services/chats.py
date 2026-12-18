"""Browser-scoped chat ownership; raw credentials are never persisted."""
import hashlib
import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChatSession
from app.schemas.chats import ChatPage, ChatSummary

CHAT_KEY_HEADER = 'X-CodeTrail-Chat-Key'


def chat_digest(key: str | None) -> str | None:
    # Exactly 32 random bytes encoded as lowercase hex by the browser.
    if not key or re.fullmatch(r'[0-9a-f]{64}', key) is None:
        return None
    return hashlib.sha256(bytes.fromhex(key)).hexdigest()


def require_chat_digest(key: str | None) -> str:
    digest = chat_digest(key)
    if digest is None:
        raise HTTPException(401, 'A valid browser chat key is required')
    return digest


def owned_chat(db: Session, chat_id: UUID, digest: str | None, snapshot_id: UUID | None = None) -> ChatSession:
    if digest is None:
        raise HTTPException(404, 'Chat not found')
    query = select(ChatSession).where(ChatSession.id == chat_id, ChatSession.owner_key_hash == digest)
    if snapshot_id is not None:
        query = query.where(ChatSession.snapshot_id == snapshot_id)
    chat = db.scalar(query)
    if chat is None:
        raise HTTPException(404, 'Chat not found')
    return chat


def list_chats(db: Session, digest: str, offset: int, limit: int) -> ChatPage:
    rows = db.scalars(select(ChatSession).where(ChatSession.owner_key_hash == digest)
                      .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
                      .offset(offset).limit(limit + 1)).all()
    return ChatPage(items=[ChatSummary.model_validate(row) for row in rows[:limit]],
                    offset=offset, limit=limit, has_more=len(rows) > limit)
