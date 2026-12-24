"""Accounts and opaque server-side sessions; no Google tokens are stored."""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import AuthSession, UserAccount

SESSION_TTL = timedelta(days=7)


def session_cookie(settings) -> str:
    return '__Host-codetrail_session' if settings.auth_origin.startswith('https://') else 'codetrail_session'


def token_digest(token: str | None) -> str | None:
    if not token or re.fullmatch(r'[A-Za-z0-9_-]{43}', token) is None:
        return None
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def user_summary(user):
    return {'id': str(user.id), 'email': user.email, 'name': user.display_name}


def current_user(db: Session, token: str | None):
    digest = token_digest(token)
    if digest is None:
        return None
    return db.scalar(select(UserAccount).join(AuthSession, AuthSession.user_id == UserAccount.id)
                     .where(AuthSession.token_hash == digest, AuthSession.expires_at > datetime.now(timezone.utc)))


ACCOUNT_SCOPE_HEADER = 'X-CodeTrail-Account'
ACCOUNT_CHANGED = 'Account session changed; refresh workspace'


def check_account_scope(request, user):
    # The identifier is only a stale-tab guard, never an authentication credential.
    expected = request.headers.get(ACCOUNT_SCOPE_HEADER)
    actual = str(user.id) if user is not None else 'guest'
    if expected is not None and (not request.app.state.settings.auth_enabled or expected != actual):
        raise HTTPException(409, ACCOUNT_CHANGED, headers={'Cache-Control': 'no-store'})


def revoke_session(db: Session, token: str | None):
    digest = token_digest(token)
    if digest:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == digest))


def create_login(engine, claims, previous_token: str | None):
    # Authlib has already authenticated the ID token, including its nonce.
    sub, email, name = claims.get('sub'), claims.get('email'), claims.get('name')
    if (not isinstance(sub, str) or not 1 <= len(sub) <= 255
            or not isinstance(email, str) or not 1 <= len(email) <= 320
            or claims.get('email_verified') is not True):
        raise ValueError('Google identity is incomplete or email is unverified')
    name = name[:200] if isinstance(name, str) else None
    with Session(engine) as db:
        user = db.scalar(select(UserAccount).where(UserAccount.google_subject == sub))
        if user is None:
            user = UserAccount(google_subject=sub, email=email, display_name=name)
            db.add(user)
            try:
                db.flush()
            except IntegrityError:
                # A simultaneous first login may have created this account.
                db.rollback()
                user = db.scalar(select(UserAccount).where(UserAccount.google_subject == sub))
                if user is None:
                    raise
        user.email, user.display_name = email, name
        now = datetime.now(timezone.utc)
        db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
        revoke_session(db, previous_token)
        token = secrets.token_urlsafe(32)
        db.add(AuthSession(token_hash=token_digest(token), user_id=user.id, expires_at=now + SESSION_TTL))
        db.commit()
        return token
