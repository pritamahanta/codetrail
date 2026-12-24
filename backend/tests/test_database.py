import os
import tempfile
import unittest
from uuid import uuid4
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import event, inspect, select, MetaData, Table
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import ROOT
from app.db.models import Base, Repository, Snapshot, ChatSession, InvestigationReport, UserAccount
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

    def test_chat_session_schema_prevents_cross_snapshot_reports(self):
        with Session(self.engine) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            first = Snapshot(repository_id=repo.id, commit_sha='a' * 40)
            second = Snapshot(repository_id=repo.id, commit_sha='b' * 40)
            db.add_all([first, second])
            db.flush()
            chat = ChatSession(snapshot_id=first.id, owner_key_hash='a' * 64)
            db.add(chat)
            db.commit()
            self.assertEqual(chat.title, 'New chat')
            self.assertIsNotNone(chat.created_at)
            self.assertIsNotNone(chat.updated_at)
            db.add(InvestigationReport(snapshot_id=second.id, chat_session_id=chat.id,
                                       question='Wrong snapshot', status='answered', result={}))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()
            db.add(InvestigationReport(snapshot_id=first.id, chat_session_id=chat.id,
                                       question='Correct snapshot', status='answered', result={}))
            db.add(InvestigationReport(snapshot_id=second.id, question='Legacy report',
                                       status='answered', result={}))
            db.commit()
            self.assertEqual(len(db.scalars(select(InvestigationReport)).all()), 2)
        with self.assertRaisesRegex(RuntimeError, 'chat sessions exist'):
            command.downgrade(self.config, '0006')
        self.assertIn('chat_sessions', inspect(self.engine).get_table_names())

    def test_chat_migration_preserves_existing_report_on_upgrade_and_downgrade(self):
        command.downgrade(self.config, '0006')
        with Session(self.engine, expire_on_commit=False) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            snapshot = Snapshot(repository_id=repo.id, commit_sha='a' * 40)
            db.add(snapshot)
            db.commit()
            snapshot_id = snapshot.id
        report_id = uuid4()
        original = {'question': 'Existing question', 'evidence': [{'evidence_id': 'E1'}]}
        with self.engine.begin() as connection:
            reports = Table('investigation_reports', MetaData(), autoload_with=connection)
            connection.execute(reports.insert().values(id=report_id.hex, snapshot_id=snapshot_id.hex,
                               question='Existing question', status='answered', result=original))
            before = connection.execute(select(reports).where(reports.c.id == report_id.hex)).one()
        command.upgrade(self.config, 'head')
        with Session(self.engine) as db:
            report = db.get(InvestigationReport, report_id)
            self.assertIsNone(report.chat_session_id)
            self.assertEqual(report.result, original)
            self.assertEqual(report.created_at, before.created_at)
            self.assertEqual(report.snapshot_id, snapshot_id)
        command.downgrade(self.config, '0006')
        with self.engine.connect() as connection:
            reports = Table('investigation_reports', MetaData(), autoload_with=connection)
            after = connection.execute(select(reports).where(reports.c.id == report_id.hex)).one()
            self.assertEqual(after, before)
            self.assertNotIn('chat_sessions', inspect(connection).get_table_names())
        command.upgrade(self.config, 'head')

    def test_account_chat_migration_preserves_browser_chats_and_reports(self):
        command.downgrade(self.config, '0008')
        with Session(self.engine, expire_on_commit=False) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            snapshot = Snapshot(repository_id=repo.id, commit_sha='a' * 40)
            db.add(snapshot)
            db.commit()
            snapshot_id = snapshot.id
        chat_id, report_id = uuid4(), uuid4()
        with self.engine.begin() as connection:
            chats = Table('chat_sessions', MetaData(), autoload_with=connection)
            reports = Table('investigation_reports', MetaData(), autoload_with=connection)
            connection.execute(chats.insert().values(id=chat_id.hex, snapshot_id=snapshot_id.hex,
                                                      owner_key_hash='a' * 64, title='Existing browser chat'))
            connection.execute(reports.insert().values(id=report_id.hex, snapshot_id=snapshot_id.hex,
                                chat_session_id=chat_id.hex, question='Existing question', status='answered', result={}))
        command.upgrade(self.config, 'head')
        with Session(self.engine) as db:
            chat = db.get(ChatSession, chat_id)
            self.assertEqual(chat.owner_key_hash, 'a' * 64)
            self.assertIsNone(chat.user_id)
            self.assertEqual(db.get(InvestigationReport, report_id).chat_session_id, chat_id)
        command.downgrade(self.config, '0008')
        command.upgrade(self.config, 'head')
        with Session(self.engine) as db:
            self.assertEqual(db.get(InvestigationReport, report_id).chat_session_id, chat_id)
            user = UserAccount(google_subject='test', email='test@example.com')
            db.add(user)
            db.commit()
            user_id = user.id
            for values in ({}, {'user_id': user_id, 'owner_key_hash': 'b' * 64}, {'owner_key_hash': 'short'}):
                db.add(ChatSession(snapshot_id=snapshot_id, **values))
                with self.assertRaises(IntegrityError):
                    db.commit()
                db.rollback()
            db.add(ChatSession(snapshot_id=snapshot_id, user_id=user_id))
            db.commit()
        with self.assertRaisesRegex(RuntimeError, 'account-owned chats exist'):
            command.downgrade(self.config, '0008')
