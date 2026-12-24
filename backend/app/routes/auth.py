"""Google OIDC authorization-code flow and application session endpoints."""
from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.middleware.sessions import SessionMiddleware

from app.services.auth import SESSION_TTL, check_account_scope, create_login, current_user, revoke_session, session_cookie, user_summary
from app.services.public_quota import account_usage

router = APIRouter(prefix='/auth', tags=['authentication'])
NO_STORE = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'}


def install_auth(app, settings):
    if not settings.auth_enabled:
        return
    secure = settings.auth_origin.startswith('https://')
    # Signed, short-lived cookie holds only OAuth state/nonce/PKCE information.
    # Google access/ID tokens and application session credentials are not stored here.
    app.add_middleware(SessionMiddleware, secret_key=settings.auth_flow_secret.get_secret_value(),
                       session_cookie='__Host-codetrail_oauth' if secure else 'codetrail_oauth',
                       max_age=600, same_site='lax', https_only=secure, path='/')
    oauth = OAuth()
    oauth.register(name='google', client_id=settings.google_oauth_client_id,
                   client_secret=settings.google_oauth_client_secret.get_secret_value(),
                   server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
                   client_kwargs={'scope': 'openid email profile', 'code_challenge_method': 'S256',
                                  'token_endpoint_auth_method': 'client_secret_post', 'timeout': 10.0})
    app.state.google_oauth = oauth


def require_enabled(request):
    settings = request.app.state.settings
    if not settings.auth_enabled:
        raise HTTPException(503, 'Google login is not configured', headers=NO_STORE)
    return settings


def finish(location):
    return RedirectResponse(location, status_code=303, headers=NO_STORE)


@router.get('/google/login')
async def google_login(request: Request):
    settings = require_enabled(request)
    request.session.clear()
    try:
        response = await request.app.state.google_oauth.google.authorize_redirect(
            request, settings.auth_origin + '/api/auth/google/callback', prompt='select_account')
    except Exception:
        # Never include provider errors, URLs, codes or tokens in the response.
        request.session.clear()
        raise HTTPException(503, 'Google sign-in is temporarily unavailable', headers=NO_STORE) from None
    response.headers.update(NO_STORE)
    return response


@router.get('/google/callback')
async def google_callback(request: Request):
    settings = require_enabled(request)
    try:
        token = await request.app.state.google_oauth.google.authorize_access_token(request)
        # userinfo here is the verified ID token claims returned by Authlib.
        if 'id_token' not in token or 'userinfo' not in token:
            raise ValueError('Missing validated identity')
        raw_session = await run_in_threadpool(create_login, request.app.state.db_engine,
                                             token['userinfo'], request.cookies.get(session_cookie(settings)))
    except Exception:
        # The UI can show a generic, retryable sign-in failure. Do not leak credentials.
        request.session.clear()
        return finish(settings.auth_origin + '/?auth_error=login_failed')
    request.session.clear()
    response = finish(settings.auth_origin + '/')
    response.set_cookie(session_cookie(settings), raw_session,
                        max_age=int(SESSION_TTL.total_seconds()), httponly=True, samesite='lax',
                        secure=settings.auth_origin.startswith('https://'), path='/')
    return response


@router.get('/me')
def me(request: Request, response: Response):
    settings = request.app.state.settings
    response.headers.update(NO_STORE)
    if not settings.auth_enabled:
        return {'enabled': False, 'user': None}
    try:
        with Session(request.app.state.db_engine) as db:
            user = current_user(db, request.cookies.get(session_cookie(settings)))
            return {'enabled': True, 'user': user_summary(user) if user else None}
    except SQLAlchemyError:
        raise HTTPException(503, 'Account storage unavailable', headers=NO_STORE) from None


@router.get('/usage')
def usage(request: Request, response: Response):
    settings = require_enabled(request)
    response.headers.update(NO_STORE)
    try:
        with Session(request.app.state.db_engine) as db:
            user = current_user(db, request.cookies.get(session_cookie(settings)))
            check_account_scope(request, user)
            if user is None:
                raise HTTPException(401, 'Sign in to view usage', headers=NO_STORE)
            return account_usage(request.app.state.db_engine, settings, user.id)
    except SQLAlchemyError:
        raise HTTPException(503, 'Public usage limits are temporarily unavailable', headers=NO_STORE) from None


@router.post('/logout')
def logout(request: Request, response: Response):
    settings = require_enabled(request)
    # Cookie-authenticated state changes must originate from our own frontend.
    if request.headers.get('origin') != settings.auth_origin:
        raise HTTPException(403, 'Invalid request origin', headers=NO_STORE)
    try:
        with Session(request.app.state.db_engine) as db:
            token = request.cookies.get(session_cookie(settings))
            check_account_scope(request, current_user(db, token))
            revoke_session(db, token)
            db.commit()
    except SQLAlchemyError:
        raise HTTPException(503, 'Account storage unavailable', headers=NO_STORE) from None
    request.session.clear()
    response.delete_cookie(session_cookie(settings), path='/', httponly=True,
                           samesite='lax', secure=settings.auth_origin.startswith('https://'))
    response.headers.update(NO_STORE)
    return {'ok': True}
