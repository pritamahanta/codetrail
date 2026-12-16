import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import event, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import ROOT
from app.db.models import Base, Repository, Snapshot
from app.db.session import build_engine


class DatabaseTests(unittest.TestCase):
    """Portable migration tests; real PostgreSQL verification is a separate step."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.url = f"sqlite:///{Path(self.directory.name) / 'test.db'}"
        self.environment = patch.dict(os.environ, {"CODETRAIL_DATABASE_URL": self.url})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.config = Config(str(ROOT / "alembic.ini"))
        command.upgrade(self.config, "head")
        self.engine = build_engine(self.url)
        self.addCleanup(self.engine.dispose)

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")

    def test_migration_matches_models_and_can_downgrade(self):
        with self.engine.connect() as connection:
            differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
            self.assertEqual(differences, [])
        command.downgrade(self.config, "base")
        self.assertNotIn("repositories", inspect(self.engine).get_table_names())
        self.assertNotIn("snapshots", inspect(self.engine).get_table_names())
        command.upgrade(self.config, "head")
        self.assertIn("snapshots", inspect(self.engine).get_table_names())

    def test_defaults_uniqueness_and_status_constraints(self):
        with Session(self.engine) as session:
            repo = Repository(owner="example", name="demo")
            session.add(repo)
            session.flush()
            snapshot = Snapshot(repository_id=repo.id, commit_sha="a" * 40)
            session.add(snapshot)
            session.commit()
            self.assertEqual(snapshot.status, "pending")
            self.assertIsNotNone(snapshot.created_at)
            for duplicate in (
                Repository(owner="example", name="demo"),
                Snapshot(repository_id=repo.id, commit_sha="a" * 40),
                Snapshot(repository_id=repo.id, commit_sha="b" * 40, status="invalid"),
            ):
                session.add(duplicate)
                with self.assertRaises(IntegrityError):
                    session.commit()
                session.rollback()

    def test_session_close_rolls_back_uncommitted_changes(self):
        with Session(self.engine) as session:
            session.add(Repository(owner="example", name="temporary"))
            session.flush()
        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(Repository)))
