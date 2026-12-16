from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from app.db.models import Repository, Snapshot, SourceFile
from app.schemas.navigation import FunctionItem, FunctionPage, ImportRelation, NeighborPage
from app.services.retrieval import source_url


def navigation_file(db: Session, snapshot_id: UUID, file_id: UUID) -> SourceFile | None:
    return db.scalar(select(SourceFile).where(SourceFile.id == file_id, SourceFile.snapshot_id == snapshot_id)
                     .options(load_only(SourceFile.id, SourceFile.path, SourceFile.functions, SourceFile.imports)))


def file_functions(repo: Repository, snapshot: Snapshot, file: SourceFile,
                   offset: int, limit: int) -> FunctionPage:
    items = []
    for index, function in enumerate(file.functions[offset:offset + limit], start=offset):
        items.append(FunctionItem(**function, index=index, source_url=source_url(
            repo, snapshot, file.path, function['start_line'], function['end_line'],
        )))
    return FunctionPage(snapshot_id=snapshot.id, commit_sha=snapshot.commit_sha, file_id=file.id,
                        path=file.path, items=items, total=len(file.functions), offset=offset, limit=limit)


def file_neighbors(db: Session, repo: Repository, snapshot: Snapshot, file: SourceFile,
                   direction: str, offset: int, limit: int) -> NeighborPage:
    # Reverse lookup uses metadata only, bounded by the ingestion file quota.
    rows = db.execute(select(SourceFile.id, SourceFile.path, SourceFile.imports)
                      .where(SourceFile.snapshot_id == snapshot.id).order_by(SourceFile.path)).all()
    by_path = {row.path: row for row in rows}
    relations = {}
    for row in rows:
        for declaration in row.imports:
            target = by_path.get(declaration['target'])
            outgoing = row.id == file.id and direction in {'outgoing', 'both'}
            incoming = target is not None and target.id == file.id and direction in {'incoming', 'both'}
            if not outgoing and not incoming:
                continue
            key = (row.id, target.id if target else None, declaration['line'], declaration['specifier'])
            relations[key] = ImportRelation(
                source_file_id=row.id, source_path=row.path,
                target_file_id=target.id if target else None, target_path=target.path if target else None,
                specifier=declaration['specifier'], line=declaration['line'], resolved=target is not None,
                source_url=source_url(repo, snapshot, row.path, declaration['line'], declaration['line']),
            )
    ordered = sorted(relations.values(), key=lambda item: (
        item.source_path, item.line, item.specifier, item.target_path or '',
    ))
    return NeighborPage(snapshot_id=snapshot.id, commit_sha=snapshot.commit_sha, file_id=file.id,
                        path=file.path, direction=direction, items=ordered[offset:offset + limit],
                        total=len(ordered), offset=offset, limit=limit)
