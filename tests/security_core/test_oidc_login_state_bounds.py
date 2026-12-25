"""`/auth/oidc/start` keeps its table bounded (OWASP review F-04, 2026-12-10).

The endpoint is public by necessity and stores one `oidc_login_states` row per
call. Before this, nothing ever deleted a row and nothing in the app capped how
many could be in flight; only the edge throttle (deploy/Caddyfile, per address)
stood in the way. These pin the two in-app halves:

* states more than `LOGIN_STATE_RETENTION` past expiry are pruned when a login
  starts — while a recently expired one is kept, so its late callback is still
  audited as "expired", not "unknown";
* once `security.rate_limits.oidc_pending_login_states` unexpired, unused
  states exist, a new start replaces the oldest, so filling the table never
  keeps anyone from signing in;
* one address may start only so many logins in a period (`429` above that).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy import func, select, update

from server.auth.login import LOGIN_STATE_RETENTION, MAX_PENDING_LOGIN_STATES
from server.config.schema import RateLimitsConfig
from server.gateway.app import API_V1_PREFIX, create_app
from server.gateway.routers.auth import LOGIN_STARTS_PER_ADDRESS
from server.gateway.security import build_security_core
from server.secrets.kek import resolve_kek
from server.security.events import AuditAction
from server.storage import SQLAlchemyStorageBackend
from server.storage.models import AuditEvent, OIDCLoginState
from tests.support import (
    TEST_CLIENT_ID,
    TEST_ISSUER,
    TEST_KEK_ENV_VAR,
    LocalOIDCProvider,
    make_test_config,
)

START = f"{API_V1_PREFIX}/auth/oidc/start"
CALLBACK = f"{API_V1_PREFIX}/auth/oidc/callback"
CEILING = 3


@pytest_asyncio.fixture
async def capped(storage: SQLAlchemyStorageBackend, kek_value: str) -> AsyncIterator[httpx.AsyncClient]:
    """The real app, with a ceiling small enough to reach in a test."""

    config = make_test_config(
        security={
            "oidc": {"client_id": TEST_CLIENT_ID, "issuer": TEST_ISSUER},
            "rate_limits": {"oidc_pending_login_states": CEILING},
        }
    )
    core = build_security_core(config, oidc_provider=LocalOIDCProvider())
    async with storage.session() as session:
        await core.secret_store.bootstrap(session, resolve_kek(f"env:{TEST_KEK_ENV_VAR}"))
        await session.commit()
    app = create_app(storage=storage, security=core)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client


def _state(resp: httpx.Response) -> str:
    assert resp.status_code == 200, resp.text
    return parse_qs(urlparse(resp.json()["redirect_url"]).query)["state"][0]


async def _expire(storage: SQLAlchemyStorageBackend, state: str, *, ago: timedelta) -> None:
    async with storage.session() as session:
        await session.execute(
            update(OIDCLoginState)
            .where(OIDCLoginState.state == state)
            .values(expires_at=datetime.now(timezone.utc) - ago)
        )
        await session.commit()


async def _row_count(storage: SQLAlchemyStorageBackend) -> int:
    async with storage.session() as session:
        return (await session.execute(select(func.count()).select_from(OIDCLoginState))).scalar_one()


async def _start_audits(storage: SQLAlchemyStorageBackend) -> int:
    async with storage.session() as session:
        return (
            await session.execute(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == AuditAction.OIDC_LOGIN_STARTED.value)
            )
        ).scalar_one()


# ── pruning ──────────────────────────────────────────────────────────────────


async def test_a_state_long_past_expiry_is_pruned_when_a_login_starts(api):
    stale = _state(await api.client.get(START))
    await _expire(api.storage, stale, ago=LOGIN_STATE_RETENTION + timedelta(minutes=1))

    fresh = _state(await api.client.get(START))

    async with api.storage.session() as session:
        assert await session.get(OIDCLoginState, stale) is None
        assert await session.get(OIDCLoginState, fresh) is not None


async def test_a_used_state_long_past_expiry_is_pruned_too(api):
    used = _state(await api.client.get(START))
    assert (await api.client.get(CALLBACK, params={"code": "c", "state": used})).status_code == 200
    await _expire(api.storage, used, ago=LOGIN_STATE_RETENTION + timedelta(minutes=1))

    await api.client.get(START)

    async with api.storage.session() as session:
        assert await session.get(OIDCLoginState, used) is None


async def test_a_recently_expired_state_is_kept_and_still_fails_as_expired(api):
    """Inside the retention window the row stays, so its callback is refused as
    `expired` (audited as such), not as an `unknown` state."""

    recent = _state(await api.client.get(START))
    await _expire(api.storage, recent, ago=timedelta(minutes=1))

    await api.client.get(START)

    async with api.storage.session() as session:
        assert await session.get(OIDCLoginState, recent) is not None
    late = await api.client.get(CALLBACK, params={"code": "c", "state": recent})
    assert late.status_code == 401


# ── the pending ceiling ──────────────────────────────────────────────────────


async def test_at_the_ceiling_the_oldest_pending_login_makes_room(capped, storage):
    states = [_state(await capped.get(START)) for _ in range(CEILING)]
    newest = _state(await capped.get(START))
    assert await _row_count(storage) == CEILING

    # The newest login completes; the one it replaced is refused like any unknown state.
    assert (await capped.get(CALLBACK, params={"code": "c", "state": newest})).status_code == 200
    assert (await capped.get(CALLBACK, params={"code": "c", "state": states[0]})).status_code == 401


async def test_used_and_expired_states_do_not_count_toward_the_ceiling(capped, storage):
    # One completed login (the test provider answers only the latest start, so
    # it is completed before the next begins) and one abandoned past its TTL.
    used = _state(await capped.get(START))
    assert (await capped.get(CALLBACK, params={"code": "c", "state": used})).status_code == 200
    abandoned = _state(await capped.get(START))
    await _expire(storage, abandoned, ago=timedelta(minutes=1))
    assert await _row_count(storage) == 2  # both rows still exist; neither is pending

    for _ in range(CEILING + 1):
        _state(await capped.get(START))
    assert await _row_count(storage) == 2 + CEILING


async def test_one_address_may_start_only_so_many_logins(capped, storage):
    app = capped._transport.app
    transport = httpx.ASGITransport(app=app, client=("203.0.113.9", 5000))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as remote:
        codes = [(await remote.get(START)).status_code for _ in range(LOGIN_STARTS_PER_ADDRESS)]
        assert set(codes) == {200}
        rows, audits = await _row_count(storage), await _start_audits(storage)
        over = await remote.get(START)
    assert over.status_code == 429
    body = over.json()["error"]
    assert body["code"] == "rate_limited" and body["retryable"] is True and body["details"]["retry_after"] > 0
    assert await _row_count(storage) == rows and await _start_audits(storage) == audits
    # Everyone else still signs in.
    assert (await capped.get(START)).status_code == 200


def test_the_ceiling_is_configurable_positive_and_defaults_to_the_flow_constant():
    assert RateLimitsConfig().oidc_pending_login_states == MAX_PENDING_LOGIN_STATES
    with pytest.raises(ValidationError):
        RateLimitsConfig(oidc_pending_login_states=0)
