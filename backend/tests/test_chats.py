import hashlib
import json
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
from app.db.models import Base, ChatSession, InvestigationReport, Repository, Snapshot
from app.db.session import build_engine
from app.main import create_app


class ChatTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        url = f"sqlite:///{Path(folder.name) / 'chat.db'}"
        self.engine = build_engine(url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.settings = Settings(_env_file=None, environment='test', database_url=url)
        self.a = {'X-CodeTrail-Chat-Key': 'a' * 64}
        self.b = {'X-CodeTrail-Chat-Key': 'b' * 64}
        with Session(self.engine, expire_on_commit=False) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            first = Snapshot(repository_id=repo.id, commit_sha='a' * 40, status='ready')
            second = Snapshot(repository_id=repo.id, commit_sha='b' * 40, status='ready')
            db.add_all([first, second])
            db.commit()
            self.first, self.second = first.id, second.id
        self.endpoint = f'/snapshots/{self.first}/investigations'

    def result(self, engine, snapshot_id, payload, settings, **kwargs):
        return InvestigationResult(
            snapshot_id=snapshot_id, commit_sha='a' * 40, question=payload.question, model='test',
            status='insufficient_evidence', findings=[], proposed_changes=[], uncertainties=['Not enough evidence'],
            evidence=[], tool_events=[], total_chunks=0, embedded_chunks=0, model_requests=1,
            input_tokens=10, output_tokens=5,
        )

    def test_new_chat_is_atomic_and_owner_history_isolated_across_aliases(self):
        with TestClient(create_app(self.settings)) as client, patch(
                'app.routes.investigations.investigate', side_effect=self.result) as agent:
            legacy = client.post(self.endpoint, json={'question': 'Legacy question'}).json()
            first = client.post('/api' + self.endpoint, json={'question': 'First question', 'new_chat': True},
                                headers=self.a)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(first.headers['cache-control'], 'no-store')
            saved = first.json()
            chat_id = saved['chat_session_id']
            self.assertTrue(chat_id)
            self.assertEqual(client.get('/api/chat-sessions', headers=self.a).json()['items'][0]['title'], 'First question')
            self.assertEqual(client.get('/chat-sessions', headers=self.b).json()['items'], [])
            self.assertEqual(client.get('/chat-sessions').status_code, 401)
            self.assertEqual(client.get(self.endpoint).json()['items'][0]['id'], legacy['id'])
            history = client.get(self.endpoint, params={'chat_session_id': chat_id}, headers=self.a)
            self.assertEqual([item['id'] for item in history.json()['items']], [saved['id']])
            self.assertEqual(client.get(self.endpoint, params={'chat_session_id': chat_id}, headers=self.b).status_code, 404)
            self.assertEqual(client.get('/investigations/' + saved['id'], headers=self.b).status_code, 404)
            self.assertEqual(client.get('/investigations/' + saved['id']).json()['detail'], 'Investigation not found')
            self.assertEqual(client.get('/api/investigations/' + saved['id'], headers=self.a).json(), saved)
            self.assertEqual(client.get('/investigations/' + legacy['id']).json(), legacy)
            another = client.post(self.endpoint, json={'question': 'Second question', 'chat_session_id': chat_id},
                                  headers=self.a).json()
            self.assertEqual(another['chat_session_id'], chat_id)
            self.assertEqual(len(client.get(self.endpoint, params={'chat_session_id': chat_id}, headers=self.a).json()['items']), 2)
            self.assertEqual(agent.call_count, 3)
        # A fresh app with the same credential can recover the session.
        with TestClient(create_app(self.settings)) as client:
            self.assertEqual(client.get('/chat-sessions', headers=self.a).json()['items'][0]['id'], chat_id)
        with Session(self.engine) as db:
            chat = db.scalar(select(ChatSession))
            self.assertEqual(chat.owner_key_hash, hashlib.sha256(bytes.fromhex(self.a['X-CodeTrail-Chat-Key'])).hexdigest())
            self.assertNotEqual(chat.owner_key_hash, self.a['X-CodeTrail-Chat-Key'])

    def test_foreign_session_and_wrong_snapshot_fail_before_provider(self):
        with TestClient(create_app(self.settings)) as client, patch(
                'app.routes.investigations.investigate', side_effect=self.result) as agent:
            chat = client.post(self.endpoint, json={'question': 'First question', 'new_chat': True},
                               headers=self.a).json()['chat_session_id']
            payload = {'question': 'Another question', 'chat_session_id': chat}
            self.assertEqual(client.post(self.endpoint, json=payload, headers=self.b).status_code, 404)
            self.assertEqual(client.post(self.endpoint, json=payload).status_code, 404)
            self.assertEqual(client.post(f'/snapshots/{self.second}/investigations', json=payload, headers=self.a).status_code, 404)
            self.assertEqual(client.post(self.endpoint, json={**payload, 'new_chat': True}, headers=self.a).status_code, 422)
            self.assertEqual(client.post(self.endpoint, json={'question': 'New chat', 'new_chat': True}).status_code, 401)
            self.assertEqual(client.post(self.endpoint, json={'question': 'New chat', 'new_chat': True},
                                         headers={'X-CodeTrail-Chat-Key': 'invalid'}).status_code, 401)
            self.assertEqual(agent.call_count, 1)

    def test_provider_or_report_save_failure_leaves_no_empty_chat(self):
        body = {'question': 'First question', 'new_chat': True}
        with TestClient(create_app(self.settings)) as client:
            with patch('app.routes.investigations.investigate', side_effect=InvestigationFailure('Unavailable')):
                self.assertEqual(client.post(self.endpoint, json=body, headers=self.a).status_code, 503)
            with (patch('app.routes.investigations.investigate', side_effect=self.result),
                  patch('app.routes.investigations.save_report', side_effect=SQLAlchemyError())):
                self.assertEqual(client.post(self.endpoint, json=body, headers=self.a).status_code, 503)
            with (patch('app.routes.investigations.investigate', side_effect=self.result),
                  patch('sqlalchemy.orm.Session.commit', side_effect=SQLAlchemyError('commit failed'))):
                self.assertEqual(client.post(self.endpoint, json=body, headers=self.a).status_code, 503)
            self.assertEqual(client.get('/chat-sessions', headers=self.a).json()['items'], [])
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(InvestigationReport)), 0)

    def test_sse_creates_session_and_public_rename_does_not_spend_provider_quota(self):
        settings = Settings(_env_file=None, environment='production', database_url=self.settings.database_url,
                            write_token='private-owner-token', public_access_enabled=True,
                            public_client_daily_investigations=1)
        with TestClient(create_app(settings), base_url='https://testserver') as client, patch(
                'app.routes.investigations.investigate', side_effect=self.result) as agent:
            response = client.post('/api' + self.endpoint, json={'question': 'Explain validation', 'new_chat': True},
                                   headers={**self.a, 'Accept': 'text/event-stream'})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn('no-store', response.headers['cache-control'])
            final = response.text.strip().split('\n\n')[-1].splitlines()
            self.assertEqual(final[0], 'event: result')
            saved = json.loads(final[1].removeprefix('data: '))
            url = '/api/chat-sessions/' + saved['chat_session_id']
            self.assertFalse(agent.call_args.args[2].use_semantic)
            self.assertEqual(client.patch(url, headers=self.b, json={'title': 'Wrong owner'}).status_code, 404)
            self.assertEqual(client.patch(url, headers={'Authorization': 'Bearer private-owner-token', **self.b},
                                          json={'title': 'Wrong key'}).status_code, 404)
            self.assertEqual(client.patch(url, headers=self.a, json={'title': '   '}).status_code, 422)
            self.assertEqual(client.patch(url, headers={**self.a, 'Authorization': 'Bearer wrong'},
                                          json={'title': 'Wrong token'}).status_code, 401)
            renamed = client.patch(url, headers=self.a, json={'title': ' My   chat '})
            self.assertEqual(renamed.status_code, 200, renamed.text)
            self.assertEqual(renamed.json()['title'], 'My chat')
            self.assertNotIn('owner_key_hash', renamed.json())
            self.assertEqual(client.get('/chat-sessions', headers=self.a).json()['items'][0]['title'], 'My chat')
            self.assertEqual(client.post(self.endpoint, headers=self.a, json={'question': 'Again', 'new_chat': True}).status_code, 429)
            agent.assert_called_once()
        readonly = Settings(_env_file=None, environment='production', database_url=self.settings.database_url)
        with TestClient(create_app(readonly)) as client:
            self.assertEqual(client.get('/chat-sessions', headers=self.a).status_code, 200)
            self.assertEqual(client.patch(url, headers=self.a, json={'title': 'Not permitted'}).status_code, 403)

    def test_session_storage_failure_is_detected_before_provider(self):
        ChatSession.__table__.drop(self.engine)
        with TestClient(create_app(self.settings)) as client, patch('app.routes.investigations.investigate') as agent:
            response = client.post(self.endpoint, json={'question': 'First question', 'new_chat': True}, headers=self.a)
            self.assertEqual(response.status_code, 503)
            self.assertIn('0007', response.json()['detail'])
            agent.assert_not_called()
