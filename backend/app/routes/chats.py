from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.schemas.chats import ChatPage, ChatSummary, RenameChat
from app.services.chats import CHAT_KEY_HEADER, list_chats, owned_chat, require_owner, resolve_owner, require_account_for_write

router = APIRouter(tags=['chats'])


@router.get('/chat-sessions', response_model=ChatPage)
def get_chats(request: Request, response: Response, offset: int = Query(default=0, ge=0),
              limit: int = Query(default=20, ge=1, le=50),
              chat_key: str | None = Header(default=None, alias=CHAT_KEY_HEADER)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        with Session(request.app.state.db_engine) as db:
            return list_chats(db, require_owner(resolve_owner(db, request, chat_key)), offset, limit)
    except SQLAlchemyError as exc:
        raise HTTPException(503, 'Chat storage unavailable; check migrations 0007–0009') from exc


@router.patch('/chat-sessions/{chat_id}', response_model=ChatSummary)
def rename_chat(chat_id: UUID, payload: RenameChat, request: Request, response: Response,
                chat_key: str | None = Header(default=None, alias=CHAT_KEY_HEADER)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        with Session(request.app.state.db_engine) as db:
            owner = resolve_owner(db, request, chat_key)
            require_account_for_write(request, owner)
            chat = owned_chat(db, chat_id, require_owner(owner))
            chat.title = payload.title
            chat.updated_at = func.now()
            db.commit()
            db.refresh(chat)
            return ChatSummary.model_validate(chat)
    except SQLAlchemyError as exc:
        raise HTTPException(503, 'Chat storage unavailable; check migrations 0007–0009') from exc
