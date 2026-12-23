import asyncio
import json
import math
from datetime import timedelta
from pathlib import Path
from typing import TypeGuard

import httpx

from orbit.agent.domain.usage import (
    MAX_RETRY_WAIT,
    UsageFetch,
    UsageRateLimited,
    UsageReport,
    UsageUnavailable,
    parse_usage,
)

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
BETA_HEADER = "oauth-2025-04-20"
FETCH_TIMEOUT = timedelta(seconds=10)

_CREDENTIALS = Path("~/.claude/.credentials.json")


class UsageApi:
    def __init__(
        self,
        credentials: Path = _CREDENTIALS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.credentials = credentials.expanduser()
        self._transport = transport

    async def __call__(self) -> UsageFetch:
        """One fetch's outcome; it never raises for a failed fetch."""
        token = await asyncio.to_thread(_read_token, self.credentials)
        if token is None:
            return UsageUnavailable("no Claude login")
        try:
            response = await self._get(token)
        except httpx.HTTPError:
            return UsageUnavailable("couldn't reach api.anthropic.com")
        return _outcome(response)

    async def _get(self, token: str) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {token}",
            "anthropic-beta": BETA_HEADER,
            "Accept": "application/json",
        }
        async with httpx.AsyncClient(
            transport=self._transport, timeout=FETCH_TIMEOUT.total_seconds()
        ) as client:
            return await client.get(USAGE_URL, headers=headers)


def _read_token(path: Path) -> str | None:
    try:
        content = json.loads(path.read_text())
    except OSError, ValueError:
        return None
    oauth = content.get("claudeAiOauth") if isinstance(content, dict) else None
    token = oauth.get("accessToken") if isinstance(oauth, dict) else None
    return token if _usable(token) else None


def _usable(token: object) -> TypeGuard[str]:
    return isinstance(token, str) and bool(token) and token.isascii()


def _outcome(response: httpx.Response) -> UsageFetch:
    status = response.status_code
    if status == 200:
        return _report(response)
    if status in (401, 403):
        return UsageUnavailable("login expired, run claude to refresh")
    if status == 429:
        return UsageRateLimited(_retry_after(response.headers.get("Retry-After")))
    return UsageUnavailable(f"HTTP {status}")


def _report(response: httpx.Response) -> UsageFetch:
    try:
        return UsageReport(parse_usage(response.json()))
    except ValueError:
        return UsageUnavailable("unexpected response")


def _retry_after(value: str | None) -> timedelta | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    if not math.isfinite(seconds) or seconds <= 0:
        return None
    return timedelta(seconds=min(seconds, MAX_RETRY_WAIT.total_seconds()))
