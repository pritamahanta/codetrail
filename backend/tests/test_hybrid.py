import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Base, ChunkEmbedding, CodeChunk, Repository, Snapshot, SourceFile
from app.db.session import build_engine
from app.main import create_app
from app.routes.retrieval import get_query_embedder
from app.services.embeddings import DIMENSIONS, PROFILE, EmbeddingError
from app.services.hybrid import Candidate, fuse_candidates, keyword_candidates, semantic_statement

VECTOR = [1.0] + [0.0] * (DIMENSIONS - 1)


class HybridTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        url = f"sqlite:///{Path(directory.name) / 'hybrid.db'}"
        self.engine = build_engine(url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        with Session(self.engine, expire_on_commit=False) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            self.snapshot = Snapshot(repository_id=repo.id, commit_sha='a' * 40, status='ready')
            other = Snapshot(repository_id=repo.id, commit_sha='b' * 40, status='ready')
            db.add_all([self.snapshot, other])
            db.flush()
            file = SourceFile(snapshot_id=self.snapshot.id, path='deadline.ts', content='code', functions=[], imports=[])
            foreign = SourceFile(snapshot_id=other.id, path='foreign.ts', content='code', functions=[], imports=[])
            db.add_all([file, foreign])
            db.flush()
            self.first = CodeChunk(id=uuid4(), file_id=file.id, start_line=1, end_line=1,
                                   kind='function', name='deadline', content='function deadline() {}', chunker_version='v1')
            self.second = CodeChunk(id=uuid4(), file_id=file.id, start_line=2, end_line=2,
                                    kind='window', content='const state = 1;', chunker_version='v1')
            db.add_all([self.first, self.second, CodeChunk(id=uuid4(), file_id=foreign.id,
                        start_line=1, end_line=1, kind='window', content='deadline secretForeign')])
            db.flush()
            db.add(ChunkEmbedding(chunk_id=self.first.id, profile=PROFILE, vector=VECTOR))
            db.commit()
        app = create_app(Settings(_env_file=None, environment='test', database_url=url))
        self.embedder = Mock(return_value=VECTOR)
        app.dependency_overrides[get_query_embedder] = lambda: self.embedder
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.endpoint = f'/snapshots/{self.snapshot.id}/search'

    def test_postgresql_query_has_vector_operator_snapshot_and_profile_filters(self):
        statement = semantic_statement(self.snapshot.id, VECTOR)
        compiled = statement.compile(dialect=postgresql.dialect())
        sql = str(compiled)
        self.assertIn('<=>', sql)
        self.assertIn('source_files.snapshot_id =', sql)
        self.assertIn('chunk_embeddings.profile =', sql)
        self.assertIn(PROFILE, compiled.params.values())

    def test_rank_fusion_deduplicates_and_rewards_agreement(self):
        a, b = Candidate(self.first, 'deadline.ts', 0.1), Candidate(self.second, 'deadline.ts', 0.2)
        fused = fuse_candidates([a, a, b], [b])
        self.assertEqual(len(fused), 2)
        self.assertEqual(fused[0][0].chunk.id, self.second.id)
        self.assertEqual(fused[0][2], ['semantic', 'keyword'])
        self.assertAlmostEqual(fused[1][1], 1 / 61)

    def test_keyword_query_is_snapshot_scoped_and_handles_stopwords(self):
        with Session(self.engine) as db:
            hits = keyword_candidates(db, self.snapshot.id, 'where is the deadline')
            self.assertEqual(hits[0].chunk.id, self.first.id)
            self.assertTrue(all(hit.path != 'foreign.ts' for hit in hits))
            self.assertEqual(keyword_candidates(db, self.snapshot.id, 'where is the'), [])

    def test_hybrid_response_reports_partial_coverage_and_citations(self):
        with patch('app.services.hybrid.semantic_candidates', return_value=[Candidate(self.first, 'deadline.ts', 0.2)]):
            response = self.client.post(self.endpoint, json={'query': '  find deadline  ', 'limit': 1})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body['total_chunks'], body['embedded_chunks']), (2, 1))
        self.assertTrue(body['warnings'])
        self.assertTrue(body['semantic_used'])
        self.assertEqual(body['items'][0]['matched_by'], ['semantic', 'keyword'])
        self.assertIn('/' + 'a' * 40 + '/', body['items'][0]['source_url'])
        self.embedder.assert_called_once_with('find deadline')

    def test_semantic_mode_does_not_use_keyword_candidates(self):
        with patch('app.services.hybrid.semantic_candidates', return_value=[Candidate(self.first, 'deadline.ts', 0.1)]), \
             patch('app.services.hybrid.keyword_candidates') as keyword:
            response = self.client.post(self.endpoint, json={'query': 'deadline', 'mode': 'semantic'})
        self.assertEqual(response.status_code, 200)
        keyword.assert_not_called()
        self.assertEqual(response.json()['items'][0]['matched_by'], ['semantic'])

    def test_no_vectors_fallback_and_semantic_rejection(self):
        with Session(self.engine) as db:
            db.execute(delete(ChunkEmbedding))
            db.commit()
        response = self.client.post(self.endpoint, json={'query': 'deadline'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['semantic_used'])
        self.assertTrue(response.json()['items'])
        self.assertEqual(self.client.post(self.endpoint, json={'query': 'deadline', 'mode': 'semantic'}).status_code, 409)
        self.embedder.assert_not_called()

    def test_provider_error_is_not_silently_replaced_by_keyword_results(self):
        self.embedder.side_effect = EmbeddingError('quota')
        self.assertEqual(self.client.post(self.endpoint, json={'query': 'deadline'}).status_code, 503)

    def test_validation_and_unknown_snapshot(self):
        for body in [{'query': ' '}, {'query': 'x', 'limit': 11}, {'query': 'x', 'mode': 'wrong'}]:
            self.assertEqual(self.client.post(self.endpoint, json=body).status_code, 422)
        self.assertEqual(self.client.post(f'/snapshots/{uuid4()}/search', json={'query': 'x'}).status_code, 404)
        self.embedder.assert_not_called()
