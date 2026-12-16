import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from celery.exceptions import Retry
from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError
from sqlalchemy.orm import Session

from app.analysis.archive import DownloadError
from app.config import ROOT, Settings
from app.db.models import Base, Repository, Snapshot
from app.db.session import build_engine
from app.main import create_app
from app.workers.tasks import process_snapshot, run_snapshot


class JobTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.storage = Path(temporary.name)
        self.url = f"sqlite:///{self.storage / 'jobs.db'}"
        self.engine = build_engine(self.url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            snapshot = Snapshot(repository_id=repo.id, commit_sha='a' * 40)
            db.add(snapshot)
            db.commit()
            self.snapshot_id = snapshot.id
        self.endpoint = f'/snapshots/{self.snapshot_id}/index'
        app = create_app(Settings(_env_file=None, environment='test', database_url=self.url))
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def create_source(self, *args, **kwargs):
        folder = self.storage / str(self.snapshot_id)
        shutil.copytree(ROOT / 'fixtures' / 'tiny-app', folder / 'source')
        (folder / 'manifest.json').write_text(json.dumps({
            'snapshot_id': str(self.snapshot_id), 'commit_sha': 'a' * 40,
            'files': ['jobs.ts', 'applications.ts', 'controller.ts'],
        }))
        return folder / 'source'

    def state(self):
        with Session(self.engine) as db:
            return db.get(Snapshot, self.snapshot_id).status

    def test_enqueue_and_unknown_id(self):
        with patch('app.routes.jobs.run_snapshot.apply_async', return_value=Mock(id='task-id')) as publish:
            response = self.client.post(self.endpoint)
            self.assertEqual(response.status_code, 202)
            self.assertEqual(response.json()['task_id'], 'task-id')
            publish.assert_called_once_with(args=[str(self.snapshot_id)], retry=False)
            self.assertEqual(self.state(), 'pending')
            self.assertEqual(self.client.post(f'/snapshots/{uuid4()}/index').status_code, 404)
            self.assertEqual(publish.call_count, 1)

    def test_queue_unavailable_leaves_snapshot_unchanged(self):
        with patch('app.routes.jobs.run_snapshot.apply_async', side_effect=OperationalError('offline')):
            self.assertEqual(self.client.post(self.endpoint).status_code, 503)
            self.assertEqual(self.state(), 'pending')

    def test_pipeline_download_index_and_repeat(self):
        with patch('app.workers.tasks.httpx.Client'), \
             patch('app.workers.tasks.download_snapshot', side_effect=self.create_source) as download:
            process_snapshot(self.engine, self.snapshot_id, self.storage)
            self.assertEqual(self.state(), 'ready')
            process_snapshot(self.engine, self.snapshot_id, self.storage)
            self.assertEqual(download.call_count, 1)
        with patch('app.routes.jobs.run_snapshot.apply_async') as publish:
            self.assertEqual(self.client.post(self.endpoint).status_code, 200)
            publish.assert_not_called()

    def test_reuses_downloaded_source(self):
        self.create_source()
        with patch('app.workers.tasks.download_snapshot') as download:
            process_snapshot(self.engine, self.snapshot_id, self.storage)
            download.assert_not_called()
        self.assertEqual(self.state(), 'ready')

    def test_download_failure_is_visible(self):
        with patch('app.workers.tasks.httpx.Client'), \
             patch('app.workers.tasks.download_snapshot', side_effect=DownloadError('offline')):
            with self.assertRaises(DownloadError):
                process_snapshot(self.engine, self.snapshot_id, self.storage)
        self.assertEqual(self.state(), 'failed')

    def test_reclaims_former_worker_state_under_lock(self):
        self.create_source()
        with Session(self.engine) as db:
            db.get(Snapshot, self.snapshot_id).status = 'indexing'
            db.commit()
        process_snapshot(self.engine, self.snapshot_id, self.storage)
        self.assertEqual(self.state(), 'ready')

    def test_busy_lock_retries_without_processing(self):
        with patch('app.workers.tasks.Redis.from_url') as redis_factory, \
             patch.object(run_snapshot, 'retry', side_effect=Retry()) as retry, \
             patch('app.workers.tasks.process_snapshot') as process:
            redis = redis_factory.return_value
            redis.lock.return_value.acquire.return_value = False
            with self.assertRaises(Retry):
                run_snapshot.run(str(self.snapshot_id))
            process.assert_not_called()
            retry.assert_called_once_with(countdown=10, max_retries=None)
            redis.close.assert_called_once()

    def test_acquired_lock_is_released_on_failure(self):
        with patch('app.workers.tasks.Redis.from_url') as redis_factory, \
             patch('app.workers.tasks.build_engine') as engine_factory, \
             patch('app.workers.tasks.process_snapshot', side_effect=DownloadError('offline')):
            redis = redis_factory.return_value
            redis.lock.return_value.acquire.return_value = True
            with self.assertRaises(DownloadError):
                run_snapshot.run(str(self.snapshot_id))
            redis.lock.return_value.release.assert_called_once()
            engine_factory.return_value.dispose.assert_called_once()
