from urllib.parse import quote

from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from app.db.models import Repository, Snapshot, SourceFile
from app.schemas.retrieval import SearchHit, SearchResponse, SourceResponse

MAX_SOURCE_CHARS = 20_000


class SourceTooLarge(ValueError):
    pass


def source_url(repo: Repository, snapshot: Snapshot, path: str, start: int, end: int) -> str:
    anchor = f'L{start}' if start == end else f'L{start}-L{end}'
    return f'https://github.com/{repo.owner}/{repo.name}/blob/{snapshot.commit_sha}/{quote(path, safe="/")}#{anchor}'


def search_code(db: Session, repo: Repository, snapshot: Snapshot, query: str, limit: int) -> SearchResponse:
    # Literal substring matching, not regex or semantic search. Wildcards are escaped.
    path_match = SourceFile.path.icontains(query, autoescape=True)
    content_match = SourceFile.content.icontains(query, autoescape=True)
    score = case((path_match, 2), else_=0) + case((content_match, 1), else_=0)
    rows = db.scalars(select(SourceFile).where(
        SourceFile.snapshot_id == snapshot.id, or_(path_match, content_match),
    ).order_by(score.desc(), SourceFile.path).limit(limit + 1)).all()
    hits = []
    for file in rows[:limit]:
        lines = file.content.splitlines() or ['']
        index = next((i for i, line in enumerate(lines) if query.lower() in line.lower()), 0)
        line = lines[index]
        match = max(0, line.lower().find(query.lower()))
        start = max(0, match - 100)
        # A snippet is an excerpt of a line, not a complete source window.
        snippet = line[start:start + 400]
        hits.append(SearchHit(file_id=file.id, path=file.path, line=index + 1,
                              snippet=snippet, source_url=source_url(repo, snapshot, file.path, index + 1, index + 1)))
    return SearchResponse(snapshot_id=snapshot.id, commit_sha=snapshot.commit_sha,
                          query=query, items=hits, has_more=len(rows) > limit)


def read_source(repo: Repository, snapshot: Snapshot, file: SourceFile,
                start_line: int, limit: int) -> SourceResponse:
    lines = file.content.splitlines() or ['']
    if start_line > len(lines):
        raise ValueError('start_line exceeds the file length')
    selected = lines[start_line - 1:start_line - 1 + limit]
    content = '\n'.join(selected)
    if len(content) > MAX_SOURCE_CHARS:
        raise SourceTooLarge('Source window exceeds 20,000 characters; request fewer lines')
    end_line = start_line + len(selected) - 1
    return SourceResponse(file_id=file.id, snapshot_id=snapshot.id, commit_sha=snapshot.commit_sha,
                          path=file.path, start_line=start_line, end_line=end_line, total_lines=len(lines),
                          content=content, source_url=source_url(repo, snapshot, file.path, start_line, end_line))
