import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Base, Repository, Snapshot, SourceFile
from app.db.session import build_engine
from app.main import create_app


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        url = f"sqlite:///{Path(directory.name) / 'retrieval.db'}"
        self.engine = build_engine(url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            ready = Snapshot(repository_id=repo.id, commit_sha='a' * 40, status='ready')
            other = Snapshot(repository_id=repo.id, commit_sha='b' * 40, status='ready')
            pending = Snapshot(repository_id=repo.id, commit_sha='c' * 40)
            db.add_all([ready, other, pending])
            db.flush()
            self.snapshot_id, self.pending_id = ready.id, pending.id
            rows = [
                SourceFile(snapshot_id=ready.id, path='src/apply.ts',
                           content='// header\nexport function apply() {\n  return true;\n}', functions=[], imports=[]),
                SourceFile(snapshot_id=ready.id, path='src/controller.ts',
                           content='// handler\napply();', functions=[], imports=[]),
                SourceFile(snapshot_id=ready.id, path='src/literal.ts',
                           content='const unit_cost = "100%";', functions=[], imports=[]),
                SourceFile(snapshot_id=other.id, path='other.ts',
                           content='apply(); secret_other_snapshot;', functions=[], imports=[]),
            ]
            db.add_all(rows)
            db.commit()
            self.file_id, self.other_file_id = rows[0].id, rows[-1].id
        self.base = f'/snapshots/{self.snapshot_id}'
        self.client = TestClient(create_app(Settings(_env_file=None, environment='test', database_url=url)))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_keyword_ranking_case_insensitivity_and_commit_citations(self):
        response = self.client.get(self.base + '/search', params={'q': ' APPLY '})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['query'], 'APPLY')
        self.assertEqual([item['path'] for item in body['items']], ['src/apply.ts', 'src/controller.ts'])
        hit = body['items'][0]
        self.assertEqual(hit['line'], 2)
        self.assertIn('function apply', hit['snippet'])
        self.assertEqual(hit['source_url'], f"https://github.com/example/demo/blob/{'a' * 40}/src/apply.ts#L2")

    def test_results_are_limited_and_report_more(self):
        body = self.client.get(self.base + '/search', params={'q': 'apply', 'limit': 1}).json()
        self.assertEqual(len(body['items']), 1)
        self.assertTrue(body['has_more'])

    def test_percent_and_underscore_are_literal(self):
        for query in ['%', '_']:
            with self.subTest(query=query):
                body = self.client.get(self.base + '/search', params={'q': query}).json()
                self.assertEqual([hit['path'] for hit in body['items']], ['src/literal.ts'])

    def test_no_match_and_snapshot_isolation(self):
        body = self.client.get(self.base + '/search', params={'q': 'secret_other_snapshot'}).json()
        self.assertEqual(body['items'], [])
        self.assertFalse(body['has_more'])
        self.assertEqual(self.client.get(self.base + f'/files/{self.other_file_id}/source').status_code, 404)

    def test_source_window_boundaries(self):
        response = self.client.get(self.base + f'/files/{self.file_id}/source', params={'start_line': 3, 'limit': 10})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body['start_line'], body['end_line'], body['total_lines']), (3, 4, 4))
        self.assertEqual(body['content'], '  return true;\n}')
        self.assertTrue(body['source_url'].endswith('#L3-L4'))

    def test_input_validation_unknown_and_not_ready(self):
        for params in [{'q': ' '}, {'q': 'a\nb'}, {'q': 'a' * 121}, {'q': 'apply', 'limit': 21}]:
            self.assertEqual(self.client.get(self.base + '/search', params=params).status_code, 422)
        self.assertEqual(self.client.get(f'/snapshots/{uuid4()}/search', params={'q': 'apply'}).status_code, 404)
        self.assertEqual(self.client.get(f'/snapshots/{self.pending_id}/search', params={'q': 'apply'}).status_code, 409)
        endpoint = self.base + f'/files/{self.file_id}/source'
        for params in [{'start_line': 0}, {'start_line': 99}, {'limit': 201}]:
            self.assertEqual(self.client.get(endpoint, params=params).status_code, 422)

    def test_large_line_has_bounded_search_excerpt_and_source_error(self):
        with Session(self.engine) as db:
            db.get(SourceFile, self.file_id).content = 'x' * 21000 + 'NEEDLE'
            db.commit()
        body = self.client.get(self.base + '/search', params={'q': 'NEEDLE'}).json()
        self.assertLessEqual(len(body['items'][0]['snippet']), 400)
        self.assertIn('NEEDLE', body['items'][0]['snippet'])
        self.assertEqual(self.client.get(self.base + f'/files/{self.file_id}/source').status_code, 413)
