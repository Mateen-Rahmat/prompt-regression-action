"""Minimal GitHub REST client for creating or updating one sticky PR comment."""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from pra.summary import MARKER


class GitHubClient:
    def __init__(self, token: str, repo: str, api_url: str = "https://api.github.com") -> None:
        self.token = token
        self.repo = repo
        self.api_url = api_url.rstrip("/")

    def _request(self, method: str, path: str, body: dict | None = None) -> Any:
        req = urllib.request.Request(
            f"{self.api_url}{path}",
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read() or b"null")

    def upsert_comment(self, pr_number: int, body: str) -> str:
        """Update our previous comment on the PR (found by marker) or create one.

        Returns "updated" or "created". Updating keeps one comment per PR instead
        of a new one on every push.
        """
        page = 1
        while True:
            comments = self._request(
                "GET", f"/repos/{self.repo}/issues/{pr_number}/comments?per_page=100&page={page}"
            )
            for c in comments:
                if MARKER in (c.get("body") or ""):
                    self._request(
                        "PATCH", f"/repos/{self.repo}/issues/comments/{c['id']}", {"body": body}
                    )
                    return "updated"
            if len(comments) < 100:
                break
            page += 1
        self._request("POST", f"/repos/{self.repo}/issues/{pr_number}/comments", {"body": body})
        return "created"
