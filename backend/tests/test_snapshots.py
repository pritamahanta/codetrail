import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Base, Snapshot
from app.db.session import build_engine
from app.main import create_app
from app.services.github import GitHubClient, GitHubError, get_github


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        url = f"sqlite:///{Path(directory.name) / 'snapshots.db'}"
        self.engine = build_engine(url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.sha = 'a' * 40
        self.calls = []

        def handler(request):
            self.calls.append(request)
            if request.url.path.endswith('/commits'):
                return httpx.Response(200, json=[{'sha': self.sha}])
            return httpx.Response(200, json={'private': False, 'default_branch': 'feature/main'})

        self.http = httpx.Client(base_url='https://api.github.com', transport=httpx.MockTransport(handler))
        self.addCleanup(self.http.close)
        app = create_app(Settings(_env_file=None, database_url=url, environment='test'))
        app.dependency_overrides[get_github] = lambda: GitHubClient(self.http)
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        repo = self.client.post('/repositories', json={'url': 'https://github.com/example/demo'}).json()
        self.endpoint = f"/repositories/{repo['id']}/snapshots"

    def test_create_fetch_reuse_and_new_commit(self):
        first = self.client.post(self.endpoint)
        self.assertEqual(first.status_code, 201)
        record = first.json()
        self.assertEqual(record['status'], 'pending')
        self.assertEqual(record['commit_sha'], self.sha)
        self.assertEqual(self.calls[1].url.params['sha'], 'feature/main')
        self.assertEqual(self.client.get(first.headers['Location']).json(), record)
        repeated = self.client.post(self.endpoint)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()['id'], record['id'])
        self.sha = 'b' * 40
        changed = self.client.post(self.endpoint)
        self.assertEqual(changed.status_code, 201)
        self.assertNotEqual(changed.json()['id'], record['id'])

    def test_unknown_ids_do_not_contact_github(self):
        self.assertEqual(self.client.post(f'/repositories/{uuid4()}/snapshots').status_code, 404)
        self.assertEqual(self.client.get(f'/snapshots/{uuid4()}').status_code, 404)
        self.assertEqual(self.client.get('/snapshots/invalid').status_code, 422)
        self.assertEqual(self.calls, [])

    def test_github_failures_do_not_save_snapshot(self):
        cases = [(404, 422), (403, 503), (429, 503), (409, 422), (500, 502), (301, 502)]
        for upstream, expected in cases:
            with self.subTest(upstream=upstream):
                def handler(request):
                    return httpx.Response(upstream, json={})
                with httpx.Client(base_url='https://api.github.com', transport=httpx.MockTransport(handler)) as http:
                    self.client.app.dependency_overrides[get_github] = lambda: GitHubClient(http)
                    self.assertEqual(self.client.post(self.endpoint).status_code, expected)
        with Session(self.engine) as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Snapshot)), 0)

    def test_invalid_commit_payloads_and_empty_repository(self):
        for payload, status in [([], 422), ({}, 502), ([{}], 502), ([{'sha': 'invalid'}], 502)]:
            with self.subTest(payload=payload):
                def handler(request):
                    body = payload if request.url.path.endswith('/commits') else {'private': False, 'default_branch': 'main'}
                    return httpx.Response(200, json=body)
                with httpx.Client(base_url='https://api.github.com', transport=httpx.MockTransport(handler)) as http:
                    with self.assertRaises(GitHubError) as caught:
                        GitHubClient(http).latest_commit('example', 'demo')
                    self.assertEqual(caught.exception.status, status)

    def test_private_repo_and_missing_default_branch(self):
        for body in [{'private': True}, {'private': False, 'default_branch': None}]:
            with httpx.Client(base_url='https://api.github.com', transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json=body)
            )) as http:
                with self.assertRaises(GitHubError) as caught:
                    GitHubClient(http).latest_commit('example', 'demo')
                self.assertEqual(caught.exception.status, 422)

    def test_timeout_and_invalid_json(self):
        def timeout(request):
            raise httpx.ReadTimeout('timeout', request=request)
        for handler, expected in [(timeout, 504), (lambda request: httpx.Response(200, text='invalid'), 502)]:
            with httpx.Client(base_url='https://api.github.com', transport=httpx.MockTransport(handler)) as http:
                with self.assertRaises(GitHubError) as caught:
                    GitHubClient(http).latest_commit('example', 'demo')
                self.assertEqual(caught.exception.status, expected)
