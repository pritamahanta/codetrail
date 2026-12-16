import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.chunks import MAX_CHARS, MAX_LINES, backfill_chunks, build_chunks
from app.config import Settings
from app.db.models import Base, CodeChunk, Repository, Snapshot, SourceFile
from app.db.session import build_engine
from app.main import create_app


class ChunkTests(unittest.TestCase):
    def file(self, content, functions=None):
        return SourceFile(id=uuid4(), snapshot_id=uuid4(), path='example.ts',
                          content=content, functions=functions or [], imports=[])

    def test_function_boundaries_and_gap_coverage(self):
        file = self.file('// setup\nfunction add() {\n  return 1;\n}\nadd();', [
            {'name': 'add', 'start_line': 2, 'end_line': 4},
        ])
        chunks = build_chunks(file)
        self.assertEqual([(c.start_line, c.end_line, c.kind) for c in chunks],
                         [(1, 1, 'window'), (2, 4, 'function'), (5, 5, 'window')])
        self.assertEqual(chunks[1].name, 'add')
        self.assertEqual(chunks[1].content, 'function add() {\n  return 1;\n}')

    def test_large_function_windows_overlap_and_preserve_source(self):
        lines = [f'const value{i} = {i};' for i in range(150)]
        file = self.file('\n'.join(lines), [{'name': 'large', 'start_line': 1, 'end_line': 150}])
        chunks = build_chunks(file)
        covered = set()
        for chunk in chunks:
            self.assertLessEqual(chunk.end_line - chunk.start_line + 1, MAX_LINES)
            self.assertLessEqual(len(chunk.content), MAX_CHARS)
            self.assertEqual(chunk.content, '\n'.join(lines[chunk.start_line - 1:chunk.end_line]))
            covered.update(range(chunk.start_line, chunk.end_line + 1))
        self.assertEqual(covered, set(range(1, 151)))
        self.assertLessEqual(chunks[1].start_line, chunks[0].end_line)

    def test_character_bound_empty_content_and_oversized_line(self):
        file = self.file('x' * (MAX_CHARS + 1) + '\nconst x = 1;')
        chunks = build_chunks(file)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].start_line, 2)
        self.assertEqual(build_chunks(self.file(' \n\n')), [])
        chunks = build_chunks(self.file('\n'.join(['x' * 2000] * 10)))
        self.assertTrue(all(len(c.content) <= MAX_CHARS for c in chunks))

    def test_deterministic_ids_change_with_content(self):
        file = self.file('const x = 1;')
        first = build_chunks(file)[0].id
        self.assertEqual(first, build_chunks(file)[0].id)
        file.content = 'const x = 2;'
        self.assertNotEqual(first, build_chunks(file)[0].id)

    def test_backfill_reuse_pagination_and_snapshot_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            url = f"sqlite:///{Path(directory) / 'chunks.db'}"
            engine = build_engine(url)
            try:
                Base.metadata.create_all(engine)
                with Session(engine) as db:
                    repo = Repository(owner='example', name='demo')
                    db.add(repo)
                    db.flush()
                    snapshot = Snapshot(repository_id=repo.id, commit_sha='a' * 40, status='ready')
                    other = Snapshot(repository_id=repo.id, commit_sha='b' * 40, status='ready')
                    db.add_all([snapshot, other])
                    db.flush()
                    file = self.file('function a() {}\na();', [{'name': 'a', 'start_line': 1, 'end_line': 1}])
                    file.snapshot_id = snapshot.id
                    db.add(file)
                    db.commit()
                    snapshot_id, other_id = snapshot.id, other.id
                self.assertEqual(backfill_chunks(engine, snapshot_id), 2)
                with Session(engine) as db:
                    ids = set(db.scalars(select(CodeChunk.id)).all())
                self.assertEqual(backfill_chunks(engine, snapshot_id), 2)
                with Session(engine) as db:
                    self.assertEqual(ids, set(db.scalars(select(CodeChunk.id)).all()))
                with TestClient(create_app(Settings(_env_file=None, environment='test', database_url=url))) as client:
                    page = client.get(f'/snapshots/{snapshot_id}/chunks', params={'limit': 1}).json()
                    self.assertTrue(page['has_more'])
                    self.assertEqual(page['items'][0]['kind'], 'function')
                    self.assertTrue(page['items'][0]['source_url'].endswith('#L1'))
                    self.assertEqual(client.get(f'/snapshots/{other_id}/chunks').json()['items'], [])
                with self.assertRaises(ValueError):
                    backfill_chunks(engine, uuid4())
            finally:
                engine.dispose()
