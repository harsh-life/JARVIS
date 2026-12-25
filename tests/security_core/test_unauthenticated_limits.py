"""What a caller with no proven identity can make the server store, read or say."""

from __future__ import annotations

import time
import uuid

import pytest
from sqlalchemy import func, select

from server.auth.device import PROOF_FRESHNESS, PROOF_VERSION, build_device_proof
from server.gateway.body_limit import MAX_BODY_BYTES
from server.gateway.routers.device_channel import MAX_PENDING_CHANNELS_PER_ADDRESS
from server.security.unauthenticated import (
    MAX_ROWS_PER_ADDRESS,
    AddressLimit,
    ConnectionSlots,
    UnauthenticatedAuditBudget,
    address_group,
    is_local,
)
from server.storage.models import AuditEvent, Device, DeviceProofNonce

P = "/api/v1"


async def _count(api, model, *where) -> int:
    async with api.storage.session() as s:
        return (await s.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


# ── audit rows ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("path", "action"), [
    ("/graphs", "session.token.rejected"),
    ("/admin/tasks", "superuser.rejected"),
])
async def test_repeated_refusals_stay_refused_but_stop_adding_rows(api, path, action):
    for _ in range(MAX_ROWS_PER_ADDRESS + 15):
        resp = await api.client.get(f"{P}{path}", headers={"Authorization": "Bearer nope"})
        assert resp.status_code == 401
    assert await _count(api, AuditEvent, AuditEvent.action == action) == MAX_ROWS_PER_ADDRESS


def test_the_budget_reports_what_it_left_out_and_keeps_actions_apart():
    now = [0.0]
    budget = UnauthenticatedAuditBudget(per_address=2, per_action=3, window_seconds=60, clock=lambda: now[0])
    assert [budget.admit("a", "192.0.2.1")[0] for _ in range(4)] == [True, True, False, False]
    assert budget.admit("a", "192.0.2.2") == (True, 0)
    assert budget.admit("a", "192.0.2.3") == (False, 0)  # the action's own total
    assert budget.admit("b", "192.0.2.1") == (True, 0)
    now[0] = 61.0
    assert budget.admit("a", "192.0.2.1") == (True, 3)
    assert budget.admit("a", "192.0.2.1") == (True, 0)


def test_addresses_are_grouped_so_one_ipv6_customer_counts_once():
    assert address_group("2001:db8:1:2:3::4") == address_group("2001:db8:1:2:ffff::1")
    assert address_group("2001:db8:1:2::1") != address_group("2001:db8:1:3::1")
    assert address_group("::ffff:192.0.2.7") == "192.0.2.7"
    assert address_group("not an address") is None and address_group(None) is None
    assert is_local("127.0.0.1") and is_local("::1") and is_local(None) and not is_local("192.0.2.7")


def test_the_address_limit_recovers_and_forgets():
    now = [0.0]
    limit = AddressLimit(limit=2, window_seconds=10, max_addresses=3, clock=lambda: now[0])
    assert [limit.allow("192.0.2.1") for _ in range(3)] == [True, True, False]
    assert all(limit.allow("127.0.0.1") for _ in range(10))
    for i in range(2, 9):
        assert limit.allow(f"192.0.2.{i}")
    assert len(limit._seen) <= 3
    now[0] = 11.0
    assert limit.allow("192.0.2.1")


def test_connection_slots_are_bounded_per_address_and_in_total():
    slots = ConnectionSlots(total=3, per_address=2)
    assert slots.acquire("192.0.2.1") and slots.acquire("192.0.2.1") and not slots.acquire("192.0.2.1")
    assert slots.acquire("192.0.2.2") and not slots.acquire("192.0.2.3")
    slots.release("192.0.2.1")
    assert slots.acquire("192.0.2.3")
    assert MAX_PENDING_CHANNELS_PER_ADDRESS > 1


# ── device proofs ──────────────────────────────────────────────────────────


async def test_an_unsigned_proof_stores_no_nonce(api):
    alice = await api.onboard("alice")
    before = await _count(api, DeviceProofNonce)
    for nonce in ("n" * 22, "n" * 129):
        proof = f"{PROOF_VERSION}.{alice.device_id}.{nonce}.{int(time.time())}.AAAA"
        resp = await api.client.post(f"{P}/sessions/token", json={"device_credential": proof})
        assert resp.status_code == 401
    assert await _count(api, DeviceProofNonce) == before
    big = await api.client.post(f"{P}/sessions/token", json={"device_credential": "x" * 513})
    assert big.status_code == 422


async def test_a_timestamp_out_of_range_is_refused_not_an_error(api):
    alice = await api.onboard("alice")
    for stamp in ("9" * 30, "-" + "9" * 30):
        proof = f"{PROOF_VERSION}.{alice.device_id}.abc.{stamp}.AAAA"
        resp = await api.client.post(f"{P}/sessions/token", json={"device_credential": proof})
        assert resp.status_code == 401


async def test_a_signed_proof_still_works_once_and_expired_nonces_are_deleted(api):
    from datetime import datetime, timedelta, timezone

    alice = await api.onboard("alice")
    past = datetime.now(timezone.utc) - PROOF_FRESHNESS * 5
    async with api.storage.session() as s:
        s.add(DeviceProofNonce(nonce="old", device_id=uuid.UUID(str(alice.device_id)), seen_at=past,
                               expires_at=past + timedelta(seconds=1)))
        await s.commit()
    proof = build_device_proof(device_id=uuid.UUID(str(alice.device_id)), device_credential=alice.credential)
    first = await api.client.post(f"{P}/sessions/token", json={"device_credential": proof})
    replay = await api.client.post(f"{P}/sessions/token", json={"device_credential": proof})
    assert (first.status_code, replay.status_code) == (200, 401)
    assert await _count(api, DeviceProofNonce, DeviceProofNonce.nonce == "old") == 0


# ── request bodies, errors and documentation routes ────────────────────────


async def test_an_oversized_body_is_refused_before_it_is_read(api):
    declared = await api.client.post(f"{P}/graphs", content=b" " * (MAX_BODY_BYTES + 1),
                                     headers={"content-type": "application/json"})
    assert declared.status_code == 422
    assert declared.json()["error"]["details"] == {"reason": "body_too_large"}

    sent = 0

    async def chunks():
        nonlocal sent
        for _ in range(40):
            sent += 1
            yield b" " * 500_000

    chunked = await api.client.post(f"{P}/graphs", content=chunks(), headers={"content-type": "application/json"})
    assert chunked.status_code == 422 and chunked.json()["error"]["code"] == "validation_failed"
    assert sent <= 4


async def test_a_validation_error_names_the_field_but_not_the_value(api):
    resp = await api.client.post(f"{P}/sessions/token", json={"device_credential": {"x": "SENTINEL"}})
    assert resp.status_code == 422 and "SENTINEL" not in resp.text
    [error] = resp.json()["error"]["details"]["errors"]
    assert set(error) == {"type", "loc", "msg"} and error["loc"] == ["body", "device_credential"]


async def test_the_api_description_is_not_served(api):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert (await api.client.get(path)).status_code == 404


# ── standing consent to the restricted shell ───────────────────────────────


async def test_a_standing_grant_of_an_irreversible_capability_needs_reattestation(api):
    alice = await api.onboard("alice")
    async with api.storage.session() as s:
        user_id = (await s.get(Device, uuid.UUID(str(alice.device_id)))).user_id

    async def grant(capability: str):
        return await api.client.post(f"{P}/capabilities", headers=alice.auth, json={
            "capability": capability, "scope_type": "user", "scope_id": str(user_id)})

    refused = await grant("system.restricted")
    assert refused.status_code == 401
    assert refused.json()["error"]["details"]["step_up_required"] is True
    assert await _count(api, AuditEvent, AuditEvent.action == "session.step_up.required") == 1
    # The phone creates these in the background, with nobody present.
    assert (await grant("file.read")).status_code == 201
