"""Authentication failures (03 §2.3, §5.4).

`[LOCKED]` (03 §2.3) any validation failure → `401 unauthenticated`, an
AuditEvent, **no session, no user mutation**. These types exist so that
outcome cannot be reached by accident: there is no "authenticated with
warnings" state and no partial principal.

The messages are deliberately generic. 02 §1.6 requires a security failure not
to leak *why* in a way that aids probing, so "the audience claim did not match"
never reaches a client — it goes to the audit trail and the server log instead.
"""

from __future__ import annotations


class AuthError(Exception):
    """Base for every authentication failure.

    `reason` is the internal, auditable detail; `str(exc)` is the client-safe
    message. Keeping them as separate fields is what stops a handler from
    rendering the diagnostic by default.
    """

    client_message = "authentication failed"

    def __init__(self, reason: str) -> None:
        super().__init__(self.client_message)
        self.reason = reason


class InvalidIdToken(AuthError):
    """An id_token failed one of 03 §2.3's seven checks."""


class OIDCClientRejected(InvalidIdToken):
    """Google's token endpoint refused this deployment's own client credentials
    (`invalid_client`): the client ID is unknown or deleted, or the configured
    client secret does not belong to it. The person signing in did nothing
    wrong; still a `401` to the client (02 §1.6), but audited as its own stage
    so an operator can tell it from a bad token."""


class InvalidLoginState(AuthError):
    """The `state` was absent, already used, or expired (03 §2.3 check 6).

    Covers both the CSRF case and the replay case (AUTH-T2).
    """


class LoginCapacityReached(AuthError):
    """Too many logins are in flight (`security.rate_limits.oidc_pending_login_states`).

    `/auth/oidc/start` is public, and every call stores a login-state row; this
    is the in-app ceiling on how many unexpired, unused rows can exist at once,
    behind the per-address throttle at the edge (`deploy/Caddyfile`). Nothing
    was stored; rendered as `429 rate_limited`."""

    client_message = "too many sign-ins are in progress; try again shortly"


class LoginNotAdmitted(AuthError):
    """A valid login from an account outside the server's sign-in allow-list
    (OD-PILOT-5: the pilot is invite-only). Refused before any user row is
    created; rendered as `403`, never naming the list."""

    client_message = "this account is not admitted to this server"


class OIDCClientSecretUnavailable(AuthError):
    """The configured Google OAuth client secret (`security.oidc.client_secret_ref`)
    could not be resolved, so the code exchange was not attempted.

    A server-side misconfiguration, not a failure of the person signing in: it
    renders as `503 dependency_unavailable`. Neither the message nor `reason`
    ever carries the secret; `reason` names only which kind of reference failed.
    """

    client_message = "sign-in is not available on this server right now"


class InvalidBootstrapToken(AuthError):
    """The bootstrap token was absent, already used, expired, or bound to a
    different user (03 §3.2)."""


class InvalidDesktopHandoff(AuthError):
    """A desktop login handoff code was absent, unknown, already redeemed,
    expired, or presented without the verifier its login was started with
    (OD-DESK-1). Every case is the same failure to the client."""


class InvalidDeviceProof(AuthError):
    """The device-credential proof did not verify (03 §4).

    Raised for a malformed proof, a bad signature, a stale timestamp, a replayed
    nonce, a revoked device, and an inactive user alike — the client learns only
    that it must sign in again (03 §5.4).
    """


class InvalidAccessToken(AuthError):
    """The bearer token was absent, unknown, or revoked."""


class AccessTokenExpired(AuthError):
    """The bearer token is past its expiry.

    Distinct from `InvalidAccessToken` because 02 §1.7 gives it its own code
    (`token_expired`) so the client knows to refresh rather than to re-login
    (AUTH-T8). This is the one authentication distinction that is safe to
    surface: it discloses nothing about another principal.
    """

    client_message = "access token expired"


class StepUpRequired(AuthError):
    """A sensitive operation needs fresh authentication (03 §5.5, SESSION-003)."""

    client_message = "this operation requires re-authentication"
