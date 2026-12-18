from dataclasses import dataclass, field
import json
from time import monotonic
from typing import Callable
from uuid import UUID

import httpx
from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agent.schemas import Evidence, ToolEvent
from app.db.models import Repository, Snapshot, SourceFile
from app.schemas.retrieval import ChunkSearchRequest
from app.services.embeddings import EmbeddingError, GeminiEmbeddings
from app.services.hybrid import retrieve_chunks
from app.services.navigation import file_functions, file_neighbors, navigation_file
from app.services.retrieval import SourceTooLarge, read_source, search_code


@dataclass
class InvestigationContext:
    engine: Engine
    snapshot_id: UUID
    api_key: str = field(repr=False)
    use_semantic: bool = True
    evidence: dict[str, Evidence] = field(default_factory=dict)
    events: list[ToolEvent] = field(default_factory=list)
    hybrid_calls: int = 0
    auto_source_reads: int = 0
    progress: Callable[[str, dict], None] | None = field(default=None, repr=False)

    def records(self, db):
        snapshot = db.get(Snapshot, self.snapshot_id)
        if snapshot is None or snapshot.status != 'ready':
            raise ValueError('Snapshot is not ready')
        return snapshot, db.get(Repository, snapshot.repository_id)

    def call(self, name, arguments, function):
        number = len(self.events) + 1
        if self.progress is not None:
            self.progress("tool_started", {"number": number, "tool": name})
        started = monotonic()
        ok = True
        try:
            result = function()
        except (ValueError, EmbeddingError) as exc:
            ok, result = False, {'error': str(exc)[:500]}
        except SQLAlchemyError:
            ok, result = False, {'error': 'Database tool failed; check the local index'}
        self.events.append(ToolEvent(tool=name, arguments=arguments, ok=ok,
                                     duration_ms=int((monotonic() - started) * 1000),
                                     result_chars=len(json.dumps(result))))
        if self.progress is not None:
            self.progress("tool_finished", {"number": number, "tool": name, "ok": ok,
                                             "duration_ms": self.events[-1].duration_ms})
        return result

    def search(self, query, mode):
        with Session(self.engine) as db:
            snapshot, repo = self.records(db)
            if mode == 'keyword':
                return search_code(db, repo, snapshot, query, 4).model_dump(mode='json')
            if not self.use_semantic or self.hybrid_calls >= 2:
                raise ValueError('Hybrid search is unavailable or its two-call budget is used; use keyword')
            self.hybrid_calls += 1
            with httpx.Client(timeout=20) as client:
                provider = GeminiEmbeddings(self.api_key, client)
                result = retrieve_chunks(db, repo, snapshot, ChunkSearchRequest(query=query, limit=4), provider.query)
            return {'warnings': result.warnings, 'embedded_chunks': result.embedded_chunks,
                    'total_chunks': result.total_chunks, 'items': [
                        {'file_id': str(item.file_id), 'path': item.path, 'start_line': item.start_line,
                         'end_line': item.end_line, 'excerpt': item.content[:400]}
                        for item in result.items]}

    def search_with_evidence(self, query, mode):
        """Attach a verified source window to the top hit, not just an excerpt."""
        result = self.search(query, mode)
        result['source_evidence'] = None
        if not result['items'] or self.auto_source_reads >= 4:
            return result
        hit = result['items'][0]
        self.auto_source_reads += 1
        try:
            result['source_evidence'] = self.read(
                UUID(hit['file_id']), hit.get('line', hit.get('start_line', 1)), 24,
            )
        except ValueError:
            result['source_evidence_warning'] = 'Top hit could not be read; try another source window'
        return result

    def read(self, file_id, start_line, limit):
        with Session(self.engine) as db:
            snapshot, repo = self.records(db)
            file = db.scalar(select(SourceFile).where(SourceFile.id == file_id, SourceFile.snapshot_id == snapshot.id))
            if file is None:
                raise ValueError('File not found in this snapshot')
            while True:
                try:
                    result = read_source(repo, snapshot, file, start_line, limit)
                    if len(result.content) <= 6000:
                        break
                except SourceTooLarge:
                    pass
                if limit == 1:
                    raise ValueError('Source line exceeds the agent evidence limit')
                limit = max(1, limit // 2)
            for item in self.evidence.values():
                if (item.file_id, item.start_line, item.end_line) == (file_id, result.start_line, result.end_line):
                    return item.model_dump(mode='json')
            evidence_id = f'E{len(self.evidence) + 1}'
            evidence = Evidence(**result.model_dump(), evidence_id=evidence_id)
            self.evidence[evidence_id] = evidence
            return evidence.model_dump(mode='json')

    def inspect(self, file_id, direction, offset):
        with Session(self.engine) as db:
            snapshot, repo = self.records(db)
            file = navigation_file(db, snapshot.id, file_id)
            if file is None:
                raise ValueError('File not found in this snapshot')
            functions = file_functions(repo, snapshot, file, offset, 8)
            imports = file_neighbors(db, repo, snapshot, file, direction, offset, 8)
            output = {'file_id': str(file_id), 'path': file.path, 'offset': offset,
                      'function_total': functions.total, 'import_total': imports.total,
                      'functions': [item.model_dump(mode='json') for item in functions.items],
                      'imports': [item.model_dump(mode='json') for item in imports.items]}
            while len(json.dumps(output)) > 8000 and (output['imports'] or output['functions']):
                (output['imports'] or output['functions']).pop()
            return output
