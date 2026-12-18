from hmac import compare_digest

from fastapi import Request
from fastapi.responses import JSONResponse

SAFE_METHODS = {'GET', 'HEAD', 'OPTIONS'}


def write_access_mode(settings):
    if settings.write_token.get_secret_value():
        return 'owner'
    return 'read_only' if settings.environment == 'production' else 'open'


def install_write_access(app, settings):
    expected = settings.write_token.get_secret_value()
    protected = write_access_mode(settings) != 'open'

    @app.middleware('http')
    async def owner_access(request: Request, call_next):
        if protected and request.method not in SAFE_METHODS:
            if not expected:
                return JSONResponse({'detail': 'This demo is read-only.'}, status_code=403)
            scheme, _, supplied = request.headers.get('authorization', '').partition(' ')
            if scheme.lower() != 'bearer' or not compare_digest(supplied.encode(), expected.encode()):
                return JSONResponse({'detail': 'Owner access is required for this action.'}, status_code=401,
                                    headers={'WWW-Authenticate': 'Bearer'})
        return await call_next(request)

    original_openapi = app.openapi
    def openapi():
        schema = original_openapi()
        if protected:
            schema.setdefault('components', {}).setdefault('securitySchemes', {})['OwnerToken'] = {
                'type': 'http', 'scheme': 'bearer',
                'description': 'Owner token for writes, when enabled on the server. Reads are public.',
            }
            for path in schema['paths'].values():
                for method, operation in path.items():
                    if method.upper() not in SAFE_METHODS and isinstance(operation, dict):
                        operation['security'] = [{'OwnerToken': []}]
        return schema
    app.openapi = openapi
