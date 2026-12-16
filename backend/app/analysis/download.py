"""Usage: python -m app.analysis.download SNAPSHOT_UUID"""
import argparse
import sys
from uuid import UUID

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.analysis.archive import DownloadError, download_snapshot
from app.config import ROOT, Settings
from app.db.models import Repository, Snapshot
from app.db.session import build_engine


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot_id', type=UUID)
    args = parser.parse_args()
    engine = build_engine(Settings().database_url.get_secret_value())
    try:
        with Session(engine) as db:
            snapshot = db.get(Snapshot, args.snapshot_id)
            if snapshot is None:
                raise DownloadError("Snapshot not found; create it through the API first")
            repository = db.get(Repository, snapshot.repository_id)
            owner, name, sha = repository.owner, repository.name, snapshot.commit_sha
        with httpx.Client(timeout=15, headers={'User-Agent': 'CodeTrail', 'Accept-Encoding': 'identity'}) as client:
            result = download_snapshot(client, owner, name, sha, args.snapshot_id,
                                       ROOT.parent / '.data' / 'snapshots')
        print(result)
        return 0
    except (DownloadError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except SQLAlchemyError:
        print("Error: database access failed; check PostgreSQL, .env, and migrations", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
