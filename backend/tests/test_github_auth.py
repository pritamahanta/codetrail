import os
import unittest
from unittest.mock import patch

import httpx

from app.services.github import GitHubClient, GitHubError, get_github


class GitHubAuthTests(unittest.TestCase):
    def test_optional_token_is_sent_only_to_github_client(self):
        for token in ("", "example-secret"):
            with self.subTest(configured=bool(token)), patch.dict(
                os.environ, {"CODETRAIL_GITHUB_TOKEN": token}
            ):
                generator = get_github()
                client = next(generator)
                try:
                    self.assertEqual(client.client.headers.get("Authorization"),
                                     f"Bearer {token}" if token else None)
                finally:
                    generator.close()

    def test_error_categories_do_not_expose_response_body(self):
        cases = [
            (401, {}, "authentication failed"),
            (403, {"x-ratelimit-remaining": "0"}, "rate limit reached"),
            (403, {}, "denied"),
            (429, {}, "rate limit reached"),
        ]
        for status, headers, expected in cases:
            with self.subTest(status=status, headers=headers):
                transport = httpx.MockTransport(
                    lambda request: httpx.Response(status, headers=headers, text="secret-body"))
                with httpx.Client(base_url="https://api.github.com", transport=transport) as client:
                    with self.assertRaises(GitHubError) as caught:
                        GitHubClient(client).latest_commit("example", "demo")
                self.assertEqual(caught.exception.status, 503)
                self.assertIn(expected, caught.exception.message)
                self.assertNotIn("secret-body", caught.exception.message)


if __name__ == "__main__":
    unittest.main()
