"""FastAPI application factory.

Versioning (02_API_PROTOCOL.md §1.5): "All endpoints are namespaced
`/api/v1/...`." This factory mounts exactly one versioned router; a future
breaking change adds a sibling `/api/v2` router rather than mutating this
one (the doc's own guidance).
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Protocol, Sequence

from fastapi import APIRouter, FastAPI

from server.config import AppConfig
from server.config.schema import AndroidConfig, DesktopConfig
from server.execution.device_hub import DeviceHub
from server.gateway.body_limit import BodyLimitMiddleware
from server.gateway.errors import install_error_handlers
from server.gateway.request_context import RequestIdMiddleware
from server.gateway.agent_port import AgentTaskPort
from server.gateway.agents_port import AgentFactoryPort
from server.gateway.control_port import SupervisorControlPort
from server.gateway.console_port import OperatorConsolePort
from server.gateway.memory_port import MemoryPort, VaultPort
from server.gateway.scheduler_port import ReminderInbox, SchedulerPort
from server.gateway.voice_port import VoicePort
from server.gateway.routers import admin as admin_routes
from server.gateway.routers import (
    agent,
    agents,
    approved_sites,
    auth,
    capabilities,
    control,
    device_channel,
    graphs,
    health,
    intelligence,
    jobs,
    me,
    memory,
    model_config,
    sessions,
    usage,
    vault,
    voice,
)
from server.gateway.security import SecurityCore, build_security_core
from server.gateway.security_errors import install_security_error_handlers
from server.gateway.web_ui import mount_web_ui
from server.security.unauthenticated import AddressLimit, ConnectionSlots, UnauthenticatedAuditBudget
from server.security.usage import usage_limits_from_config
from server.storage import StorageBackend

API_V1_PREFIX = "/api/v1"

logger = logging.getLogger("hypermind.gateway.app")


class BackgroundService(Protocol):
    """Something the composition root runs for the app's lifetime (the
    scheduler's runner, docs/22 §3). Started after startup checks, stopped at
    shutdown before storage is disposed."""

    async def start(self) -> None: ...

    async def stop(self) -> None: ...


def create_app(
    *,
    config: AppConfig | None = None,
    storage: StorageBackend | None = None,
    security: SecurityCore | None = None,
    unlock_secrets_on_startup: bool = False,
    reconcile_tasks_on_startup: bool = False,
    agent_tasks: AgentTaskPort | None = None,
    supervisor_control: SupervisorControlPort | None = None,
    memory_port: MemoryPort | None = None,
    vault_port: VaultPort | None = None,
    android_config: AndroidConfig | None = None,
    desktop_config: DesktopConfig | None = None,
    device_hub: DeviceHub | None = None,
    scheduler_port: SchedulerPort | None = None,
    reminder_inbox: ReminderInbox | None = None,
    voice_port: VoicePort | None = None,
    operator_console: OperatorConsolePort | None = None,
    agent_factory: AgentFactoryPort | None = None,
    background: Sequence[BackgroundService] = (),
) -> FastAPI:
    """Build the FastAPI app.

    `storage` may be injected directly (tests construct their own throwaway
    backend and pass it in); otherwise a `SQLAlchemyStorageBackend` is built
    from `config.database_url` at startup. Foundation never runs
    `init_models()`/migrations implicitly here — schema initialization is a
    documented bootstrap step (15_CONFIGURATION_SELF_HOSTING.md §3), not an
    app-startup side effect, so a misconfigured/un-migrated deployment fails
    loudly rather than silently creating an unexpected schema.
    """

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        if unlock_secrets_on_startup:
            # 12 §3's unlock step. Any failure propagates and the server refuses
            # to serve: a running Hypermind whose SecretStore is locked cannot
            # register a device or verify a credential, so starting anyway would
            # be the "degraded, silently-secretless mode" 12 §8 forbids.
            from server.gateway.security import unlock_secret_store, verify_oidc_client_secret

            await unlock_secret_store(app.state.security, app.state.storage)
            # A configured Google client-secret reference that cannot resolve
            # stops startup here, naming the setting (never a value).
            await verify_oidc_client_secret(app.state.security, app.state.storage)
        if reconcile_tasks_on_startup and agent_tasks is not None:
            # 18 / DECISION_REGISTER: a restart fails the tasks it interrupted
            # closed. Done before the first request is served, so nothing can
            # race it; a failure here stops the server from starting.
            await _reconcile_tasks(app.state.storage, agent_tasks)
        started: list[BackgroundService] = []
        for service in background:
            await service.start()
            started.append(service)
        try:
            yield
        finally:
            for service in reversed(started):
                try:
                    await service.stop()
                except Exception:  # noqa: BLE001 — shutdown continues regardless
                    logger.exception("background service failed to stop cleanly")
            core: SecurityCore | None = getattr(app.state, "security", None)
            if core is not None:
                # Drop the unwrapped DEK rather than leaving it in the memory of
                # a process that is shutting down (12 §3 — a restart requires a
                # fresh unlock; nothing auto-unlocks from disk).
                core.secret_store.lock()
            backend: StorageBackend | None = getattr(app.state, "storage", None)
            if backend is not None:
                await backend.dispose()

    # No interactive docs or schema route: they would describe the whole API to
    # anyone. `app.openapi()` still builds the schema in-process.
    app = FastAPI(title="Hypermind Track B — Gateway", lifespan=_lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    # Added first, so it runs inside the request-id middleware.
    app.add_middleware(BodyLimitMiddleware, exempt_paths=frozenset({f"{API_V1_PREFIX}/voice/transcribe"}))
    app.add_middleware(RequestIdMiddleware)
    # What callers with no proven identity can make this process write or hold.
    app.state.unauthenticated_audit = UnauthenticatedAuditBudget()
    app.state.login_starts = AddressLimit(limit=auth.LOGIN_STARTS_PER_ADDRESS,
                                          window_seconds=auth.LOGIN_START_WINDOW_SECONDS)
    app.state.pending_channels = ConnectionSlots(total=device_channel.MAX_PENDING_CHANNELS,
                                                 per_address=device_channel.MAX_PENDING_CHANNELS_PER_ADDRESS)
    install_error_handlers(app)
    # Installed after the foundation handlers so the security mappings take
    # precedence for their own exception types (02 §1.7).
    install_security_error_handlers(app)

    v1 = APIRouter(prefix=API_V1_PREFIX)
    v1.include_router(health.router)
    v1.include_router(auth.router)
    v1.include_router(sessions.router)
    v1.include_router(graphs.router)
    v1.include_router(capabilities.router)
    v1.include_router(approved_sites.router)
    v1.include_router(agent.router)
    v1.include_router(agents.router)
    v1.include_router(control.router)
    v1.include_router(admin_routes.router)
    v1.include_router(memory.router)
    v1.include_router(vault.router)
    v1.include_router(jobs.router)
    v1.include_router(voice.router)
    v1.include_router(device_channel.router)
    v1.include_router(me.router)
    v1.include_router(usage.router)
    v1.include_router(model_config.router)
    v1.include_router(intelligence.router)
    app.include_router(v1)
    app.include_router(auth.public_router)
    # Pilot plan C11 / docs/30: the browser client's static files (no data).
    mount_web_ui(app)

    # The agent runtime is assembled above this layer (server/composition/) and
    # handed in through the `AgentTaskPort` Protocol: the gateway sits below
    # `server.agent` in the layering (16 §2) and cannot import it. Without one,
    # the agent endpoints answer `503 dependency_unavailable` explicitly.
    app.state.agent_tasks = agent_tasks
    # docs/29 — the Agent Factory, assembled above this layer. Without one
    # (`agents.enabled: false`), the `/agents` endpoints answer `503`.
    app.state.agent_factory = agent_factory
    # 18 §5.4 — likewise assembled above this layer. Without one, the control
    # endpoints answer `503` (after superuser authentication).
    app.state.supervisor_control = supervisor_control
    # 28 — the operator console's read-only views (DASH-002). Without one, the
    # `/admin/*` views answer `503` (after superuser authentication).
    app.state.operator_console = operator_console
    # 11 / docs/21 — assembled above this layer too. Without one, the memory and
    # vault endpoints answer `503` with `mem0` / `vault` (02 §13).
    app.state.memory = memory_port
    app.state.vault = vault_port
    # docs/22 — assembled above this layer too. Without one, the job endpoints
    # answer `503` with `scheduler` (02 §13, FAIL-010), and the device channel
    # carries no reminders.
    app.state.scheduler = scheduler_port
    app.state.reminders = reminder_inbox
    # docs/27 — assembled above this layer too. Without one, the voice endpoints
    # answer `503` with `voice`; nothing else depends on it (VOI-T1).
    app.state.voice = voice_port
    app.state.intelligence_enabled = bool(config.intelligence.enabled) if config else False
    # Pilot plan C3: what the operator switched on, reported by `GET /me`.
    app.state.features = me.features_from_config(config)
    # Pilot plan C6: the configured limits `GET /usage` reports against.
    app.state.usage_limits = usage_limits_from_config(config) if config else None
    # Pilot plan C7: the operator-published models a user may select.
    app.state.model_catalog = model_config.catalog_from_config(config)
    # docs/30: the Intelligence Workbench reads the operator's catalogue from
    # here (`workbench.enabled: false` → its routes answer 503).
    app.state.workbench_config = config
    # docs/23 — App Links, the device channel. An explicit argument wins over
    # the loaded config; with neither, the defaults (everything off) apply.
    app.state.android = android_config or (config.android if config else AndroidConfig())
    # OD-DESK-1 — the desktop companion's login handoff (off by default). An
    # explicit argument wins over the loaded config, as for Android.
    app.state.desktop = desktop_config or (config.desktop if config else DesktopConfig())
    # The device channel's hub, built by the composition root when
    # `android.enabled` (the same object the Android tools send through).
    # Without one the channel endpoint closes every socket as disabled.
    app.state.device_hub = device_hub

    # Storage is attached synchronously at construction time, not deferred
    # to lifespan startup: deterministic initialization (§11), and it does
    # not depend on a test client actually driving the ASGI lifespan
    # protocol (not every ASGI transport does). Lifespan is used only for
    # shutdown cleanup above.
    if storage is not None:
        app.state.storage = storage
    elif config is not None:
        from server.storage import SQLAlchemyStorageBackend

        app.state.storage = SQLAlchemyStorageBackend(config.database_url)
    else:
        raise RuntimeError(
            "create_app() requires either `config` or a pre-built `storage` backend"
        )

    # The security core is assembled here and attached alongside storage, for the
    # same reason storage is: deterministic construction, not a lifespan side
    # effect. It is built **locked** — the SecretStore cannot resolve anything
    # until an operator supplies the KEK out-of-band via `unlock_secret_store`
    # (12 §3). A caller may pass a pre-built core to supply a different OIDC
    # provider (AUTH-001's replaceable identity provider).
    if security is not None:
        app.state.security = security
    elif config is not None:
        app.state.security = build_security_core(config)
    else:
        raise RuntimeError(
            "create_app() requires either `config` or a pre-built `security` core"
        )

    return app


async def _reconcile_tasks(storage, agent_tasks: AgentTaskPort) -> None:
    import uuid

    from server.security.audit import AuditLogger

    async with storage.session() as session:
        closed = await agent_tasks.reconcile_after_restart(
            session, audit=AuditLogger(session, request_id=uuid.uuid4())
        )
        await session.commit()
    if closed:
        logger.warning("closed %d task(s) left unfinished by the previous server run", len(closed))
