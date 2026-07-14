"""Cross-user isolation gate for hosted HTTP mode (plan-hosted-mcp.md gate 1).

The load-bearing security property of the per-request token shim: two concurrent
tool calls carrying different OpenProject tokens must NEVER see each other's client.
These tests force async interleaving and assert every task acts as its own token.
No network: OpenProjectClient builds its httpx client lazily; initialize() is a
no-op when read scope is unrestricted, so nothing is sent.
"""

from __future__ import annotations

import asyncio

import pytest

from openproject_ce_mcp import hosted
from openproject_ce_mcp.client import AuthenticationError
from openproject_ce_mcp.config import Settings

_BASE_ENV = {
    "OPENPROJECT_BASE_URL": "https://pm.example.test",
    "OPENPROJECT_API_TOKEN": "placeholder-never-used",
    # empty read scope => initialize() returns immediately (no network)
}


def _settings() -> Settings:
    return Settings.from_env(_BASE_ENV)


class _Ctx:
    """Minimal stand-in for the FastMCP Context: ctx.request_context.request.headers."""

    def __init__(self, token: str | None) -> None:
        headers = {"authorization": f"Bearer {token}"} if token is not None else {}
        request = type("R", (), {"headers": headers})()
        self.request_context = type("RC", (), {"request": request})()


@pytest.mark.asyncio
async def test_concurrent_requests_never_cross_tokens() -> None:
    settings = _settings()
    results: list[tuple[str, str, str]] = []

    async def worker(token: str) -> None:
        async with hosted.request_client(_Ctx(token), settings) as client:
            await asyncio.sleep(0)  # force interleave with peers
            seen_via_contextvar = hosted.current_client().settings.api_token
            await asyncio.sleep(0)
            seen_on_client = client.settings.api_token
            results.append((token, seen_via_contextvar, seen_on_client))

    tokens = [f"tok-{i}" for i in range(75)]
    await asyncio.gather(*(worker(t) for t in tokens))

    # every task saw ONLY its own token, both via the ContextVar accessor and the
    # bound client, with no duplicates lost to interleaving
    assert len(results) == len(tokens)
    mismatches = [r for r in results if not (r[0] == r[1] == r[2])]
    assert not mismatches, f"cross-user leak: {mismatches[:5]}"
    assert {r[0] for r in results} == set(tokens)


@pytest.mark.asyncio
async def test_missing_header_fails_closed() -> None:
    settings = _settings()
    with pytest.raises(AuthenticationError):
        async with hosted.request_client(_Ctx(None), settings):
            pass


@pytest.mark.asyncio
async def test_malformed_scheme_fails_closed() -> None:
    settings = _settings()
    ctx = _Ctx("x")
    ctx.request_context.request.headers = {"authorization": "Basic abc"}  # wrong scheme
    with pytest.raises(AuthenticationError):
        async with hosted.request_client(ctx, settings):
            pass


@pytest.mark.asyncio
async def test_current_client_fails_closed_outside_request() -> None:
    # No per-request scope active -> accessor must fail closed, never return a shared client.
    with pytest.raises(AuthenticationError):
        hosted.current_client()
