import asyncio
import json
import tempfile
from threading import Event
from concurrent.futures import ThreadPoolExecutor
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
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

    def parse_events(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.headers['content-type'].startswith('text/event-stream'))
        return [(frame.splitlines()[0].removeprefix('event: '),
                 json.loads(frame.splitlines()[1].removeprefix('data: ')))
                for frame in response.text.strip().split('\n\n') if frame.startswith('event: ')]

    def test_stream_sends_progress_then_one_saved_result(self):
        def run(*args, progress):
            progress('tool_started', {'number': 1, 'tool': 'read_source'})
            progress('tool_finished', {'number': 1, 'tool': 'read_source', 'ok': True, 'duration_ms': 1})
            return self.result()

        with TestClient(create_app(self.settings)) as client:
            with patch('app.routes.investigations.investigate', side_effect=run) as agent:
                response = client.post('/api' + self.endpoint, json={'question': 'Explain validation'},
                                       headers={'Accept': 'text/event-stream'})
            events = self.parse_events(response)
            self.assertEqual([name for name, _ in events],
                             ['started', 'tool_started', 'tool_finished', 'saving', 'result'])
            self.assertEqual(client.get('/investigations/' + events[-1][1]['id']).json(), events[-1][1])
            self.assertEqual(len(client.get(self.endpoint).json()['items']), 1)
            agent.assert_called_once()

    def test_stream_provider_failure_is_terminal_and_no_report_is_saved(self):
        with TestClient(create_app(self.settings)) as client:
            with patch('app.routes.investigations.investigate', side_effect=InvestigationFailure('Provider unavailable')):
                response = client.post(self.endpoint, json={'question': 'Explain validation'},
                                       headers={'Accept': 'text/event-stream'})
            self.assertEqual(self.parse_events(response), [('started', {}),
                             ('error', {'status': 503, 'detail': 'Provider unavailable'})])
            self.assertEqual(client.get(self.endpoint).json()['items'], [])

    def test_stream_preflight_returns_normal_http_error(self):
        with TestClient(create_app(self.settings)) as client:
            with patch('app.routes.investigations.investigate') as agent:
                response = client.post(f'/snapshots/{self.pending_id}/investigations',
                                       json={'question': 'Explain validation'},
                                       headers={'Accept': 'text/event-stream'})
            self.assertEqual(response.status_code, 409)
            agent.assert_not_called()

    def test_stream_public_concurrency_guard_holds_until_save(self):
        settings = Settings(_env_file=None, environment='production', database_url=self.settings.database_url,
                            write_token='private-owner-token', public_access_enabled=True,
                            public_client_daily_investigations=2)
        entered, release = Event(), Event()
        headers = {'Accept': 'text/event-stream'}
        payload = {'question': 'Explain validation', 'use_semantic': True}

        def run(*args, progress=None):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('Test timed out')
            return self.result()

        with TestClient(create_app(settings)) as client:
            with patch('app.routes.investigations.investigate', side_effect=run) as agent:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    first = pool.submit(client.post, self.endpoint, json=payload, headers=headers)
                    try:
                        self.assertTrue(entered.wait(5))
                        denied = client.post(self.endpoint, json=payload)
                        self.assertEqual(denied.status_code, 429)
                        self.assertIn('already running', denied.json()['detail'])
                    finally:
                        release.set()
                    self.assertEqual(self.parse_events(first.result(5))[-1][0], 'result')
                self.assertFalse(agent.call_args.args[2].use_semantic)
                self.assertEqual(client.post(self.endpoint, json=payload).status_code, 200)
                self.assertEqual(agent.call_count, 2)

    def test_progress_is_live_and_disconnect_keeps_public_guard_until_saved(self):
        settings = Settings(_env_file=None, environment='production', database_url=self.settings.database_url,
                            write_token='private-owner-token', public_access_enabled=True,
                            public_client_daily_investigations=2)
        app = create_app(settings)
        app.state.db_engine = self.engine
        release = Event()
        payload = {'question': 'Explain validation'}

        def run(*args, progress=None):
            progress('tool_started', {'number': 1, 'tool': 'read_source'})
            if not release.wait(5):
                raise RuntimeError('Test timed out')
            progress('tool_finished', {'number': 1, 'tool': 'read_source', 'ok': True, 'duration_ms': 1})
            return self.result()

        async def scenario():
            live, disconnected = asyncio.Event(), asyncio.Event()
            body_sent = False
            scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.3'},
                     'http_version': '1.1', 'scheme': 'http', 'method': 'POST',
                     'path': self.endpoint, 'raw_path': self.endpoint.encode(),
                     'query_string': b'', 'root_path': '', 'server': ('test', 80),
                     'client': ('127.0.0.1', 12345),
                     'headers': [(b'content-type', b'application/json'), (b'accept', b'text/event-stream')]}

            async def receive():
                nonlocal body_sent
                if not body_sent:
                    body_sent = True
                    return {'type': 'http.request', 'body': json.dumps(payload).encode(), 'more_body': False}
                await disconnected.wait()
                return {'type': 'http.disconnect'}

            async def send(message):
                if message['type'] == 'http.response.body' and b'event: tool_started' in message.get('body', b''):
                    live.set()

            task = asyncio.create_task(app(scope, receive, send))
            try:
                # The actual ASGI body arrives while the provider is still blocked.
                await asyncio.wait_for(live.wait(), 3)
                self.assertFalse(task.done())
                disconnected.set()
                await asyncio.sleep(0.05)
                self.assertFalse(task.done())
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                    denied = await client.post(self.endpoint, json=payload)
                    self.assertEqual(denied.status_code, 429)
                    self.assertIn('already running', denied.json()['detail'])
            finally:
                release.set()
                await asyncio.wait_for(task, 5)

        with patch('app.routes.investigations.investigate', side_effect=run) as agent:
            asyncio.run(scenario())
            agent.assert_called_once()
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(InvestigationReport)), 1)
