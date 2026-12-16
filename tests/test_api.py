import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app


class ApiTests(unittest.TestCase):
    def test_health_and_openapi_contract(self):
        settings = Settings(_env_file=None, environment="test")
        with TestClient(create_app(settings)) as client:
            response = client.get("/health")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"status": "ok"})
            schema = client.get("/openapi.json").json()
            self.assertIn("/health", schema["paths"])
            self.assertIn("HealthResponse", schema["components"]["schemas"])
            self.assertEqual(client.get("/missing").status_code, 404)

    def test_environment_overrides_dotenv(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("CODETRAIL_APP_NAME=From file\n", encoding="utf-8")
            with patch.dict(os.environ, {"CODETRAIL_APP_NAME": "From environment"}):
                settings = Settings(_env_file=env_file)
                self.assertEqual(settings.app_name, "From environment")
                self.assertEqual(create_app(settings).title, "From environment")

    def test_invalid_environment_fails_validation(self):
        with self.assertRaises(ValidationError):
            Settings(_env_file=None, environment="typo")
