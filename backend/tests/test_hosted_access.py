import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from sqlalchemy.exc import SQLAlchemyError

from fastapi.testclient import TestClient

from app.config import Settings
from app.db.models import Base
from app.db.session import build_engine
from app.main import create_app


class HostedAccessTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.url = f"sqlite:///{Path(self.temporary.name) / 'access.db'}"
        engine = build_engine(self.url)
        Base.metadata.create_all(engine)
        engine.dispose()

    def settings(self, **overrides):
        return Settings(_env_file=None, **dict(environment='test', database_url=self.url,
                        write_token='', frontend_dir=None) | overrides)

    def test_development_without_token_keeps_existing_post_flow(self):
        with TestClient(create_app(self.settings())) as client:
            response = client.post('/repositories', json={'url': 'https://github.com/example/demo'})
            self.assertEqual(response.status_code, 201)

    def test_workspace_config_exposes_demo_id_and_access_mode_but_not_token(self):
        demo_id = '12345678-1234-4123-8123-123456789abc'
        for overrides, mode in [
            ({}, 'open'),
            ({'environment': 'production'}, 'read_only'),
            ({'environment': 'production', 'write_token': 'private-owner-token'}, 'owner'),
            ({'write_token': 'private-owner-token'}, 'owner'),
            ({'environment': 'production', 'public_access_enabled': True,
              'write_token': 'private-owner-token'}, 'public'),
            ({'environment': 'production', 'public_access_enabled': True}, 'read_only'),
        ]:
            with self.subTest(mode=mode), TestClient(create_app(self.settings(
                demo_snapshot_id=demo_id, **overrides,
            ))) as client:
                for path in ('/workspace-config', '/api/workspace-config'):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json(), {
                        'write_access': mode, 'demo_snapshot_id': demo_id,
                    })
                    self.assertNotIn('private-owner-token', response.text)

    def test_workspace_config_without_demo(self):
        with TestClient(create_app(self.settings())) as client:
            self.assertIsNone(client.get('/api/workspace-config').json()['demo_snapshot_id'])

    def test_public_writes_are_opt_in_bounded_and_owner_bypasses_quota(self):
        settings = self.settings(environment='production', write_token='private-owner-token',
                                 public_access_enabled=True, public_client_daily_analyses=1)
        with TestClient(create_app(settings)) as client:
            payload = {'url': 'https://github.com/example/demo'}
            self.assertEqual(client.post('/api/repositories', json=payload).status_code, 201)
            self.assertEqual(client.post('/repositories', json=payload).status_code, 429)
            self.assertEqual(client.post('/api/repositories', json=payload,
                                         headers={'Authorization': 'Bearer wrong'}).status_code, 401)
            self.assertEqual(client.post('/repositories', json=payload,
                                         headers={'Authorization': 'Bearer private-owner-token'}).status_code, 200)
            self.assertEqual(client.post('/api/snapshots/12345678-1234-4123-8123-123456789abc/search',
                                         json={'query': 'test'}).status_code, 401)
            self.assertEqual(client.get('/api/health').status_code, 200)
            security = client.get('/openapi.json').json()['paths']['/repositories']['post']['security']
            self.assertEqual(security, [{}, {'OwnerToken': []}])
        # Restarting the API does not reset the admission counters.
        with TestClient(create_app(settings)) as client:
            self.assertEqual(client.post('/api/repositories', json=payload).status_code, 429)

    def test_guest_daily_quota_can_be_disabled_without_opening_protected_routes(self):
        settings = self.settings(environment='production', write_token='private-owner-token',
                                 public_access_enabled=True, public_client_daily_analyses=1,
                                 public_guest_daily_limits_enabled=False)
        with TestClient(create_app(settings)) as client, patch('app.access.reserve_public_quota') as reserve:
            payload = {'url': 'https://github.com/example/demo'}
            self.assertEqual(client.post('/api/repositories', json=payload).status_code, 201)
            self.assertEqual(client.post('/repositories', json=payload).status_code, 200)
            self.assertEqual(client.post('/api/repositories', json=payload,
                                         headers={'Authorization': 'Bearer wrong'}).status_code, 401)
            self.assertEqual(client.post('/api/snapshots/12345678-1234-4123-8123-123456789abc/search',
                                         json={'query': 'test'}).status_code, 401)
            reserve.assert_not_called()

    def test_public_write_fails_closed_when_quota_storage_is_unavailable(self):
        settings = self.settings(environment='production', write_token='private-owner-token',
                                 public_access_enabled=True)
        with TestClient(create_app(settings)) as client, patch('app.access.reserve_public_quota',
                                                              side_effect=SQLAlchemyError()):
            self.assertEqual(client.post('/repositories', json={'url': 'https://github.com/example/demo'}).status_code, 503)
            self.assertEqual(client.get('/health').status_code, 200)
            self.assertEqual(client.post('/repositories', json={'url': 'https://github.com/example/demo'},
                                         headers={'Authorization': 'Bearer private-owner-token'}).status_code, 201)

    def test_production_without_token_is_read_only_before_provider_execution(self):
        with TestClient(create_app(self.settings(environment='production'))) as client:
            self.assertEqual(client.get('/health').status_code, 200)
            self.assertEqual(client.get('/api/health').status_code, 200)
            with patch('app.routes.investigations.investigate') as agent:
                for prefix in ('', '/api'):
                    for path in ['/repositories', '/snapshots/missing/index', '/snapshots/missing/search',
                                 '/snapshots/missing/investigations']:
                        self.assertEqual(client.post(prefix + path, json={}).status_code, 403)
                agent.assert_not_called()

    def test_missing_or_wrong_token_is_rejected_on_both_api_prefixes(self):
        with TestClient(create_app(self.settings(environment='production', write_token='private-owner-token'))) as client:
            for path in ('/repositories', '/api/repositories'):
                for headers in ({}, {'Authorization': 'Bearer wrong'}, {'Authorization': 'Basic private-owner-token'}):
                    response = client.post(path, json={'url': 'https://github.com/example/demo'}, headers=headers)
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.headers['www-authenticate'], 'Bearer')
                    self.assertNotIn('private-owner-token', response.text)

    def test_correct_token_allows_real_write_and_public_read(self):
        settings = self.settings(environment='production', write_token='private-owner-token')
        with TestClient(create_app(settings)) as client:
            headers = {'Authorization': 'Bearer private-owner-token'}
            response = client.post('/api/repositories', json={'url': 'https://github.com/example/demo'}, headers=headers)
            self.assertEqual(response.status_code, 201)
            repo_id = response.json()['id']
            self.assertEqual(client.get(f'/repositories/{repo_id}').status_code, 200)
            self.assertEqual(client.get(f'/api/repositories/{repo_id}').status_code, 200)
            self.assertEqual(client.post('/repositories', json={'url': 'https://github.com/example/demo'}, headers=headers).status_code, 200)

    def test_configured_token_also_protects_development_writes(self):
        with TestClient(create_app(self.settings(write_token='private-owner-token'))) as client:
            self.assertEqual(client.post('/repositories', json={}).status_code, 401)
            self.assertEqual(client.get('/health').status_code, 200)

    def test_static_frontend_and_api_can_share_one_origin(self):
        folder = Path(self.temporary.name) / 'dist'
        (folder / 'assets').mkdir(parents=True)
        (folder / 'index.html').write_text('<h1>Built frontend</h1>', encoding='utf-8')
        (folder / 'assets' / 'app.js').write_text('console.log("asset")', encoding='utf-8')
        with TestClient(create_app(self.settings(environment='production', frontend_dir=folder))) as client:
            self.assertIn('Built frontend', client.get('/').text)
            self.assertEqual(client.get('/assets/app.js').status_code, 200)
            self.assertEqual(client.get('/api/health').json(), {'status': 'ok'})
            self.assertEqual(client.get('/docs').status_code, 200)
            self.assertEqual(client.get('/unknown-file').status_code, 404)
            self.assertEqual(client.post('/').status_code, 403)

    def test_frontend_directory_requires_a_real_build(self):
        with self.assertRaisesRegex(ValueError, 'built index.html'):
            create_app(self.settings(frontend_dir=Path(self.temporary.name)))

    def test_openapi_describes_write_token_without_requiring_auth_on_reads(self):
        with TestClient(create_app(self.settings(environment='production', write_token='private-owner-token'))) as client:
            for _ in range(2):
                schema = client.get('/openapi.json').json()
                self.assertEqual(schema['components']['securitySchemes']['OwnerToken']['scheme'], 'bearer')
                self.assertEqual(schema['paths']['/repositories']['post']['security'], [{'OwnerToken': []}])
                self.assertNotIn('security', schema['paths']['/health']['get'])
                self.assertNotIn('private-owner-token', str(schema))
