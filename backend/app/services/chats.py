"""Account- or browser-scoped chat ownership; never mix the two namespaces."""
import hashlib
import re
from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChatSession
from app.schemas.chats import ChatPage, ChatSummary
from app.services.auth import check_account_scope, current_user, session_cookie

CHAT_KEY_HEADER = 'X-CodeTrail-Chat-Key'


@dataclass(frozen=True)
class ChatOwner:
    user_id: UUID | None = None
    digest: str | None = None

    def __post_init__(self):
        if (self.user_id is None) == (self.digest is None):
            raise ValueError('Exactly one chat owner is required')

    def condition(self):
        if self.user_id is not None:
            return ChatSession.user_id == self.user_id
        return (ChatSession.user_id.is_(None)) & (ChatSession.owner_key_hash == self.digest)


def chat_digest(key: str | None) -> str | None:
    # Exactly 32 random bytes encoded as lowercase hex by the browser.
    if not key or re.fullmatch(r'[0-9a-f]{64}', key) is None:
        return None
    return hashlib.sha256(bytes.fromhex(key)).hexdigest()


def resolve_owner(db: Session, request, key: str | None) -> ChatOwner | None:
    settings = request.app.state.settings
    user = current_user(db, request.cookies.get(session_cookie(settings))) if settings.auth_enabled else None
    check_account_scope(request, user)
    if settings.auth_enabled:
        # A signed-in user cannot use the browser key to access someone else's
        # legacy workspace. Signing out restores the old browser workspace.
        if user is not None:
            return ChatOwner(user_id=user.id)
    digest = chat_digest(key)
    return ChatOwner(digest=digest) if digest else None


def require_owner(owner: ChatOwner | None) -> ChatOwner:
    if owner is None:
        raise HTTPException(401, 'Sign in or provide a valid browser chat key')
    return owner


def require_account_for_write(request, owner: ChatOwner | None):
    settings = request.app.state.settings
    if settings.auth_enabled:
        if owner is None or owner.user_id is None:
            raise HTTPException(401, 'Sign in to modify chats or run investigations')
        if request.headers.get('origin') != settings.auth_origin:
            raise HTTPException(403, 'Invalid request origin')


def owned_chat(db: Session, chat_id: UUID, owner: ChatOwner | None,
               snapshot_id: UUID | None = None) -> ChatSession:
    if owner is None:
        raise HTTPException(404, 'Chat not found')
    query = select(ChatSession).where(ChatSession.id == chat_id, owner.condition())
    if snapshot_id is not None:
        query = query.where(ChatSession.snapshot_id == snapshot_id)
    chat = db.scalar(query)
    if chat is None:
        raise HTTPException(404, 'Chat not found')
    return chat


def list_chats(db: Session, owner: ChatOwner, offset: int, limit: int) -> ChatPage:
    rows = db.scalars(select(ChatSession).where(owner.condition())
                      .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
                      .offset(offset).limit(limit + 1)).all()
    return ChatPage(items=[ChatSummary.model_validate(row) for row in rows[:limit]],
                    offset=offset, limit=limit, has_more=len(rows) > limit)
