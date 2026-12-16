"""Usage: python -m app.analysis.chunks SNAPSHOT_UUID (backfill a ready snapshot)."""
import argparse
import hashlib
import sys
from uuid import UUID, uuid5

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import CodeChunk, Snapshot, SourceFile
from app.db.session import build_engine

MAX_LINES = 60
MAX_CHARS = 6000
OVERLAP_LINES = 5


def build_chunks(file: SourceFile) -> list[CodeChunk]:
    lines = file.content.splitlines()
    sections = []
    cursor = 1
    for function in sorted(file.functions, key=lambda f: (f['start_line'], f['end_line'])):
        start, end = function['start_line'], function['end_line']
        if not (cursor <= start <= end <= len(lines)):
            continue
        if start > cursor:
            sections.append((cursor, start - 1, 'window', None))
        sections.append((start, end, 'function', function['name'][:500]))
        cursor = end + 1
    if cursor <= len(lines):
        sections.append((cursor, len(lines), 'window', None))
    chunks = []
    for first, last, kind, name in sections:
        start = first
        while start <= last:
            if len(lines[start - 1]) > MAX_CHARS:
                # Keep oversized lines in source_files, but do not embed them.
                start += 1
                continue
            selected, chars = [], 0
            for number in range(start, min(last, start + MAX_LINES - 1) + 1):
                line = lines[number - 1]
                extra = len(line) + (1 if selected else 0)
                if chars + extra > MAX_CHARS:
                    break
                selected.append(line)
                chars += extra
            end = start + len(selected) - 1
            content = '\n'.join(selected)
            if content.strip():
                digest = hashlib.sha256(content.encode('utf-8')).hexdigest()
                chunks.append(CodeChunk(
                    id=uuid5(file.id, f'v1:{start}:{end}:{digest}'), file_id=file.id,
                    start_line=start, end_line=end, kind=kind, name=name,
                    content=content, chunker_version='v1',
                ))
            if end == last:
                break
            start = end + 1 if len(selected) <= OVERLAP_LINES else end - OVERLAP_LINES + 1
    return chunks


def backfill_chunks(engine, snapshot_id: UUID) -> int:
    with Session(engine) as db:
        snapshot = db.scalar(select(Snapshot).where(Snapshot.id == snapshot_id).with_for_update())
        if snapshot is None or snapshot.status != 'ready':
            raise ValueError('Snapshot must exist and be ready before chunking')
        files = db.scalars(select(SourceFile).where(SourceFile.snapshot_id == snapshot_id)).all()
        chunks = [chunk for file in files for chunk in build_chunks(file)]
        file_ids = [file.id for file in files]
        expected = {chunk.id for chunk in chunks}
        existing = set(db.scalars(select(CodeChunk.id).where(CodeChunk.file_id.in_(file_ids))).all())
        db.execute(delete(CodeChunk).where(CodeChunk.file_id.in_(file_ids), CodeChunk.id.not_in(expected)))
        # Preserve unchanged rows and their paid embeddings on repeated backfills.
        db.add_all([chunk for chunk in chunks if chunk.id not in existing])
        db.commit()
        return len(chunks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot_id', type=UUID)
    args = parser.parse_args()
    engine = build_engine(Settings().database_url.get_secret_value())
    try:
        print(f'Stored {backfill_chunks(engine, args.snapshot_id)} code chunks')
        return 0
    except ValueError as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    except SQLAlchemyError:
        print('Error: database access failed; check migrations and PostgreSQL', file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
