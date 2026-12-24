import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.schemas import InvestigationResult
from app.config import Settings
from app.db.models import Base, ChatSession, Repository, Snapshot
from app.db.session import build_engine
from app.main import create_app
from app.services.auth import create_login, session_cookie

ORIGIN = 'https://codetrail.example'
KEY = {'X-CodeTrail-Chat-Key': 'a' * 64}


class AccountChatTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        url = f"sqlite:///{Path(directory.name) / 'test.db'}"
        self.engine = build_engine(url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.settings = Settings(_env_file=None, database_url=url, environment='production',
                                 write_token='owner', public_access_enabled=True,
                                 public_client_daily_investigations=10,
                                 google_oauth_client_id='test', google_oauth_client_secret='secret',
                                 auth_origin=ORIGIN, auth_flow_secret='x' * 48)
        with Session(self.engine, expire_on_commit=False) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            snapshots = [Snapshot(repository_id=repo.id, commit_sha=c * 40, status='ready') for c in 'ab']
            db.add_all(snapshots)
            db.commit()
            self.first, self.second = [s.id for s in snapshots]
        self.url = f'/api/snapshots/{self.first}/investigations'
        self.agent = self.enterContext(patch('app.routes.investigations.investigate', side_effect=self.result))

    def result(self, engine, snapshot_id, payload, settings, **kwargs):
        return InvestigationResult(snapshot_id=snapshot_id, commit_sha='a' * 40, question=payload.question,
            model='test', status='insufficient_evidence', findings=[], proposed_changes=[], uncertainties=[],
            evidence=[], tool_events=[], total_chunks=0, embedded_chunks=0, model_requests=1,
            input_tokens=10, output_tokens=5)

    def client(self, sub=None, enabled=True):
        settings = self.settings if enabled else Settings(_env_file=None, database_url=self.settings.database_url)
        client = self.enterContext(TestClient(create_app(settings), base_url=ORIGIN))
        if sub:
            token = create_login(self.engine, {'sub': sub, 'email': sub + '@example.com',
                                               'email_verified': True}, None)
            client.cookies.set(session_cookie(settings), token, domain='codetrail.example', path='/')
        return client

    def test_private_history_and_cross_device_access(self):
        a, b, guest = self.client('alice'), self.client('bob'), self.client()
        headers = {'Origin': ORIGIN, **KEY}
        # Omitting new_chat cannot accidentally create a public report.
        response = a.post(self.url, json={'question': 'Private question'}, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        chat = report['chat_session_id']
        self.assertTrue(chat)
        report_url = '/api/investigations/' + report['id']
        chat_url = '/api/chat-sessions/' + chat
        self.assertEqual(a.get('/api/chat-sessions').json()['items'][0]['id'], chat)
        self.assertEqual(b.get('/api/chat-sessions', headers=KEY).json()['items'], [])
        self.assertEqual(guest.get('/api/chat-sessions', headers=KEY).json()['items'], [])
        self.assertEqual(a.get(self.url).json()['items'], [])
        for client in (b, guest):
            self.assertEqual(client.get(report_url, headers=KEY).status_code, 404)
            self.assertEqual(client.get(self.url, params={'chat_session_id': chat}, headers=KEY).status_code, 404)
        self.assertEqual(b.patch(chat_url, json={'title': 'Stolen'}, headers=headers).status_code, 404)
        self.assertEqual(b.post(self.url, json={'question': 'Stolen', 'chat_session_id': chat},
                                headers=headers).status_code, 404)
        self.assertEqual(a.post(f'/api/snapshots/{self.second}/investigations',
                                json={'question': 'Wrong version', 'chat_session_id': chat},
                                headers=headers).status_code, 404)
        self.agent.assert_called_once()
        second_device = self.client('alice')
        self.assertEqual(second_device.get(report_url).json(), report)
        self.assertEqual(second_device.patch(chat_url, json={'title': 'Renamed'}, headers=headers).status_code, 200)
        stream = second_device.post(self.url, json={'question': 'Next question', 'chat_session_id': chat},
                                    headers={**headers, 'Accept': 'text/event-stream'})
        self.assertEqual(stream.status_code, 200)
        final = stream.text.strip().split('\n\n')[-1].splitlines()
        self.assertEqual(final[0], 'event: result')
        self.assertEqual(json.loads(final[1].removeprefix('data: '))['chat_session_id'], chat)
        self.assertEqual(len(a.get(self.url, params={'chat_session_id': chat}).json()['items']), 2)
        with Session(self.engine) as db:
            row = db.scalar(select(ChatSession))
            self.assertIsNotNone(row.user_id)
            self.assertIsNone(row.owner_key_hash)

    def test_login_origin_and_legacy_compatibility(self):
        old = self.client(enabled=False)
        legacy = old.post(self.url, json={'question': 'Old browser chat', 'new_chat': True}, headers=KEY).json()
        shared = old.post(self.url, json={'question': 'Public demo report'}).json()
        signed, guest = self.client('alice'), self.client()
        headers = {'Origin': ORIGIN, **KEY}
        self.assertEqual(signed.get('/api/chat-sessions', headers=KEY).json()['items'], [])
        self.assertEqual(guest.get('/api/chat-sessions', headers=KEY).json()['items'][0]['id'],
                         legacy['chat_session_id'])
        self.assertEqual(guest.get('/api/investigations/' + shared['id']).status_code, 200)
        self.assertEqual(signed.get('/api/investigations/' + legacy['id'], headers=KEY).status_code, 404)
        self.assertEqual(guest.post(self.url, json={'question': 'No session'}, headers=headers).status_code, 401)
        self.assertEqual(guest.post(self.url, json={'question': 'Owner bypass'},
                                   headers={**headers, 'Authorization': 'Bearer owner'}).status_code, 401)
        self.assertEqual(guest.post('/api/repositories', json={}, headers=headers).status_code, 401)
        self.assertEqual(signed.post(self.url, json={'question': 'No origin'}).status_code, 403)
        self.assertEqual(signed.post(self.url, json={'question': 'Bad origin'},
                                    headers={'Origin': 'https://evil.example'}).status_code, 403)
        self.assertEqual(signed.post(self.url, json={'question': 'Old chat', 'chat_session_id': legacy['chat_session_id']},
                                    headers=headers).status_code, 404)
        self.assertEqual(self.agent.call_count, 2)
        response = signed.post(self.url, json={'question': 'My private chat'}, headers=headers).json()
        self.assertEqual(signed.post('/api/auth/logout', headers=headers).status_code, 200)
        self.assertEqual(signed.get('/api/investigations/' + response['id'], headers=KEY).status_code, 404)
        self.assertEqual(signed.get('/api/investigations/' + legacy['id'], headers=KEY).status_code, 200)
        self.assertEqual(old.get('/api/investigations/' + response['id'], headers=KEY).status_code, 404)

    def test_stale_tab_scope_cannot_read_or_write_as_new_account(self):
        alice, bob, guest = self.client('alice'), self.client('bob'), self.client()
        alice_id = alice.get('/api/auth/me').json()['user']['id']
        bob_id = bob.get('/api/auth/me').json()['user']['id']
        correct = {'Origin': ORIGIN, 'X-CodeTrail-Account': bob_id}
        stale = {'Origin': ORIGIN, 'X-CodeTrail-Account': alice_id}
        response = bob.post(self.url, json={'question': 'Bob private question'}, headers=correct)
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        for client in (bob, guest):
            for url in ('/api/chat-sessions', '/api/investigations/' + report['id'],
                        self.url + '?chat_session_id=' + report['chat_session_id']):
                self.assertEqual(client.get(url, headers=stale).status_code, 409)
            self.assertEqual(client.post(self.url, json={'question': 'Stale question'}, headers=stale).status_code, 409)
        self.assertEqual(bob.post('/api/auth/logout', headers=stale).status_code, 409)
        self.assertEqual(bob.get('/api/auth/me').json()['user']['id'], bob_id)
        self.assertEqual(bob.get('/api/chat-sessions', headers={'X-CodeTrail-Account': 'guest'}).status_code, 409)
        self.assertEqual(bob.get('/api/chat-sessions', headers=correct).status_code, 200)
        self.agent.assert_called_once()
        disabled = self.client(enabled=False)
        self.assertEqual(disabled.get('/api/chat-sessions', headers=stale).status_code, 409)

    def test_account_quota_is_shared_across_sessions_not_between_users(self):
        self.settings = self.settings.model_copy(update={
            'public_account_daily_investigations': 1, 'public_daily_investigations': 2,
        })
        alice, another_device, bob, carol, guest = (self.client(sub) for sub in ('alice', 'alice', 'bob', 'carol', None))
        headers = {'Origin': ORIGIN}
        body = {'question': 'Private question'}
        self.assertEqual(guest.get('/api/auth/usage').status_code, 401)
        self.assertEqual(alice.get('/api/auth/usage').json()['investigations']['used'], 0)
        self.assertEqual(alice.post(self.url, json=body, headers=headers).status_code, 200)
        denied = another_device.post(self.url, json=body, headers=headers)
        self.assertEqual(denied.status_code, 429)
        self.assertIn('Account daily limit', denied.json()['detail'])
        self.assertIn('retry-after', denied.headers)
        # A different account can still use the same IP and shared capacity.
        self.assertEqual(bob.get('/api/auth/usage').json()['investigations'],
                         {'used': 0, 'limit': 1, 'remaining': 1, 'global_remaining': 1})
        self.assertEqual(bob.post(self.url, json=body, headers=headers).status_code, 200)
        denied = carol.post(self.url, json=body, headers=headers)
        self.assertEqual(denied.status_code, 429)
        self.assertIn('Application-wide', denied.json()['detail'])
        self.assertEqual(carol.get('/api/auth/usage').json()['investigations']['used'], 0)
        self.assertEqual(alice.get('/api/auth/usage').headers['cache-control'], 'no-store')
        self.assertEqual(self.agent.call_count, 2)
        # Reading history and source does not change quota. Owner bypass remains
        # authenticated and private even after both ordinary caps are exhausted.
        self.assertEqual(alice.get('/api/chat-sessions').status_code, 200)
        response = alice.post(self.url, json=body, headers={**headers, 'Authorization': 'Bearer owner'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(alice.get('/api/auth/usage').json()['investigations']['used'], 1)
        self.assertEqual(self.agent.call_count, 3)

    def test_analysis_counts_queue_attempts_but_not_ready_snapshots_or_registration(self):
        from unittest.mock import Mock
        from kombu.exceptions import OperationalError
        self.settings = self.settings.model_copy(update={'public_account_daily_analyses': 1})
        alice = self.client('alice')
        headers = {'Origin': ORIGIN}
        registered = alice.post('/api/repositories', json={'url': 'https://github.com/example/demo'}, headers=headers)
        self.assertEqual(registered.status_code, 200)
        repo_id = registered.json()['id']
        ready = str(self.first)
        from app.services.github import get_github
        github = Mock()
        github.latest_commit.return_value = 'a' * 40
        alice.app.dependency_overrides[get_github] = lambda: github
        self.assertEqual(alice.post(f'/api/repositories/{repo_id}/snapshots', headers=headers).json()['id'], ready)
        def meter():
            return alice.get('/api/auth/usage').json()['analyses']
        self.assertEqual(meter()['used'], 0)
        with Session(self.engine, expire_on_commit=False) as db:
            from uuid import UUID
            pending = Snapshot(repository_id=UUID(repo_id), commit_sha='c' * 40)
            db.add(pending); db.commit()
            pending_id = pending.id
        with patch('app.routes.jobs.run_snapshot.apply_async', return_value=Mock(id='task')) as publish:
            self.assertEqual(alice.post(f'/api/snapshots/{ready}/index', headers=headers).status_code, 200)
            self.assertEqual(meter()['used'], 0)
            # A queue failure still consumes an admitted attempt.
            publish.side_effect = OperationalError('unavailable')
            self.assertEqual(alice.post(f'/api/snapshots/{pending_id}/index', headers=headers).status_code, 503)
            self.assertEqual(meter()['used'], 1)
            self.assertEqual(alice.post(f'/api/snapshots/{pending_id}/index', headers=headers).status_code, 429)
            self.assertEqual(alice.post(f'/api/snapshots/{ready}/index', headers=headers).status_code, 200)
            publish.assert_called_once()

    def test_invalid_investigation_does_not_spend_account_allowance(self):
        alice = self.client('alice')
        headers = {'Origin': ORIGIN}
        from uuid import uuid4
        self.assertEqual(alice.post(self.url, json={'question': 'Private question',
            'chat_session_id': str(uuid4())}, headers=headers).status_code, 404)
        self.assertEqual(alice.post(self.url, json={'question': 'x'}, headers=headers).status_code, 422)
        self.assertEqual(alice.get('/api/auth/usage').json()['investigations']['used'], 0)
        self.agent.assert_not_called()

    def test_authenticated_local_open_mode_still_enforces_quota(self):
        self.settings = self.settings.model_copy(update={'environment': 'test', 'write_token': SecretStr(''),
                                                          'public_account_daily_investigations': 1})
        alice = self.client('alice')
        headers = {'Origin': ORIGIN}
        body = {'question': 'Private question'}
        self.assertEqual(alice.post(self.url, headers=headers, json=body).status_code, 200)
        self.assertEqual(alice.post(self.url, headers=headers, json=body).status_code, 429)
        self.assertEqual(alice.get('/api/auth/usage').json()['investigations']['used'], 1)

    def test_failed_provider_attempt_counts_and_quota_storage_fails_closed(self):
        from app.agent.runner import InvestigationFailure
        from sqlalchemy.exc import SQLAlchemyError
        alice = self.client('alice')
        headers = {'Origin': ORIGIN}
        body = {'question': 'Private question'}
        with patch('app.access.reserve_public_quota', side_effect=SQLAlchemyError()):
            self.assertEqual(alice.post(self.url, json=body, headers=headers).status_code, 503)
            self.agent.assert_not_called()
        self.agent.side_effect = InvestigationFailure('Provider unavailable')
        self.assertEqual(alice.post(self.url, json=body, headers=headers).status_code, 503)
        self.assertEqual(alice.get('/api/auth/usage').json()['investigations']['used'], 1)
        self.assertEqual(alice.get('/api/chat-sessions').json()['items'], [])

    def test_setup_has_separate_bounded_budget(self):
        self.settings = self.settings.model_copy(update={'public_account_daily_setup': 1})
        alice = self.client('alice')
        headers = {'Origin': ORIGIN}
        payload = {'url': 'https://github.com/example/demo'}
        response = alice.post('/api/repositories', json=payload, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(alice.post('/api/repositories', json=payload, headers=headers).status_code, 429)
        self.assertEqual(alice.get('/api/auth/usage').json()['analyses']['used'], 0)
        self.assertEqual(alice.get('/api/auth/usage').json()['investigations']['used'], 0)
