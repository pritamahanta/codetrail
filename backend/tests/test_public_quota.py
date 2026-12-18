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
