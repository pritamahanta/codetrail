import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import AuthSession, Base, UserAccount
from app.main import create_app
from app.services.auth import create_login, current_user, token_digest


CLAIMS = {'sub': 'google-123', 'email': 'one@example.com', 'email_verified': True, 'name': 'One'}
ORIGIN = 'https://codetrail.example'
CONFIG = dict(google_oauth_client_id='test-client', google_oauth_client_secret='test-secret',
              auth_origin=ORIGIN, auth_flow_secret='x' * 48)


class AuthTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.url = f"sqlite:///{Path(directory.name) / 'test.db'}"
        self.app = create_app(Settings(_env_file=None, database_url=self.url, environment='production',
                                       write_token='owner', **CONFIG))
        self.client = self.enterContext(TestClient(self.app, base_url=ORIGIN, follow_redirects=False))
        self.engine = self.app.state.db_engine
        Base.metadata.create_all(self.engine)

    def test_configuration_and_disabled_auth(self):
        with self.assertRaises(ValidationError):
            Settings(_env_file=None, google_oauth_client_id='partial')
        with self.assertRaises(ValidationError):
            Settings(_env_file=None, **dict(CONFIG, auth_origin='http://example.com'))
        app = create_app(Settings(_env_file=None, database_url=self.url))
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/auth/me').json(), {'enabled': False, 'user': None})
            self.assertEqual(client.get('/api/auth/google/login').status_code, 503)

    def test_account_identity_and_session_rotation(self):
        first = create_login(self.engine, CLAIMS, None)
        second = create_login(self.engine, dict(CLAIMS, email='changed@example.com'), first)
        third = create_login(self.engine, dict(CLAIMS, sub='different', email='changed@example.com'), None)
        with Session(self.engine) as db:
            self.assertIsNone(current_user(db, first))
            user = current_user(db, second)
            self.assertEqual(user.email, 'changed@example.com')
            self.assertNotEqual(user.id, current_user(db, third).id)
            self.assertEqual(len(db.scalars(select(UserAccount)).all()), 2)
            stored = db.get(AuthSession, token_digest(second))
            self.assertNotEqual(stored.token_hash, second)
            stored.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()
            self.assertIsNone(current_user(db, second))
        with self.assertRaises(ValueError):
            create_login(self.engine, dict(CLAIMS, email_verified=False), None)

    def test_oidc_redirect_state_and_session_logout(self):
        provider = self.app.state.google_oauth.google
        metadata = {'authorization_endpoint': 'https://accounts.google.com/o/oauth2/v2/auth',
                    'token_endpoint': 'https://oauth2.googleapis.com/token',
                    'issuer': 'https://accounts.google.com'}
        with patch.object(provider, 'load_server_metadata', AsyncMock(return_value=metadata)), \
             patch.object(provider, 'fetch_access_token', AsyncMock(return_value={'id_token': 'mock',
                           'access_token': 'provider-secret'})) as fetch, \
             patch.object(provider, 'parse_id_token', AsyncMock(return_value=CLAIMS)) as parse:
            def start():
                response = self.client.get('/api/auth/google/login')
                self.assertEqual(response.status_code, 302)
                query = parse_qs(urlsplit(response.headers['location']).query)
                self.assertEqual(query['redirect_uri'], [ORIGIN + '/api/auth/google/callback'])
                self.assertEqual(query['code_challenge_method'], ['S256'])
                self.assertTrue(query['nonce'][0])
                self.assertIn('httponly', response.headers['set-cookie'].lower())
                self.assertIn('secure', response.headers['set-cookie'].lower())
                return query

            query = start()
            failed = self.client.get('/api/auth/google/callback', params={'state': 'wrong', 'code': 'code'})
            self.assertIn('auth_error=login_failed', failed.headers['location'])
            fetch.assert_not_awaited()
            query = start()
            result = self.client.get('/api/auth/google/callback',
                                     params={'state': query['state'][0], 'code': 'code'})
            self.assertEqual(result.headers['location'], ORIGIN + '/')
            fetch.assert_awaited_once()
            self.assertTrue(fetch.call_args.kwargs['code_verifier'])
            parse.assert_awaited_once()
            self.assertEqual(parse.call_args.kwargs['nonce'], query['nonce'][0])
            cookie = self.client.cookies.get('__Host-codetrail_session')
            self.assertTrue(cookie)
            self.assertNotIn('provider-secret', str(result.headers))
            self.assertEqual(self.client.get('/api/auth/me').json()['user']['email'], CLAIMS['email'])
            self.assertEqual(self.client.post('/api/auth/logout').status_code, 403)
            self.assertEqual(self.client.post('/api/auth/logout', headers={'Origin': ORIGIN}).status_code, 200)
            self.assertIsNone(self.client.get('/api/auth/me').json()['user'])
            with Session(self.engine) as db:
                self.assertIsNone(current_user(db, cookie))
            self.assertEqual(self.client.post('/api/repositories', json={}).status_code, 401)
