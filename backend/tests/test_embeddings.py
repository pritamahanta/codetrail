import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import httpx
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.config import ROOT, Settings
from app.analysis.chunks import backfill_chunks
from app.db.models import Base, ChunkEmbedding, CodeChunk, Repository, Snapshot, SourceFile
from app.db.session import build_engine
from app.main import create_app
from app.services.embedding_store import embed_snapshot, embedding_counts
from app.services.embeddings import DIMENSIONS, MODEL, PROFILE, EmbeddingError, GeminiEmbeddings


VECTOR = [1.0] + [0.0] * (DIMENSIONS - 1)


class GeminiTests(unittest.TestCase):
    def test_payload_format_and_normalization(self):
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={'embedding': {'values': [2.0] * DIMENSIONS}})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            provider = GeminiEmbeddings('test-key', client)
            values = provider.document('function run() {}', 'run.ts')
            provider.query('where does execution start?')
        self.assertAlmostEqual(math.hypot(*values), 1.0)
        body = json.loads(requests[0].content)
        self.assertEqual(body['model'], f'models/{MODEL}')
        self.assertEqual(body['embedContentConfig'], {'outputDimensionality': DIMENSIONS, 'autoTruncate': False})
        self.assertTrue(body['content']['parts'][0]['text'].startswith('title: run.ts | text:'))
        self.assertIn('task: code retrieval | query:', json.loads(requests[1].content)['content']['parts'][0]['text'])
        self.assertNotIn('test-key', str(requests[0].url))

    def test_missing_key(self):
        with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as client:
            with self.assertRaises(EmbeddingError):
                GeminiEmbeddings('', client)

    def test_provider_errors(self):
        for status in [400, 401, 403, 404, 429, 503]:
            with self.subTest(status=status), httpx.Client(transport=httpx.MockTransport(
                lambda request: httpx.Response(status, json={'error': 'not exposed'})
            )) as client:
                with self.assertRaises(EmbeddingError):
                    GeminiEmbeddings('test-key', client).query('query')

    def test_invalid_vectors_are_rejected(self):
        for values in [[], [0.0] * DIMENSIONS, [True] * DIMENSIONS, [float('nan')] * DIMENSIONS]:
            with self.subTest(first=values[:1]), httpx.Client(transport=httpx.MockTransport(
                lambda request: httpx.Response(200, text=json.dumps({'embedding': {'values': values}}))
            )) as client:
                with self.assertRaises(EmbeddingError):
                    GeminiEmbeddings('test-key', client).query('query')

    def test_network_failure(self):
        def handler(request):
            raise httpx.ReadTimeout('timeout', request=request)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(EmbeddingError):
                GeminiEmbeddings('test-key', client).query('query')


class EmbeddingStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.url = f"sqlite:///{Path(temporary.name) / 'embedding.db'}"
        self.engine = build_engine(self.url)
        self.addCleanup(self.engine.dispose)
        @event.listens_for(self.engine, 'connect')
        def foreign_keys(connection, record):
            connection.execute('PRAGMA foreign_keys=ON')
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            snapshot = Snapshot(repository_id=repo.id, commit_sha='a' * 40, status='ready')
            db.add(snapshot)
            db.flush()
            file = SourceFile(snapshot_id=snapshot.id, path='a.ts', content='one\ntwo', functions=[], imports=[])
            db.add(file)
            db.flush()
            chunks = [CodeChunk(id=uuid4(), file_id=file.id, start_line=i, end_line=i,
                                kind='window', content=text) for i, text in [(1, 'one'), (2, 'two')]]
            db.add_all(chunks)
            db.commit()
            self.snapshot_id = snapshot.id
            self.chunk_id = chunks[0].id

    def test_limit_resume_counts_and_api(self):
        provider = Mock()
        provider.document.return_value = VECTOR
        self.assertEqual(embed_snapshot(self.engine, self.snapshot_id, provider, 1), 1)
        self.assertEqual(embed_snapshot(self.engine, self.snapshot_id, provider, 10), 1)
        self.assertEqual(embed_snapshot(self.engine, self.snapshot_id, provider, 10), 0)
        self.assertEqual(provider.document.call_count, 2)
        with Session(self.engine) as db:
            self.assertEqual(embedding_counts(db, self.snapshot_id), (2, 2))
            row = db.get(ChunkEmbedding, (self.chunk_id, PROFILE))
            self.assertEqual(len(row.vector), DIMENSIONS)
        with TestClient(create_app(Settings(_env_file=None, environment='test', database_url=self.url))) as client:
            response = client.get(f'/snapshots/{self.snapshot_id}/embeddings')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['pending_chunks'], 0)

    def test_partial_success_survives_provider_failure(self):
        provider = Mock()
        provider.document.side_effect = [VECTOR, EmbeddingError('quota')]
        with self.assertRaises(EmbeddingError):
            embed_snapshot(self.engine, self.snapshot_id, provider, 10)
        with Session(self.engine) as db:
            self.assertEqual(embedding_counts(db, self.snapshot_id), (2, 1))
            db.delete(db.get(CodeChunk, self.chunk_id))
            db.commit()
            self.assertIsNone(db.get(ChunkEmbedding, (self.chunk_id, PROFILE)))

    def test_unchanged_backfill_preserves_embeddings(self):
        backfill_chunks(self.engine, self.snapshot_id)
        provider = Mock()
        provider.document.return_value = VECTOR
        self.assertEqual(embed_snapshot(self.engine, self.snapshot_id, provider, 10), 1)
        backfill_chunks(self.engine, self.snapshot_id)
        self.assertEqual(embed_snapshot(self.engine, self.snapshot_id, provider, 10), 0)
        self.assertEqual(provider.document.call_count, 1)


class ComposeTests(unittest.TestCase):
    def test_all_named_volumes_are_declared_at_root(self):
        config = yaml.safe_load((ROOT.parent / 'compose.yaml').read_text())
        declared = config.get('volumes', {})
        for service in config['services'].values():
            for mount in service.get('volumes', []):
                source = mount.split(':', 1)[0]
                if '/' not in source and not source.startswith('.'):
                    self.assertIn(source, declared)
