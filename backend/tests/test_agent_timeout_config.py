import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.config import Settings


class AgentTimeoutConfigTests(unittest.TestCase):
    def test_default_and_cloud_override(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(Settings(_env_file=None).agent_request_timeout, 25)
            os.environ['CODETRAIL_AGENT_REQUEST_TIMEOUT'] = '45'
            self.assertEqual(Settings(_env_file=None).agent_request_timeout, 45)

    def test_rejects_out_of_range_timeouts(self):
        for value in ('4', '61', 'not-a-number'):
            with self.subTest(value=value), patch.dict(
                os.environ, {'CODETRAIL_AGENT_REQUEST_TIMEOUT': value}
            ):
                with self.assertRaises(ValidationError):
                    Settings(_env_file=None)
