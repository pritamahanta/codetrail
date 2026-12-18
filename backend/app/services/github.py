"""Read public repository metadata through the fixed GitHub API endpoint."""
import re
from collections.abc import Iterator
from urllib.parse import quote

import httpx

from app.config import Settings


class GitHubError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(message)


class GitHubClient:
    def __init__(self, client: httpx.Client):
        self.client = client

    def _get(self, path: str, **kwargs):
        try:
            response = self.client.get(path, **kwargs)
        except httpx.TimeoutException as exc:
            raise GitHubError(504, "GitHub request timed out") from exc
        except httpx.RequestError as exc:
            raise GitHubError(502, "Could not reach GitHub") from exc
        if response.status_code == 404:
            raise GitHubError(422, "Public repository or default branch is unavailable")
        if response.status_code == 401:
            raise GitHubError(503, "GitHub authentication failed; check the configured GitHub token")
        if response.status_code in {403, 429}:
            if response.status_code == 429 or response.headers.get("x-ratelimit-remaining") == "0":
                raise GitHubError(503, "GitHub API rate limit reached; retry after the limit resets")
            raise GitHubError(503, "GitHub denied the request; check access or retry later")
        if response.status_code == 409:
            raise GitHubError(422, "Repository has no available commits")
        if response.status_code != 200:
            raise GitHubError(502, "Unexpected GitHub response")
        try:
            return response.json()
        except ValueError as exc:
            raise GitHubError(502, "Invalid GitHub response") from exc

    def latest_commit(self, owner: str, name: str) -> str:
        path = f"/repos/{quote(owner, safe='')}/{quote(name, safe='')}"
        metadata = self._get(path)
        if not isinstance(metadata, dict):
            raise GitHubError(502, "Invalid GitHub repository metadata")
        if metadata.get("private") is not False:
            raise GitHubError(422, "Only public repositories are supported")
        branch = metadata.get("default_branch")
        if not isinstance(branch, str) or not branch:
            raise GitHubError(422, "Repository has no default branch")
        commits = self._get(f"{path}/commits", params={"sha": branch, "per_page": 1})
        if commits == []:
            raise GitHubError(422, "Repository has no available commits")
        if not isinstance(commits, list) or not isinstance(commits[0], dict):
            raise GitHubError(502, "Invalid GitHub commit response")
        sha = commits[0].get("sha")
        if not isinstance(sha, str) or re.fullmatch(r"[0-9a-fA-F]{40}", sha) is None:
            raise GitHubError(502, "Invalid GitHub commit SHA")
        return sha.lower()


def get_github() -> Iterator[GitHubClient]:
    token = Settings().github_token.get_secret_value().strip()
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "CodeTrail",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with httpx.Client(
        base_url="https://api.github.com", timeout=10, follow_redirects=False,
        headers=headers,
    ) as client:
        yield GitHubClient(client)
