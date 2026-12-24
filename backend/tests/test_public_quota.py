from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import select
from app.db.models import PublicQuota
from app.db.session import build_engine
from app.services.public_quota import PublicQuotaExceeded, reserve_public_quota


class PublicQuotaTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.engine = build_engine(f"sqlite:///{Path(temporary.name) / 'quota.db'}")
        self.addCleanup(self.engine.dispose)
        PublicQuota.__table__.create(self.engine)
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def reserve(self, client, global_limit=2, client_limit=1, now=None, action='investigate'):
        reserve_public_quota(self.engine, action, client, global_limit, client_limit, now or self.now)

    def test_per_client_denial_does_not_consume_global_capacity_and_reset_is_daily(self):
        self.reserve('visitor-one')
        with self.assertRaises(PublicQuotaExceeded):
            self.reserve('visitor-one')
        self.reserve('visitor-two')
        with self.assertRaises(PublicQuotaExceeded):
            self.reserve('visitor-three')
        self.reserve('visitor-one', action='index')
        self.reserve('visitor-one', now=self.now + timedelta(days=1))

    def test_global_cap_is_atomic_for_concurrent_visitors(self):
        def attempt(client):
            try:
                self.reserve(client, global_limit=3)
            except PublicQuotaExceeded:
                return False
            return True
        with ThreadPoolExecutor(max_workers=8) as executor:
            admitted = list(executor.map(attempt, (f'client-{i}' for i in range(8))))
        self.assertEqual(sum(admitted), 3)
        with self.engine.connect() as connection:
            count = connection.scalar(select(PublicQuota.count).where(PublicQuota.scope == 'global'))
            self.assertEqual(count, 3)
            scopes = connection.scalars(select(PublicQuota.scope)).all()
            self.assertTrue(all(scope == 'global' or len(scope) == 64 for scope in scopes))

    def test_account_scope_ignores_ip_and_resets_at_utc_midnight(self):
        from uuid import uuid4
        from app.config import Settings
        from app.services.public_quota import account_usage
        alice, bob = uuid4(), uuid4()
        settings = Settings(_env_file=None, public_daily_investigations=2,
                            public_account_daily_investigations=1)
        reserve_public_quota(self.engine, 'investigate', 'first-ip', 2, 1, self.now, account_id=alice)
        with self.assertRaises(PublicQuotaExceeded):
            reserve_public_quota(self.engine, 'investigate', 'different-ip', 2, 1, self.now, account_id=alice)
        reserve_public_quota(self.engine, 'investigate', 'first-ip', 2, 1, self.now, account_id=bob)
        used = account_usage(self.engine, settings, alice, self.now)
        self.assertEqual(used['investigations'], {'used': 1, 'limit': 1, 'remaining': 0, 'global_remaining': 0})
        self.assertEqual(used['reset_at'], '2026-01-02T00:00:00+00:00')
        tomorrow = account_usage(self.engine, settings, alice, self.now + timedelta(days=1))
        self.assertEqual(tomorrow['investigations']['used'], 0)
        self.assertEqual(tomorrow['investigations']['global_remaining'], 2)

    def test_concurrent_requests_from_one_account_are_atomic(self):
        from uuid import uuid4
        account = uuid4()
        def attempt(n):
            try:
                reserve_public_quota(self.engine, 'investigate', str(n), 10, 2, self.now, account_id=account)
                return True
            except PublicQuotaExceeded:
                return False
        with ThreadPoolExecutor(max_workers=8) as executor:
            self.assertEqual(sum(executor.map(attempt, range(8))), 2)
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(select(PublicQuota.count).where(PublicQuota.scope == 'global')), 2)
