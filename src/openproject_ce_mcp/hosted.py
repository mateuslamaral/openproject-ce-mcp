"""Hosted Streamable-HTTP mode: per-request, per-user OpenProject token shim.

In **stdio** mode the server runs as ONE user with a baked ``OPENPROJECT_API_TOKEN``
(unchanged upstream behaviour). In **hosted HTTP** mode there is **no baked token**:
each tool call carries the caller's *own* OpenProject API token in the
``Authorization`` header, and the server builds a **per-request** client that acts as
that user — identity + permissions come from OpenProject.

Security invariants (see ``docs/plan-hosted-mcp.md`` gates):
- **Fail closed.** No/invalid ``Authorization`` header → ``AuthenticationError`` (401);
  never fall back to a shared identity. In HTTP mode there is no lifespan client to
  fall back to.
- **No cross-user leak.** The per-request client lives in a :class:`ContextVar`, which
  asyncio copies per task, so two concurrent tool calls never see each other's client.
  The client is built fresh from *this* request's header and closed when the request
  ends — no module-level authed singleton.
- The downstream OpenProject call uses HTTP Basic ``apikey:<token>`` (built inside
  :class:`OpenProjectClient` from ``settings.api_token``); we only swap the token.
"""

from __future__ import annotations

import contextlib
import dataclasses
from contextvars import ContextVar
from typing import Any, AsyncIterator, Optional

from .client import AuthenticationError, OpenProjectClient
from .config import Settings

# Set True by the HTTP entry point (server._run_http_server). A module global is
# safe: one server process serves exactly one transport mode.
HOSTED_HTTP: bool = False

# The per-request client. ContextVar → isolated per asyncio task/context, so a
# concurrent request for user B never observes user A's client. Default None =
# "no per-request scope active" (fail closed).
_request_client: ContextVar[Optional[OpenProjectClient]] = ContextVar(
    "openproject_request_client", default=None
)


def _extract_bearer(headers: Any) -> str:
    """Pull the OpenProject token out of ``Authorization: Bearer <token>``.

    Fail closed on anything missing or malformed.
    """
    raw: Optional[str] = None
    if headers is not None:
        # Starlette Headers is a case-insensitive mapping; .get is safe either way.
        try:
            raw = headers.get("authorization")
        except Exception:  # pragma: no cover - defensive
            raw = None
    if not raw:
        raise AuthenticationError(
            "missing Authorization header — the hosted OpenProject MCP requires a "
            "per-user 'Authorization: Bearer <OpenProject API token>' header."
        )
    scheme, _, value = raw.partition(" ")
    token = value.strip()
    if scheme.lower() != "bearer" or not token:
        raise AuthenticationError(
            "malformed Authorization header — expected 'Bearer <OpenProject API token>'."
        )
    return token


def current_client() -> OpenProjectClient:
    """Return the current request's client, or fail closed if there is none."""
    client = _request_client.get()
    if client is None:
        raise AuthenticationError(
            "no per-request OpenProject client in hosted mode — the request carried "
            "no usable token (fail-closed; there is no shared fallback identity)."
        )
    return client


def _headers_from_ctx(ctx: Any) -> Any:
    request_context = getattr(ctx, "request_context", None)
    request = getattr(request_context, "request", None) if request_context is not None else None
    return getattr(request, "headers", None) if request is not None else None


@contextlib.asynccontextmanager
async def request_client(ctx: Any, settings: Settings) -> AsyncIterator[OpenProjectClient]:
    """Build, install, and tear down a per-request client for the caller's token.

    Reads the raw ``Authorization`` header off *this* request, builds a fresh
    :class:`OpenProjectClient` bound to that token, installs it in the ContextVar for
    the duration of the tool call, and closes it afterwards. Any failure to read a
    valid token raises before a client is created (fail closed).
    """
    token = _extract_bearer(_headers_from_ctx(ctx))
    per_request_settings = dataclasses.replace(settings, api_token=token)
    client = OpenProjectClient(per_request_settings)
    reset_token = _request_client.set(client)
    try:
        # No-op unless read scope is restricted (hosted runs read=all, OP enforces),
        # so this adds no round-trip in the hosted config.
        await client.initialize()
        yield client
    finally:
        _request_client.reset(reset_token)
        with contextlib.suppress(Exception):
            await client.aclose()
