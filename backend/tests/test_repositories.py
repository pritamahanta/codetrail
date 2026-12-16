import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Base, Repository
from app.db.session import build_engine
from app.main import create_app
from app.services.repositories import register_repository


class RepositoryApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        url = f"sqlite:///{Path(directory.name) / 'api.db'}"
        self.engine = build_engine(url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        app = create_app(Settings(_env_file=None, environment="test", database_url=url))
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_register_normalize_and_fetch_persisted_record(self):
        response = self.client.post('/repositories', json={'url': ' https://GitHub.com/Example/Demo.git/ '})
        self.assertEqual(response.status_code, 201)
        record = response.json()
        self.assertEqual((record['owner'], record['name']), ('example', 'demo'))
        self.assertTrue(record['created_at'])
        fetched = self.client.get(response.headers['Location'])
        self.assertEqual(fetched.json(), record)
        with Session(self.engine) as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Repository)), 1)

    def test_duplicate_url_variants_return_same_record(self):
        first = self.client.post('/repositories', json={'url': 'https://github.com/example/demo'}).json()
        second = self.client.post('/repositories', json={'url': 'https://github.com/EXAMPLE/DEMO.git'})
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first['id'], second.json()['id'])

    def test_invalid_urls_and_extra_fields(self):
        urls = ['http://github.com/a/b', 'https://evil.com/a/b',
                'https://github.com@evil.com/a/b', 'https://github.com:443/a/b',
                'https://github.com/a/b/tree/main', 'https://github.com/a/b?q=x',
                'https://github.com/a/b#readme', 'https://github.com/a/%2e%2e',
                'https://github.com/a/..', 'https://github.com/a', 'git@github.com:a/b.git']
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.post('/repositories', json={'url': url}).status_code, 422)
        self.assertEqual(self.client.post('/repositories', json={
            'url': 'https://github.com/a/b', 'unexpected': True}).status_code, 422)

    def test_unknown_and_invalid_ids(self):
        self.assertEqual(self.client.get(f'/repositories/{uuid4()}').status_code, 404)
        self.assertEqual(self.client.get('/repositories/not-a-uuid').status_code, 422)

    def test_insert_conflict_recovers_existing_record(self):
        # Simulate a stale initial lookup while exercising a real unique violation.
        with Session(self.engine) as session:
            existing, _ = register_repository(session, 'https://github.com/example/demo')
            existing_id = existing.id
            original_scalar = session.scalar
            calls = 0

            def stale_first_lookup(*args, **kwargs):
                nonlocal calls
                calls += 1
                return None if calls == 1 else original_scalar(*args, **kwargs)

            with patch.object(session, 'scalar', side_effect=stale_first_lookup):
                record, created = register_repository(session, 'https://github.com/example/demo')
            self.assertFalse(created)
            self.assertEqual(record.id, existing_id)
