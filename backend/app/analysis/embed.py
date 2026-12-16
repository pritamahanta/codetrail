"""Usage: python -m app.analysis.embed SNAPSHOT_UUID --limit 10"""
import argparse
import sys
from uuid import UUID

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.session import build_engine
from app.services.embeddings import EmbeddingError, GeminiEmbeddings
from app.services.embedding_store import embedding_counts, embed_snapshot


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot_id', type=UUID)
    parser.add_argument('--limit', type=int, choices=range(1, 101), default=10, metavar='1..100')
    args = parser.parse_args()
    settings = Settings()
    engine = build_engine(settings.database_url.get_secret_value())
    try:
        with httpx.Client(timeout=30) as client:
            provider = GeminiEmbeddings(settings.gemini_api_key.get_secret_value(), client)
            stored = embed_snapshot(engine, args.snapshot_id, provider, args.limit)
        with Session(engine) as db:
            total, done = embedding_counts(db, args.snapshot_id)
        print(f'Stored {stored} embeddings; {done}/{total} complete; {total - done} remaining')
        return 0
    except EmbeddingError as exc:
        print(f'Error: {exc}. Earlier successful embeddings remain saved.', file=sys.stderr)
        return 1
    except SQLAlchemyError:
        print('Error: database access failed; check PostgreSQL/vector migration', file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
