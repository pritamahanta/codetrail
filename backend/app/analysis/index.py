"""Usage: python -m app.analysis.index SNAPSHOT_UUID"""
import argparse
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath
from uuid import UUID

from sqlalchemy import delete, update, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from analyze import analyze
from app.analysis.chunks import build_chunks
from app.config import ROOT, Settings
from app.db.models import CodeChunk, Snapshot, SourceFile
from app.db.session import build_engine
from app.schemas.analysis import AnalysisResult


class IndexingError(Exception):
    pass


def prepare_files(snapshot_id: UUID, sha: str, folder: Path) -> list[SourceFile]:
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    if (not isinstance(manifest, dict) or manifest.get('snapshot_id') != str(snapshot_id)
            or manifest.get('commit_sha') != sha):
        raise ValueError('Manifest identity mismatch')
    paths = manifest.get('files')
    if (not isinstance(paths, list) or not paths or len(paths) > 3000
            or any(not isinstance(p, str) for p in paths) or len(set(paths)) != len(paths)):
        raise ValueError('Invalid manifest files')
    root = (folder / 'source').resolve()
    contents = {}
    for path in paths:
        relative = PurePosixPath(path)
        if relative.is_absolute() or '..' in relative.parts or '\\' in path:
            raise ValueError('Unsafe source path')
        source = root.joinpath(*relative.parts)
        if not source.resolve().is_relative_to(root) or source.is_symlink():
            raise ValueError('Source escapes snapshot')
        contents[path] = source.read_text(encoding='utf-8')
    result = AnalysisResult.model_validate(analyze(root))
    if len(result.files) != len(paths) or {file.path for file in result.files} != set(paths):
        raise ValueError('Analyzer files do not match manifest')
    rows = []
    for file in result.files:
        line_count = max(1, len(contents[file.path].splitlines()))
        for function in file.functions:
            if not function.start_line <= function.end_line <= line_count:
                raise ValueError('Invalid function source range')
        for item in file.imports:
            if item.line > line_count or (item.target is not None and item.target not in contents):
                raise ValueError('Invalid import source location')
        rows.append(SourceFile(snapshot_id=snapshot_id, path=file.path, content=contents[file.path],
                               functions=[f.model_dump() for f in file.functions],
                               imports=[i.model_dump() for i in file.imports]))
    return rows


def index_snapshot(engine, snapshot_id: UUID, storage: Path) -> int:
    with Session(engine) as db:
        snapshot = db.get(Snapshot, snapshot_id)
        if snapshot is None:
            raise IndexingError('Snapshot not found')
        if snapshot.status == 'ready':
            return 0
        sha = snapshot.commit_sha
        claimed = db.execute(update(Snapshot).where(
            Snapshot.id == snapshot_id, Snapshot.status.in_(['pending', 'failed']),
        ).values(status='indexing', error=None)).rowcount
        db.commit()
        if not claimed:
            raise IndexingError('Snapshot is already indexing')
    try:
        rows = prepare_files(snapshot_id, sha, storage / str(snapshot_id))
        with Session(engine) as db:
            db.execute(delete(CodeChunk).where(CodeChunk.file_id.in_(
                select(SourceFile.id).where(SourceFile.snapshot_id == snapshot_id),
            )))
            db.execute(delete(SourceFile).where(SourceFile.snapshot_id == snapshot_id))
            db.add_all(rows)
            db.flush()
            db.add_all([chunk for file in rows for chunk in build_chunks(file)])
            db.execute(update(Snapshot).where(Snapshot.id == snapshot_id).values(status='ready', error=None))
            db.commit()
        return len(rows)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError, SQLAlchemyError) as exc:
        with Session(engine) as db:
            db.execute(update(Snapshot).where(Snapshot.id == snapshot_id, Snapshot.status == 'indexing').values(
                status='failed', error='Structural indexing failed; check download, manifest, and analyzer setup',
            ))
            db.commit()
        raise IndexingError('Indexing failed; check downloaded files and Node dependencies') from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot_id', type=UUID)
    args = parser.parse_args()
    engine = build_engine(Settings().database_url.get_secret_value())
    try:
        count = index_snapshot(engine, args.snapshot_id, ROOT.parent / '.data' / 'snapshots')
        print(f'Indexed {count} files' if count else 'Snapshot is already ready')
        return 0
    except (IndexingError, SQLAlchemyError) as exc:
        print(f'Error: {exc}' if isinstance(exc, IndexingError) else 'Error: database access failed', file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
