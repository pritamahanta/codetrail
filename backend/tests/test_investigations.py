import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agent.runner import InvestigationFailure
from app.agent.schemas import InvestigationResult
from app.config import Settings
from app.db.models import Base, InvestigationReport, Repository, Snapshot
from app.db.session import build_engine
from app.main import create_app
from app.services.investigations import save_report


class InvestigationHistoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        url = f"sqlite:///{Path(temporary.name) / 'history.db'}"
        self.engine = build_engine(url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.settings = Settings(_env_file=None, environment='test', database_url=url, gemini_api_key='')
        with Session(self.engine, expire_on_commit=False) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            ready = Snapshot(repository_id=repo.id, commit_sha='a' * 40, status='ready')
            other = Snapshot(repository_id=repo.id, commit_sha='b' * 40, status='ready')
            pending = Snapshot(repository_id=repo.id, commit_sha='c' * 40)
            db.add_all([ready, other, pending])
            db.commit()
            self.snapshot_id, self.other_id, self.pending_id = ready.id, other.id, pending.id
        self.endpoint = f'/snapshots/{self.snapshot_id}/investigations'

    def result(self, status='answered', snapshot_id=None):
        snapshot_id = snapshot_id or self.snapshot_id
        return InvestigationResult(
            snapshot_id=snapshot_id, commit_sha='a' * 40, question='What does validate do?', model='test-model',
            status=status, findings=[{'text': 'It checks positivity.', 'evidence_ids': ['E1']}]
            if status == 'answered' else [], proposed_changes=[], uncertainties=[] if status == 'answered' else ['Not enough evidence'],
            evidence=[{'file_id': uuid4(), 'snapshot_id': snapshot_id, 'commit_sha': 'a' * 40,
                       'path': 'validate.ts', 'start_line': 1, 'end_line': 1, 'total_lines': 1,
                       'content': 'return n > 0;', 'source_url': 'https://github.com/example/demo/blob/' + 'a' * 40 + '/validate.ts#L1',
                       'evidence_id': 'E1'}],
            tool_events=[{'tool': 'read_source', 'arguments': {'start_line': 1}, 'ok': True,
                          'duration_ms': 1, 'result_chars': 13}],
            total_chunks=10, embedded_chunks=1, model_requests=2, input_tokens=100, output_tokens=20,
        )

    def test_post_saves_full_report_and_get_survives_app_restart(self):
        with patch('app.routes.investigations.investigate', return_value=self.result()) as agent:
            with TestClient(create_app(self.settings)) as client:
                response = client.post(self.endpoint, json={'question': 'What does validate do?'})
                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                self.assertTrue(body['id'])
                self.assertTrue(body['created_at'])
            with TestClient(create_app(self.settings)) as client:
                restored = client.get(f"/investigations/{body['id']}")
                self.assertEqual(restored.status_code, 200)
                self.assertEqual(restored.json(), body)
                history = client.get(self.endpoint).json()
            self.assertEqual(agent.call_count, 1)
            self.assertEqual(history['items'][0]['id'], body['id'])
            self.assertNotIn('evidence', history['items'][0])
            self.assertNotIn('tool_events', history['items'][0])

    def test_public_agent_cannot_use_semantic_and_owner_can(self):
        settings = Settings(_env_file=None, environment='production', database_url=self.settings.database_url,
                            write_token='private-owner-token', public_access_enabled=True,
                            public_client_daily_investigations=1)
        with patch('app.routes.investigations.investigate', return_value=self.result()) as agent:
            with TestClient(create_app(settings)) as client:
                body = {'question': 'Explain validation', 'use_semantic': True}
                self.assertEqual(client.post(self.endpoint, json=body).status_code, 200)
                self.assertFalse(agent.call_args.args[2].use_semantic)
                self.assertEqual(client.post('/api' + self.endpoint, json=body).status_code, 429)
                self.assertEqual(agent.call_count, 1)
                self.assertEqual(client.post(self.endpoint, json=body,
                                             headers={'Authorization': 'Bearer private-owner-token'}).status_code, 200)
                self.assertTrue(agent.call_args.args[2].use_semantic)
                self.assertEqual(agent.call_count, 2)

    def test_all_returned_statuses_are_saved_and_history_is_scoped_and_paginated(self):
        expected = set()
        with Session(self.engine) as db:
            for status in ['answered', 'insufficient_evidence', 'limit_reached']:
                expected.add(str(save_report(db, self.result(status)).id))
            foreign = str(save_report(db, self.result(snapshot_id=self.other_id)).id)
        with TestClient(create_app(self.settings)) as client:
            first = client.get(self.endpoint, params={'limit': 2}).json()
            second = client.get(self.endpoint, params={'offset': 2, 'limit': 2}).json()
            self.assertTrue(first['has_more'])
            self.assertFalse(second['has_more'])
            actual = {row['id'] for row in first['items'] + second['items']}
            self.assertEqual(actual, expected)
            self.assertNotIn(foreign, actual)
            self.assertEqual(client.get(self.endpoint, params={'offset': 10}).json()['items'], [])

    def test_read_validation_and_empty_history(self):
        with TestClient(create_app(self.settings)) as client:
            self.assertEqual(client.get(f'/investigations/{uuid4()}').status_code, 404)
            self.assertEqual(client.get('/investigations/not-a-uuid').status_code, 422)
            self.assertEqual(client.get(f'/snapshots/{uuid4()}/investigations').status_code, 404)
            self.assertEqual(client.get(f'/snapshots/{self.pending_id}/investigations').json()['items'], [])
            for params in [{'limit': 0}, {'limit': 51}, {'offset': -1}]:
                self.assertEqual(client.get(self.endpoint, params=params).status_code, 422)

    def test_provider_failure_creates_no_report(self):
        with TestClient(create_app(self.settings)) as client:
            with patch('app.routes.investigations.investigate', side_effect=InvestigationFailure('Provider unavailable')):
                response = client.post(self.endpoint, json={'question': 'Explain validation'})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()['detail'], 'Provider unavailable')
            self.assertEqual(client.get(self.endpoint).json()['items'], [])

    def test_storage_failure_does_not_repeat_provider_execution(self):
        with TestClient(create_app(self.settings)) as client:
            with (patch('app.routes.investigations.investigate', return_value=self.result()) as agent,
                  patch('app.routes.investigations.save_report', side_effect=SQLAlchemyError('private database details'))):
                response = client.post(self.endpoint, json={'question': 'Explain validation'})
            self.assertEqual(response.status_code, 503)
            self.assertIn('retrying will call Gemini again', response.json()['detail'])
            self.assertNotIn('private database details', response.text)
            self.assertEqual(agent.call_count, 1)
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(InvestigationReport)), 0)

    def test_missing_migration_is_detected_before_provider_execution(self):
        InvestigationReport.__table__.drop(self.engine)
        with TestClient(create_app(self.settings)) as client:
            with patch('app.routes.investigations.investigate') as agent:
                response = client.post(self.endpoint, json={'question': 'Explain validation'})
            self.assertEqual(response.status_code, 503)
            self.assertIn('migration 0005', response.json()['detail'])
            agent.assert_not_called()
