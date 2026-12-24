from asyncio import Lock
from hmac import compare_digest
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.services.auth import ACCOUNT_SCOPE_HEADER, check_account_scope, current_user, session_cookie
from app.services.public_quota import PublicQuotaExceeded, reserve_public_quota

SAFE_METHODS = {'GET', 'HEAD', 'OPTIONS'}
PUBLIC_POST_ROUTES = {
    '/repositories', '/repositories/{repository_id}/snapshots',
    '/snapshots/{snapshot_id}/index', '/snapshots/{snapshot_id}/investigations',
}


def write_access_mode(settings):
    if settings.write_token.get_secret_value():
        return 'public' if settings.public_access_enabled else 'owner'
    return 'read_only' if settings.environment == 'production' else 'open'


def public_post_action(path: str) -> str | None:
    if path.startswith('/api/'):
        path = path[4:]
    if path == '/repositories':
        return 'register'
    parts = path.split('/')
    if len(parts) != 4 or parts[0] != '':
        return None
    try:
        UUID(parts[2])
    except ValueError:
        return None
    return {
        ('repositories', 'snapshots'): 'snapshot',
        ('snapshots', 'index'): 'index',
        ('snapshots', 'investigations'): 'investigate',
    }.get((parts[1], parts[3]))


def public_chat_rename(path: str, method: str) -> bool:
    if method != 'PATCH':
        return False
    if path.startswith('/api/'):
        path = path[4:]
    parts = path.split('/')
    if len(parts) != 3 or parts[:2] != ['', 'chat-sessions']:
        return False
    try:
        UUID(parts[2])
        return True
    except ValueError:
        return False


def install_write_access(app, settings):
    expected = settings.write_token.get_secret_value()
    mode = write_access_mode(settings)
    protected = mode != 'open'
    public_investigation_lock = Lock()

    def valid_account(request):
        with Session(request.app.state.db_engine) as db:
            user = current_user(db, request.cookies.get(session_cookie(settings))) if settings.auth_enabled else None
            check_account_scope(request, user)
            return user is not None

    async def admit_public(request, action, call_next):
        investigation = action == 'investigate'
        global_limit = settings.public_daily_investigations if investigation else settings.public_daily_analyses
        client_limit = settings.public_client_daily_investigations if investigation else settings.public_client_daily_analyses
        # Use the address supplied by the ASGI server; do not parse user-controlled forwarding headers.
        client_host = request.client.host if request.client else 'unknown'
        try:
            await run_in_threadpool(reserve_public_quota, request.app.state.db_engine, action,
                                    client_host, global_limit, client_limit)
        except PublicQuotaExceeded as exc:
            scope = 'Application-wide' if str(exc) == 'global' else 'Visitor'
            return JSONResponse({'detail': f'{scope} daily public limit reached for {action}. '
                                           'Try again after midnight UTC.'}, status_code=429)
        except SQLAlchemyError:
            return JSONResponse({'detail': 'Public usage limits are temporarily unavailable.'}, status_code=503)
        request.state.public_write = True
        return await call_next(request)

    # A pure ASGI middleware awaits the entire response, not just its headers.
    # This keeps the public concurrency guard held throughout a streamed investigation.
    class OwnerAccess:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope['type'] != 'http':
                return await self.app(scope, receive, send)
            request = Request(scope, receive=receive)

            async def call_next(_request):
                await self.app(scope, receive, send)

            async def respond(response):
                if response is not None:
                    await response(scope, receive, send)

            # Reject stale tabs before they can use a different account's cookie.
            # The routes also recheck ownership; this header is not a credential.
            if request.headers.get(ACCOUNT_SCOPE_HEADER) is not None:
                try:
                    signed_in = await run_in_threadpool(valid_account, request)
                except HTTPException as exc:
                    return await respond(JSONResponse({'detail': exc.detail}, status_code=exc.status_code,
                                                       headers=exc.headers))
                except SQLAlchemyError:
                    return await respond(JSONResponse({'detail': 'Account storage unavailable'}, status_code=503))
            else:
                signed_in = None
            # Login logout is independently protected by the session and Origin check.
            if settings.auth_enabled and request.method == 'POST' and request.url.path in {'/auth/logout', '/api/auth/logout'}:
                return await call_next(request)
            action = public_post_action(request.url.path) if request.method == 'POST' else None
            rename = public_chat_rename(request.url.path, request.method)
            scheme, _, supplied = request.headers.get('authorization', '').partition(' ')
            owner_token = bool(expected and scheme.lower() == 'bearer' and
                               compare_digest(supplied.encode(), expected.encode()))
            # An account session is required for new investigations and chat
            # mutations, even if the owner token is supplied. Other public
            # analysis writes require login unless authorized by the owner token.
            if settings.auth_enabled and (rename or action == 'investigate' or (action and not owner_token)):
                try:
                    if signed_in is None:
                        signed_in = await run_in_threadpool(valid_account, request)
                except HTTPException as exc:
                    return await respond(JSONResponse({'detail': exc.detail}, status_code=exc.status_code, headers=exc.headers))
                except SQLAlchemyError:
                    return await respond(JSONResponse({'detail': 'Account storage unavailable'}, status_code=503))
                if not signed_in:
                    return await respond(JSONResponse({'detail': 'Sign in to continue'}, status_code=401))
                if request.headers.get('origin') != settings.auth_origin:
                    return await respond(JSONResponse({'detail': 'Invalid request origin'}, status_code=403))
            if protected and request.method not in SAFE_METHODS:
                if not expected:
                    return await respond(JSONResponse({'detail': 'This demo is read-only.'}, status_code=403))
                if owner_token:
                    return await call_next(request)
                # Renaming is a bounded metadata update, not an AI/analysis action.
                # The route still verifies chat ownership.
                if mode == 'public' and not request.headers.get('authorization') and rename:
                    return await call_next(request)
                # An incorrect supplied token is never silently treated as anonymous access.
                if mode != 'public' or not action or request.headers.get('authorization'):
                    return await respond(JSONResponse({'detail': 'Owner access is required for this action.'},
                                                       status_code=401, headers={'WWW-Authenticate': 'Bearer'}))
                if action == 'investigate':
                    if public_investigation_lock.locked():
                        return await respond(JSONResponse(
                            {'detail': 'A public investigation is already running. Try again shortly.'},
                            status_code=429))
                    async with public_investigation_lock:
                        return await respond(await admit_public(request, action, call_next))
                return await respond(await admit_public(request, action, call_next))
            return await call_next(request)

    app.add_middleware(OwnerAccess)

    original_openapi = app.openapi
    def openapi():
        schema = original_openapi()
        if protected:
            schema.setdefault('components', {}).setdefault('securitySchemes', {})['OwnerToken'] = {
                'type': 'http', 'scheme': 'bearer',
                'description': 'Owner token for writes, when enabled on the server. Legacy reads are public; chat reads also require the owning account or legacy browser key.',
            }
            for path in schema['paths'].values():
                for method, operation in path.items():
                    if method.upper() not in SAFE_METHODS and isinstance(operation, dict):
                        operation['security'] = [{'OwnerToken': []}]
            if settings.auth_enabled:
                schema['paths']['/auth/logout']['post'].pop('security', None)
            if mode == 'public':
                rename = schema['paths'].get('/chat-sessions/{chat_id}', {}).get('patch')
                if rename is not None:
                    rename['security'] = [{}, {'OwnerToken': []}]
                for path in PUBLIC_POST_ROUTES:
                    post = schema['paths'].get(path, {}).get('post')
                    if post is not None:
                        post['security'] = [{}, {'OwnerToken': []}]
        return schema
    app.openapi = openapi
