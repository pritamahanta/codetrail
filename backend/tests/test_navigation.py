import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Base, Repository, Snapshot, SourceFile
from app.db.session import build_engine
from app.main import create_app


class NavigationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        url = f"sqlite:///{Path(temporary.name) / 'navigation.db'}"
        engine = build_engine(url)
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with Session(engine, expire_on_commit=False) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            snapshot = Snapshot(repository_id=repo.id, commit_sha='a' * 40, status='ready')
            other = Snapshot(repository_id=repo.id, commit_sha='b' * 40, status='ready')
            pending = Snapshot(repository_id=repo.id, commit_sha='c' * 40)
            db.add_all([snapshot, other, pending])
            db.flush()
            self.snapshot_id, self.pending_id = snapshot.id, pending.id
            self.files = {}
            for path, imports in [
                ('jobs.ts', []),
                ('applications.ts', [
                    {'specifier': './jobs', 'line': 1, 'target': 'jobs.ts'},
                    {'specifier': 'unknown-package', 'line': 2, 'target': None},
                ]),
                ('controller.ts', [{'specifier': './applications', 'line': 1, 'target': 'applications.ts'}]),
            ]:
                file = SourceFile(snapshot_id=snapshot.id, path=path, content='line1\nline2\nline3\nline4',
                                  imports=imports, functions=[
                                      {'name': 'first', 'kind': 'function', 'start_line': 1, 'end_line': 2},
                                      {'name': 'second', 'kind': 'function_variable', 'start_line': 3, 'end_line': 4},
                                  ])
                db.add(file)
                db.flush()
                self.files[path] = file
            foreign = SourceFile(snapshot_id=other.id, path='foreign.ts', content='code', functions=[],
                                 imports=[{'specifier': './jobs', 'line': 1, 'target': 'jobs.ts'}])
            db.add(foreign)
            db.commit()
            self.foreign_id = foreign.id
        self.client = TestClient(create_app(Settings(_env_file=None, environment='test', database_url=url)))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def endpoint(self, path, suffix):
        return f'/snapshots/{self.snapshot_id}/files/{self.files[path].id}/{suffix}'

    def test_functions_are_paginated_and_cited(self):
        response = self.client.get(self.endpoint('jobs.ts', 'functions'), params={'offset': 1, 'limit': 1})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['total'], 2)
        self.assertEqual(body['items'][0]['index'], 1)
        self.assertEqual(body['items'][0]['name'], 'second')
        self.assertTrue(body['items'][0]['source_url'].endswith('/jobs.ts#L3-L4'))

    def test_outgoing_preserves_unresolved_imports(self):
        body = self.client.get(self.endpoint('applications.ts', 'neighbors'), params={'direction': 'outgoing'}).json()
        self.assertEqual(body['total'], 2)
        resolved = next(item for item in body['items'] if item['resolved'])
        unknown = next(item for item in body['items'] if not item['resolved'])
        self.assertEqual(resolved['target_file_id'], str(self.files['jobs.ts'].id))
        self.assertTrue(resolved['source_url'].endswith('/applications.ts#L1'))
        self.assertIsNone(unknown['target_file_id'])
        self.assertIsNone(unknown['target_path'])
        self.assertEqual(unknown['specifier'], 'unknown-package')

    def test_incoming_is_scoped_to_snapshot(self):
        body = self.client.get(self.endpoint('jobs.ts', 'neighbors'), params={'direction': 'incoming'}).json()
        self.assertEqual(body['total'], 1)
        self.assertEqual(body['items'][0]['source_path'], 'applications.ts')

    def test_both_directions_and_neighbor_pagination(self):
        body = self.client.get(self.endpoint('applications.ts', 'neighbors'), params={'limit': 1}).json()
        self.assertEqual(body['total'], 3)
        self.assertEqual(len(body['items']), 1)
        page = self.client.get(self.endpoint('applications.ts', 'neighbors'), params={'offset': 3}).json()
        self.assertEqual(page['items'], [])

    def test_cross_snapshot_missing_and_not_ready(self):
        for suffix in ['neighbors', 'functions']:
            self.assertEqual(self.client.get(f'/snapshots/{self.snapshot_id}/files/{self.foreign_id}/{suffix}').status_code, 404)
            self.assertEqual(self.client.get(f'/snapshots/{self.pending_id}/files/{self.foreign_id}/{suffix}').status_code, 409)

    def test_parameter_validation(self):
        endpoint = self.endpoint('jobs.ts', 'neighbors')
        for params in [{'direction': 'calls'}, {'limit': 101}, {'offset': -1}]:
            self.assertEqual(self.client.get(endpoint, params=params).status_code, 422)
