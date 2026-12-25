"""The device channel endpoint — `WS /api/v1/devices/channel` (docs/23 §4).

The socket carries operations to a phone and results back. It is where the
server binds a live connection to exactly one `(user_id, device_id)`, and it
takes that binding only from credentials the server verifies itself
(PHONE-003):

1. The first frame is `hello` — an access token **and** a fresh device proof.
   Both are verified exactly as the HTTP API verifies them, and the proof's
   device must be the token's device. Credentials never travel in the URL.
2. The client's mapping version must equal the server's (docs/23 §5.1); a
   mismatch closes the socket — the client must update, never "try anyway".
3. Reminders (docs/22 §2) ride the same socket, only if the client declared
   the `reminders` feature in `hello`: owed reminders are sent right after
   `hello_ok`, and `reminder_ack` acknowledges one delivery addressed to this
   socket's own device. A reminder is a message, never an operation.
4. The binding lasts until the access token expires. `reauth` extends it with
   a fresh token for the *same* device and user; nothing can re-bind a socket
   to anyone else. The principal is re-checked every minute, so a revoked
   device, a suspended user or a logged-out session loses its socket even if
   no HTTP call happens to notice.

Every rejection is one close code, audited, with nothing about why a
credential failed revealed to the client beyond "authenticate again".
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from server.auth.errors import AccessTokenExpired, AuthError
from server.auth.sessions import ResolvedSession
from server.config.schema import AndroidConfig
from server.execution.android import MAPPING_VERSION
from server.execution.device_hub import DEVICE_CHANNEL, DeviceHub, DeviceSession
from server.gateway.security import SecurityCore
from server.security.audit import AuditLogger
from server.security.events import AuditAction
from server.security.unauthenticated import ConnectionSlots
from shared.schemas.device_channel import (
    MAX_CONTROL_FRAME_BYTES,
    MAX_SCREENSHOT_FRAME_BYTES,
    ChannelFeature,
    DeviceCloseCode,
    DeviceHello,
    DeviceHelloAck,
    DevicePlatformStatus,
    DeviceReauth,
    DeviceReauthAck,
    DeviceReminderAck,
)
from shared.schemas.enums import AuditActor, AuditResult, DevicePlatform

logger = logging.getLogger("hypermind.gateway.device_channel")

router = APIRouter(tags=["devices"])

_DEVICE_GONE = frozenset({"device_revoked", "user_not_active"})

HELLO_TIMEOUT_SECONDS = 10.0
REVALIDATE_SECONDS = 60.0
# Sockets that have connected but not yet authenticated.
MAX_PENDING_CHANNELS = 256
MAX_PENDING_CHANNELS_PER_ADDRESS = 8


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class _SocketConnection:
    """Adapts a Starlette WebSocket to the hub's `DeviceConnection`. Sends are
    serialized: two operations dispatched at once never interleave frames."""

    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket
        self._lock = asyncio.Lock()
        self._closed = False

    async def send_text(self, text: str) -> None:
        async with self._lock:
            if self._closed:
                raise ConnectionError("connection closed")
            await self._ws.send_text(text)

    async def close(self, code: int, reason: str) -> None:
        async with self._lock:
            if self._closed:
                return
            self._closed = True
            await self._ws.close(code=code, reason=reason)


def _host(websocket: WebSocket) -> str | None:
    return websocket.client.host if websocket.client else None


def _audit_logger(websocket: WebSocket, db) -> AuditLogger:
    return AuditLogger(db, request_id=uuid.uuid4(), client_host=_host(websocket),
                       unauthenticated=websocket.app.state.unauthenticated_audit)


async def _audit(websocket: WebSocket, action: AuditAction, result: AuditResult, **ids) -> None:
    storage = websocket.app.state.storage
    async with storage.session() as db:
        audit = AuditLogger(db, request_id=uuid.uuid4())
        await audit.record(
            actor=AuditActor.USER if ids.get("user_id") else AuditActor.SYSTEM,
            action=action,
            resource=f"device:{ids['device_id']}" if ids.get("device_id") else "device:*",
            result=result,
            **ids,
        )
        await db.commit()


async def _reject_before_hello(websocket: WebSocket, code: DeviceCloseCode, reason: str, *, resource: str) -> None:
    """Close a connection that never produced a valid hello, then audit it.

    Nothing from the frame is recorded — not its text, not a token it might
    have carried — only that a connection was refused and why (`resource`).
    The socket is closed first, and an audit failure is logged rather than
    raised, so a store problem can never keep a refused socket open."""

    with contextlib.suppress(Exception):
        await websocket.close(code=int(code), reason=reason)
    try:
        storage = websocket.app.state.storage
        async with storage.session() as db:
            await _audit_logger(websocket, db).record_unauthenticated(
                action=AuditAction.DEVICE_CHANNEL_REJECTED, resource=resource)
            await db.commit()
    except Exception:
        logger.exception("device channel: could not audit a refused connection (%s)", resource)


# Background resumes keep a reference until done.
_RESUMES: set[asyncio.Task] = set()


def _in_background(coro) -> None:
    task = asyncio.ensure_future(coro)
    _RESUMES.add(task)
    task.add_done_callback(_RESUMES.discard)


def _send_owed_reminders(websocket: WebSocket, user_id: uuid.UUID, device_id: uuid.UUID) -> None:
    """docs/22 §3: reminders queued while this device was offline. In the
    background, so the loop keeps reading (the device acks over this socket)."""

    inbox = getattr(websocket.app.state, "reminders", None)
    if inbox is None:
        return

    async def run() -> None:
        try:
            await inbox.device_connected(user_id=user_id, device_id=device_id)
        except Exception:  # noqa: BLE001 — they stay queued for the next connect
            logger.warning("sending queued reminders to device %s failed", device_id, exc_info=True)

    _in_background(run())


def _resume_waiting_tasks(websocket: WebSocket, device_id: uuid.UUID, dependencies: list[str]) -> None:
    """docs/23 §5.3: this device reports `dependencies` available. Tasks waiting
    on exactly this device for one of them are resumed — in the background,
    with their own transaction, because the retried operation's result must
    come back over this very socket, whose loop must keep reading. The report
    grants nothing: each resumed call is re-authorized by the engine, and a
    device that reports falsely just gets its operation refused again (the
    number of waits per task is bounded)."""

    agent_tasks = getattr(websocket.app.state, "agent_tasks", None)
    if agent_tasks is None:
        return
    storage = websocket.app.state.storage

    async def run() -> None:
        for dependency in dependencies:
            try:
                async with storage.session() as db:
                    audit = AuditLogger(db, request_id=uuid.uuid4())
                    await agent_tasks.resume_after_platform(db, device_id=device_id, dependency=dependency,
                                                            audit=audit)
                    await db.commit()
            except Exception:  # noqa: BLE001 — the task stays waiting until it resumes or expires
                logger.warning("resuming tasks waiting for %s on device %s failed", dependency, device_id,
                               exc_info=True)

    task = asyncio.ensure_future(run())
    _RESUMES.add(task)
    task.add_done_callback(_RESUMES.discard)


async def _authenticate(websocket: WebSocket, hello: DeviceHello) -> ResolvedSession | DeviceCloseCode:
    core: SecurityCore = websocket.app.state.security
    storage = websocket.app.state.storage
    async with storage.session() as db:
        audit = _audit_logger(websocket, db)
        try:
            resolved = await core.sessions.resolve_principal(db, hello.access_token)
            device = await core.devices.verify_proof(db, hello.device_proof, audit=audit)
        except AccessTokenExpired:
            await db.commit()
            return DeviceCloseCode.AUTH_EXPIRED
        except AuthError:
            await db.commit()
            return DeviceCloseCode.AUTH_FAILED
        if device.platform is not DevicePlatform.ANDROID:
            # OD-DESK-1: the channel carries device operations, and only a
            # phone executes them. A desktop companion (or any future
            # platform) is refused here, so it can never become a dispatch
            # target, receive a reminder or resume a waiting task.
            await audit.record(
                actor=AuditActor.SYSTEM,
                action=AuditAction.DEVICE_CHANNEL_REJECTED,
                resource=f"device:{device.device_id}",
                result=AuditResult.BLOCKED,
            )
            await db.commit()
            return DeviceCloseCode.AUTH_FAILED
        if device.device_id != resolved.principal.device_id or device.user_id != resolved.principal.user_id:
            # A proof for one device riding another device's token: refused,
            # never "bound to whichever one looks right".
            await audit.record(
                actor=AuditActor.SYSTEM,
                action=AuditAction.DEVICE_CHANNEL_REJECTED,
                resource="device:*",
                result=AuditResult.BLOCKED,
            )
            await db.commit()
            return DeviceCloseCode.AUTH_FAILED
        await db.commit()
    return resolved


async def _revalidate(websocket: WebSocket, token: str, session: DeviceSession) -> ResolvedSession | DeviceCloseCode:
    core: SecurityCore = websocket.app.state.security
    async with websocket.app.state.storage.session() as db:
        try:
            resolved = await core.sessions.resolve_principal(db, token)
        except AccessTokenExpired:
            return DeviceCloseCode.AUTH_EXPIRED
        except AuthError as exc:
            # `revoked` tells the phone to wipe its enrollment, so it is sent
            # only when the device itself (or its user) is gone. A logged-out or
            # rotated-away token is `auth_expired`: the phone re-authenticates
            # with its device proof, which fails on its own if that is revoked.
            if exc.reason in _DEVICE_GONE:
                return DeviceCloseCode.REVOKED
            return DeviceCloseCode.AUTH_EXPIRED
    principal = resolved.principal
    if principal.device_id != session.device_id or principal.user_id != session.user_id:
        return DeviceCloseCode.AUTH_FAILED
    return resolved


async def _hello(websocket: WebSocket) -> tuple[DeviceHello, ResolvedSession] | None:
    """Read and authenticate the first frame. `None`: the socket is closed."""

    try:
        raw = await asyncio.wait_for(websocket.receive_text(), HELLO_TIMEOUT_SECONDS)
    except WebSocketDisconnect:
        return None  # the client left before saying anything: no decision was made
    except asyncio.TimeoutError:
        await _reject_before_hello(websocket, DeviceCloseCode.AUTH_FAILED, "authenticate first",
                                   resource="device_channel:hello_timeout")
        return None
    except KeyError:
        # A binary first frame: Starlette's receive_text has no "text" key.
        await _reject_before_hello(websocket, DeviceCloseCode.PROTOCOL_ERROR, "expected hello",
                                   resource="device_channel:invalid_hello")
        return None
    try:
        if len(raw.encode("utf-8")) > MAX_CONTROL_FRAME_BYTES:
            raise ValueError("oversized hello")
        hello = DeviceHello.model_validate_json(raw)
    except (ValueError, ValidationError):
        await _reject_before_hello(websocket, DeviceCloseCode.PROTOCOL_ERROR, "expected hello",
                                   resource="device_channel:invalid_hello")
        return None

    outcome = await _authenticate(websocket, hello)
    if isinstance(outcome, DeviceCloseCode):
        async with websocket.app.state.storage.session() as db:
            await _audit_logger(websocket, db).record_unauthenticated(
                action=AuditAction.DEVICE_CHANNEL_REJECTED, resource="device:*")
            await db.commit()
        await websocket.close(code=int(outcome), reason="authentication failed")
        return None
    return hello, outcome


@router.websocket("/devices/channel")
async def device_channel(websocket: WebSocket) -> None:
    await websocket.accept()
    hub: DeviceHub | None = getattr(websocket.app.state, "device_hub", None)
    android: AndroidConfig = getattr(websocket.app.state, "android", None) or AndroidConfig()
    if hub is None or not android.enabled:
        await websocket.close(code=int(DeviceCloseCode.CHANNEL_DISABLED), reason="device channel disabled")
        return

    slots: ConnectionSlots = websocket.app.state.pending_channels
    host = _host(websocket)
    if not slots.acquire(host):
        logger.warning("device channel: too many connections waiting to authenticate; one was closed")
        await websocket.close(code=1013, reason="try again later")
        return
    authenticated = None
    try:
        authenticated = await _hello(websocket)
    finally:
        slots.release(host)
    if authenticated is None:
        return
    hello, resolved = authenticated
    principal = resolved.principal

    if hello.mapping_version != MAPPING_VERSION:
        await _audit(websocket, AuditAction.DEVICE_CHANNEL_REJECTED, AuditResult.BLOCKED,
                     user_id=principal.user_id, device_id=principal.device_id)
        await websocket.close(code=int(DeviceCloseCode.MAPPING_VERSION_MISMATCH), reason=MAPPING_VERSION)
        return

    connection = _SocketConnection(websocket)
    session = await hub.attach(user_id=principal.user_id, device_id=principal.device_id, connection=connection,
                               features=frozenset(hello.features))
    await _audit(websocket, AuditAction.DEVICE_CHANNEL_OPENED, AuditResult.SUCCESS,
                 user_id=principal.user_id, device_id=principal.device_id)
    token = hello.access_token
    expires_at = resolved.token_expires_at or _utcnow()
    close_code: DeviceCloseCode | None = None
    try:
        await connection.send_text(
            DeviceHelloAck(
                device_id=principal.device_id, mapping_version=MAPPING_VERSION,
                server_time=_utcnow(), session_expires_at=expires_at,
            ).model_dump_json()
        )
        if ChannelFeature.REMINDERS in session.features:
            _send_owed_reminders(websocket, principal.user_id, principal.device_id)
        # docs/23 §4: the channel is back, authenticated as exactly this
        # device. A task that waited for it (its device was offline and was
        # sent a wake) proposes its call again through every check. A push
        # alone resumes nothing — only this authenticated reconnect does.
        _resume_waiting_tasks(websocket, principal.device_id, [DEVICE_CHANNEL])
        while True:
            wait = min(REVALIDATE_SECONDS, (expires_at - _utcnow()).total_seconds())
            if wait <= 0:
                close_code = DeviceCloseCode.AUTH_EXPIRED
                break
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), wait)
            except asyncio.TimeoutError:
                check = await _revalidate(websocket, token, session)
                if isinstance(check, DeviceCloseCode):
                    close_code = check
                    break
                continue
            if len(raw.encode("utf-8")) > MAX_SCREENSHOT_FRAME_BYTES:
                close_code = DeviceCloseCode.PROTOCOL_ERROR
                break
            try:
                frame_type = json.loads(raw).get("type")
            except (ValueError, AttributeError):
                close_code = DeviceCloseCode.PROTOCOL_ERROR
                break
            if frame_type == "result":
                hub.deliver(session, raw)
            elif frame_type == "reauth":
                try:
                    reauth = DeviceReauth.model_validate_json(raw)
                except ValidationError:
                    close_code = DeviceCloseCode.PROTOCOL_ERROR
                    break
                check = await _revalidate(websocket, reauth.access_token, session)
                if isinstance(check, DeviceCloseCode):
                    close_code = check
                    break
                token = reauth.access_token
                expires_at = check.token_expires_at or _utcnow()
                await connection.send_text(DeviceReauthAck(session_expires_at=expires_at).model_dump_json())
            elif frame_type == "reminder_ack":
                try:
                    ack = DeviceReminderAck.model_validate_json(raw)
                except ValidationError:
                    close_code = DeviceCloseCode.PROTOCOL_ERROR
                    break
                inbox = getattr(websocket.app.state, "reminders", None)
                if inbox is not None:
                    # Scoped to this socket's own binding: a device can only
                    # acknowledge a reminder addressed to itself.
                    await inbox.acknowledge(user_id=principal.user_id, device_id=principal.device_id,
                                            delivery_id=ack.delivery_id)
            elif frame_type == "platform_status":
                try:
                    status = DevicePlatformStatus.model_validate_json(raw)
                except ValidationError:
                    close_code = DeviceCloseCode.PROTOCOL_ERROR
                    break
                hub.record_platform_status(session, status.platforms)
                available = sorted(dep.value for dep, ok in status.platforms.items() if ok)
                if available:
                    _resume_waiting_tasks(websocket, principal.device_id, available)
            else:
                close_code = DeviceCloseCode.PROTOCOL_ERROR
                break
    except WebSocketDisconnect:
        pass
    except ConnectionError:
        pass
    finally:
        await hub.detach(session)
        if close_code is not None:
            with contextlib.suppress(Exception):
                await connection.close(int(close_code), close_code.name.lower())
        await _audit(websocket, AuditAction.DEVICE_CHANNEL_CLOSED, AuditResult.SUCCESS,
                     user_id=principal.user_id, device_id=principal.device_id)
