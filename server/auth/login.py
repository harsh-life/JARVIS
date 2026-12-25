"""The OIDC login flow — state, nonce, PKCE, and subject→user mapping (03 §2).

This module owns 03 §2.3's checks 6 and 7, the two that are properties of the
*login attempt* rather than of the token:

6. **State** existed, was unused, not expired — and is marked used
   **immediately** (single-use). This is both the CSRF defense and the reason a
   captured callback cannot be replayed (AUTH-T2).
7. **PKCE** — the `code_verifier` stored under this state is what the token
   exchange presents, so an intercepted authorization code is useless without
   the verifier that never left this server.

The token-intrinsic checks (1–5) are in `server/auth/oidc.py`.

`[LOCKED]` (03 §2.3) any failure → `401`, an AuditEvent, **no session and no
user mutation**. `complete()` is written so the mutation (user creation) happens
strictly after every check has passed — there is no path that creates a user and
then rejects the login (AUTH-T1).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from server.auth.bootstrap import issue_bootstrap_token
from server.auth.client_secret import ClientSecretSource
from server.auth.desktop_handoff import DESKTOP_HANDOFF_TTL, issue_desktop_handoff
from server.auth.errors import (
    AuthError,
    InvalidLoginState,
    LoginNotAdmitted,
    OIDCClientRejected,
    OIDCClientSecretUnavailable,
)
from server.auth.oidc import (
    OIDCProvider,
    code_challenge_for,
    generate_code_verifier,
    validate_id_token,
)
from server.auth.repository import AuthRepository
from server.secrets.crypto import generate_token
from server.security.audit import AuditLogger
from server.security.events import AuditAction
from server.storage.models import OIDCLoginState, User
from shared.schemas.enums import AuditActor, AuditResult

# Long enough for a human to complete Google's consent screen, short enough that
# an abandoned login is not a standing CSRF window.
LOGIN_STATE_TTL = timedelta(minutes=10)

# How long a login state is kept *after* it expires, so a late callback still
# fails as "expired"/"replayed" in the audit trail rather than "unknown". After
# that it is deleted the next time a login starts: `/auth/oidc/start` is public,
# and without pruning every call would leave a row behind for good.
LOGIN_STATE_RETENTION = timedelta(hours=1)

# `security.rate_limits.oidc_pending_login_states`' default: the most unexpired,
# unused login states that may exist at once (see `OIDCLoginFlow.start`).
MAX_PENDING_LOGIN_STATES = 1000

logger = logging.getLogger("hypermind.auth.login")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Admission:
    """Who may sign in (OD-PILOT-5). Empty on both sides → anyone may (the
    development default). Matching is exact and case-insensitive, on the
    provider's *verified* email only: no wildcard, and a domain never covers
    its subdomains."""

    emails: frozenset[str] = frozenset()
    domains: frozenset[str] = frozenset()

    @property
    def restricted(self) -> bool:
        return bool(self.emails or self.domains)

    def admits(self, email: str | None, *, verified: bool) -> bool:
        if not self.restricted:
            return True
        if not email or not verified:
            return False
        address = email.strip().lower()
        _, _, domain = address.rpartition("@")
        return address in self.emails or (bool(domain) and domain in self.domains)


@dataclass(frozen=True)
class LoginStart:
    redirect_url: str
    state: str


@dataclass(frozen=True)
class DesktopLoginRequest:
    """OD-DESK-1: what the desktop companion sends to start its login — its
    own nonce, the S256 challenge of a verifier only it holds, and the
    loopback port to be returned to. Validated by the router."""

    state: str
    challenge: str
    port: int


@dataclass(frozen=True)
class DesktopReturn:
    """A completed desktop login: the one-time handoff code and where the
    callback hands it back (`server/auth/desktop_handoff.py`)."""

    handoff_code: str
    state: str
    port: int


@dataclass(frozen=True)
class LoginCompletion:
    user: User
    created: bool
    needs_device_registration: bool
    # The bootstrap token — absent for a desktop login, which is returned a
    # handoff code instead (`desktop`), so no bearer credential reaches a URL.
    bootstrap_token: str | None
    # The app-generated nonce this login was started with, if any (docs/23 §3).
    app_state: str | None = None
    desktop: DesktopReturn | None = None


class OIDCLoginFlow:
    def __init__(
        self,
        provider: OIDCProvider,
        *,
        redirect_uri: str,
        repository: AuthRepository | None = None,
        state_ttl: timedelta = LOGIN_STATE_TTL,
        admission: Admission | None = None,
        client_secret: ClientSecretSource | None = None,
        max_pending_states: int = MAX_PENDING_LOGIN_STATES,
    ) -> None:
        if max_pending_states <= 0:
            raise ValueError("max_pending_states must be positive")
        self._provider = provider
        self._max_pending_states = max_pending_states
        self._redirect_uri = redirect_uri
        self._repo = repository or AuthRepository()
        self._state_ttl = state_ttl
        self._admission = admission or Admission()
        # `security.oidc.client_secret_ref`, when configured: resolved for each
        # exchange (`_exchange_and_validate`), never held as a value.
        self._client_secret = client_secret

    async def verify_client_secret(self, session: AsyncSession) -> None:
        """Startup check of the configured client-secret reference, if any
        (`ClientSecretSource.verify`); nothing is decrypted."""

        if self._client_secret is not None:
            await self._client_secret.verify(session)

    async def probe_client_authentication(self, session: AsyncSession, audit: AuditLogger) -> str:
        """Operator check (`oidc_client_secret check --live`): ask the provider
        whether it accepts this client's credentials, using a deliberately
        invalid code (`GoogleOIDCProvider.probe_client_authentication`). The
        secret is resolved here, inside the auth boundary, passed only to that
        one request, and never returned. "unsupported" for a provider without
        the probe."""

        probe = getattr(self._provider, "probe_client_authentication", None)
        if probe is None:
            return "unsupported"
        secret = await self._client_secret.resolve(session, audit) if self._client_secret is not None else None
        try:
            return await probe(client_secret=secret, redirect_uri=self._redirect_uri)
        finally:
            del secret

    async def start(
        self,
        session: AsyncSession,
        *,
        audit: AuditLogger,
        app_state: str | None = None,
        desktop: DesktopLoginRequest | None = None,
    ) -> LoginStart:
        """03 §2.1: generate state, nonce, and a PKCE verifier/challenge pair,
        store `{state → (nonce, code_verifier)}` with a short TTL, and return the
        provider redirect.

        All three values come from the same CSPRNG the rest of the branch uses.
        The verifier is stored server-side and **never** sent to the client, so
        the client cannot complete an exchange it did not start.

        The endpoint is public, so the table is kept bounded here rather than
        trusted to the edge throttle alone: states more than
        `LOGIN_STATE_RETENTION` past expiry are deleted, and once
        `max_pending_states` unexpired, unused states exist the oldest make room
        for the new one. Refusing instead would let anyone who fills the table
        keep every user out; this way a flood can at most cut short logins that
        were already waiting. The ceiling is a count, then an insert —
        concurrent starts can overshoot it by the number in flight, which a
        backstop tolerates.
        """

        now = _utcnow()
        await session.execute(
            delete(OIDCLoginState).where(OIDCLoginState.expires_at < now - LOGIN_STATE_RETENTION)
        )
        pending = (
            await session.execute(
                select(func.count())
                .select_from(OIDCLoginState)
                .where(OIDCLoginState.expires_at > now, OIDCLoginState.used_at.is_(None))
            )
        ).scalar_one()
        if pending >= self._max_pending_states:
            # A log line, not an AuditEvent: an audit row per start would
            # rebuild the very growth this ceiling exists to stop.
            logger.warning(
                "oidc login start: %d pending login states (ceiling %d); dropping the oldest",
                pending,
                self._max_pending_states,
            )
            oldest = (
                await session.execute(
                    select(OIDCLoginState.state)
                    .where(OIDCLoginState.expires_at > now, OIDCLoginState.used_at.is_(None))
                    .order_by(OIDCLoginState.created_at, OIDCLoginState.state)
                    .limit(pending - self._max_pending_states + 1)
                )
            ).scalars().all()
            await session.execute(delete(OIDCLoginState).where(OIDCLoginState.state.in_(oldest)))

        state = generate_token()
        nonce = generate_token()
        code_verifier = generate_code_verifier()

        session.add(
            OIDCLoginState(
                state=state,
                nonce=nonce,
                code_verifier=code_verifier,
                redirect_uri=self._redirect_uri,
                created_at=_utcnow(),
                expires_at=_utcnow() + self._state_ttl,
                app_state=app_state,
                desktop_state=desktop.state if desktop else None,
                desktop_challenge=desktop.challenge if desktop else None,
                desktop_port=desktop.port if desktop else None,
            )
        )
        await session.flush()

        await audit.record_unauthenticated(action=AuditAction.OIDC_LOGIN_STARTED, resource="auth:oidc",
                                           result=AuditResult.SUCCESS)

        return LoginStart(
            redirect_url=self._provider.authorization_url(
                state=state,
                nonce=nonce,
                code_challenge=code_challenge_for(code_verifier),
                redirect_uri=self._redirect_uri,
            ),
            state=state,
        )

    async def complete(
        self,
        session: AsyncSession,
        *,
        code: str,
        state: str,
        audit: AuditLogger,
        desktop_handoff_ttl: timedelta = DESKTOP_HANDOFF_TTL,
    ) -> LoginCompletion:
        """03 §2.1's callback half.

        Order is load-and-spend-state → exchange → validate → *then* map to a
        user. The state is spent before the network call so a retry of the same
        callback cannot start a second exchange.
        """

        try:
            state_row = await self._spend_state(session, state)
            identity = await self._exchange_and_validate(
                session, code=code, state_row=state_row, audit=audit
            )
            # OD-PILOT-5: an account outside the allow-list is refused here,
            # after every token check and before any user row exists (AUTH-T1).
            if not self._admission.admits(identity.email, verified=identity.email_verified):
                raise LoginNotAdmitted("not on the sign-in allow-list")
        except AuthError as exc:
            await audit.record_unauthenticated(action=AuditAction.OIDC_LOGIN_REJECTED,
                                               resource=_rejection_resource(exc))
            raise exc

        # Every check has passed; only now is any state mutated (03 §2.4).
        user, created = await self._repo.find_or_create_user(session, identity)

        if created:
            await audit.record(
                actor=AuditActor.SYSTEM,
                action=AuditAction.USER_CREATED,
                resource=f"user:{user.user_id}",
                result=AuditResult.SUCCESS,
                user_id=user.user_id,
            )

        devices = await self._repo.active_devices_for_user(session, user_id=user.user_id)

        await audit.record(
            actor=AuditActor.SYSTEM,
            action=AuditAction.OIDC_LOGIN_SUCCEEDED,
            resource=f"user:{user.user_id}",
            result=AuditResult.SUCCESS,
            user_id=user.user_id,
        )

        if state_row.desktop_challenge is not None:
            # OD-DESK-1: a desktop login gets a handoff code, redeemable only
            # with the companion's verifier, instead of a bootstrap token.
            if state_row.desktop_state is None or state_row.desktop_port is None:
                raise InvalidLoginState("desktop_state_incomplete")
            handoff = await issue_desktop_handoff(
                session,
                user_id=user.user_id,
                code_challenge=state_row.desktop_challenge,
                ttl=desktop_handoff_ttl,
            )
            await audit.record(
                actor=AuditActor.SYSTEM,
                action=AuditAction.DESKTOP_HANDOFF_ISSUED,
                resource=f"user:{user.user_id}",
                result=AuditResult.SUCCESS,
                user_id=user.user_id,
            )
            return LoginCompletion(
                user=user,
                created=created,
                needs_device_registration=not devices,
                bootstrap_token=None,
                desktop=DesktopReturn(
                    handoff_code=handoff,
                    state=state_row.desktop_state,
                    port=state_row.desktop_port,
                ),
            )

        bootstrap_token = await issue_bootstrap_token(session, user_id=user.user_id)
        await audit.record(
            actor=AuditActor.SYSTEM,
            action=AuditAction.BOOTSTRAP_TOKEN_ISSUED,
            resource=f"user:{user.user_id}",
            result=AuditResult.SUCCESS,
            user_id=user.user_id,
        )

        return LoginCompletion(
            user=user,
            created=created,
            needs_device_registration=not devices,
            bootstrap_token=bootstrap_token,
            app_state=state_row.app_state,
        )

    async def _spend_state(self, session: AsyncSession, state: str) -> OIDCLoginState:
        """Check 6: existed, unused, unexpired — then mark used immediately."""

        if not state:
            raise InvalidLoginState("absent")

        row = await session.get(OIDCLoginState, state)
        if row is None:
            raise InvalidLoginState("unknown")
        if row.used_at is not None:
            raise InvalidLoginState("replayed")

        expires_at = row.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= _utcnow():
            raise InvalidLoginState("expired")

        # Conditional UPDATE, same reasoning as the bootstrap token: a
        # check-then-write would let two concurrent callbacks both proceed.
        result = await session.execute(
            update(OIDCLoginState)
            .where(
                OIDCLoginState.state == row.state,
                OIDCLoginState.used_at.is_(None),
            )
            .values(used_at=_utcnow())
        )
        await session.flush()
        if result.rowcount != 1:
            raise InvalidLoginState("replayed")

        return row

    async def _exchange_and_validate(
        self, session: AsyncSession, *, code: str, state_row: OIDCLoginState, audit: AuditLogger
    ):
        """Checks 7 then 1–5.

        The Google tokens obtained here are used for exactly one thing —
        deriving the identity — and are never returned, stored, or logged
        (03 §1: "never persisted by Hypermind").

        A configured client secret is resolved here, just before the exchange,
        and passed only to it; a failure to resolve it stops the login before
        any request leaves the server. The `redirect_uri` is the one stored
        with the login state, and the PKCE verifier is always sent.
        """

        extra: dict[str, str] = {}
        if self._client_secret is not None:
            extra["client_secret"] = await self._client_secret.resolve(session, audit)
        raw_id_token = await self._provider.exchange_code(
            code=code,
            code_verifier=state_row.code_verifier,
            redirect_uri=state_row.redirect_uri,
            **extra,
        )
        del extra

        return validate_id_token(
            raw_id_token,
            issuer=self._provider.issuer,
            audience=self._provider.client_id,
            expected_nonce=state_row.nonce,
            jwks=await self._provider.jwks(),
        )


def _rejection_resource(exc: AuthError) -> str:
    """The audit resource of a refused login: which stage refused it, never
    any detail of the token or the secret."""

    if isinstance(exc, LoginNotAdmitted):
        return "auth:oidc:not_admitted"
    if isinstance(exc, OIDCClientSecretUnavailable):
        return "auth:oidc:client_secret_unavailable"
    if isinstance(exc, OIDCClientRejected):
        return "auth:oidc:client_rejected"
    return "auth:oidc"
