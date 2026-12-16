import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis.index import IndexingError, index_snapshot
from app.config import ROOT, Settings
from app.db.models import Base, Repository, Snapshot, SourceFile, CodeChunk
from app.db.session import build_engine
from app.main import create_app


class IndexingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.storage = Path(directory.name)
        self.url = f"sqlite:///{self.storage / 'index.db'}"
        self.engine = build_engine(self.url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            snapshot = Snapshot(repository_id=repo.id, commit_sha='a' * 40)
            db.add(snapshot)
            db.commit()
            self.snapshot_id = snapshot.id
        self.folder = self.storage / str(self.snapshot_id)
        shutil.copytree(ROOT / 'fixtures' / 'tiny-app', self.folder / 'source')
        self.manifest = {'snapshot_id': str(self.snapshot_id), 'commit_sha': 'a' * 40,
                         'files': ['applications.ts', 'controller.ts', 'jobs.ts']}
        self.write_manifest()

    def write_manifest(self):
        (self.folder / 'manifest.json').write_text(json.dumps(self.manifest), encoding='utf-8')

    def state(self):
        with Session(self.engine) as db:
            return db.get(Snapshot, self.snapshot_id).status

    def test_persists_source_functions_imports_and_reuses_ready(self):
        self.assertEqual(index_snapshot(self.engine, self.snapshot_id, self.storage), 3)
        self.assertEqual(self.state(), 'ready')
        self.assertEqual(index_snapshot(self.engine, self.snapshot_id, self.storage), 0)
        with Session(self.engine) as db:
            rows = db.scalars(select(SourceFile).order_by(SourceFile.path)).all()
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0].imports[0]['target'], 'jobs.ts')
            self.assertEqual(rows[2].functions[0]['name'], 'isJobOpen')
            self.assertIn('return now < deadline', rows[2].content)
            self.assertGreater(db.scalar(select(func.count()).select_from(CodeChunk)), 0)

    def test_wrong_manifest_fails_without_partial_rows_then_retry_succeeds(self):
        self.manifest['commit_sha'] = 'b' * 40
        self.write_manifest()
        with self.assertRaises(IndexingError):
            index_snapshot(self.engine, self.snapshot_id, self.storage)
        self.assertEqual(self.state(), 'failed')
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(SourceFile)), 0)
            self.assertTrue(db.get(Snapshot, self.snapshot_id).error)
        self.manifest['commit_sha'] = 'a' * 40
        self.write_manifest()
        self.assertEqual(index_snapshot(self.engine, self.snapshot_id, self.storage), 3)

    def test_invalid_source_ranges_are_rejected(self):
        payload = {'schema_version': 1, 'files': [
            {'path': path, 'imports': [], 'functions': [
                {'name': 'bad', 'kind': 'function', 'start_line': 1, 'end_line': 9999}
            ]} for path in self.manifest['files']
        ]}
        with patch('app.analysis.index.analyze', return_value=payload), self.assertRaises(IndexingError):
            index_snapshot(self.engine, self.snapshot_id, self.storage)
        self.assertEqual(self.state(), 'failed')

    def test_unsafe_manifest_path_is_rejected(self):
        self.manifest['files'] = ['../outside.ts']
        self.write_manifest()
        with self.assertRaises(IndexingError):
            index_snapshot(self.engine, self.snapshot_id, self.storage)
        self.assertEqual(self.state(), 'failed')

    def test_unknown_or_already_indexing_snapshot(self):
        with self.assertRaises(IndexingError):
            index_snapshot(self.engine, uuid4(), self.storage)
        with Session(self.engine) as db:
            db.get(Snapshot, self.snapshot_id).status = 'indexing'
            db.commit()
        with self.assertRaises(IndexingError):
            index_snapshot(self.engine, self.snapshot_id, self.storage)
        self.assertEqual(self.state(), 'indexing')

    def test_files_api_readiness_pagination_and_missing_snapshot(self):
        app = create_app(Settings(_env_file=None, database_url=self.url, environment='test'))
        with TestClient(app) as client:
            endpoint = f'/snapshots/{self.snapshot_id}/files'
            self.assertEqual(client.get(endpoint).status_code, 409)
            index_snapshot(self.engine, self.snapshot_id, self.storage)
            response = client.get(endpoint, params={'offset': 1, 'limit': 1})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['items'][0]['path'], 'controller.ts')
            self.assertNotIn('content', response.json()['items'][0])
            self.assertEqual(client.get(endpoint, params={'limit': 101}).status_code, 422)
            self.assertEqual(client.get(f'/snapshots/{uuid4()}/files').status_code, 404)
