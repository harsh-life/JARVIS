"""SQLAlchemy ORM models for the relational/identity store.

Source: 01_DATA_MODEL_SCHEMA.md §14 STORE-001(a) — "the relational/identity
store (users/devices/sessions/graphs/memberships/configs/grants/secret-refs/
audit/usage)". Mem0Fact and VaultDocument are deliberately absent from this
module: their storage is Mem0/ChromaDB (STORE-001b/c), a later branch's
concern (see shared/schemas/memory.py). ToolContract/ToolConfiguration are
also absent: 01 §10 recommends a git-backed registry for those, not a table.

These are storage-layer types, distinct from (and mapped to/from) the
Pydantic contracts in `shared/schemas/` — kept deliberately decoupled so the
contracts stay ORM-agnostic (§11 of this branch's instructions: "schema/model
definitions must not be tightly coupled to one ORM-specific assumption").

No column here ever holds a secret *value* (SECRET-004) — see
`SecretReference` below, and `tests/foundation/test_storage.py::test_secret_reference_table_has_no_value_column`.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    Uuid,
    event,
    text,
)
from sqlalchemy import JSON as SAJSON
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from server.storage.base import Base
from shared.schemas.enums import (
    AgentConfigScopeType,
    AuditActor,
    AuditResult,
    CapabilityScopeType,
    DevicePlatform,
    FactType,  # noqa: F401  (referenced in docstrings; kept for discoverability)
    GraphType,
    JobStatus,
    MembershipRole,
    PermissionDecisionValue,
    RiskCategory,
    SecretClass,
    SecretOwnerScopeType,
    UsageKind,
    UserStatus,
    Visibility,
)


def _sa_enum(enum_cls, name: str) -> SAEnum:
    """Store enum *values* (e.g. "private"), not Python member names (e.g.
    "PRIVATE") — the canonical registry (01 §1.2) is defined in lowercase
    string values, and that is what must round-trip through the DB."""

    return SAEnum(
        enum_cls,
        name=name,
        values_callable=lambda obj: [e.value for e in obj],
        native_enum=False,
    )


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    oidc_subject: Mapped[str] = mapped_column(String, nullable=False)
    oidc_issuer: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[UserStatus] = mapped_column(
        _sa_enum(UserStatus, "user_status"), nullable=False, default=UserStatus.ACTIVE
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_users_issuer_subject", "oidc_issuer", "oidc_subject", unique=True),
    )


class Device(Base):
    __tablename__ = "devices"

    device_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    platform: Mapped[DevicePlatform] = mapped_column(
        _sa_enum(DevicePlatform, "device_platform"), nullable=False, default=DevicePlatform.ANDROID
    )
    # A handle into the SecretStore (12_SECRETSTORE.md) — never a credential
    # value. Foundation does not implement resolution of this handle.
    credential_ref: Mapped[str] = mapped_column(String, nullable=False)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked: Mapped[bool] = mapped_column(nullable=False, default=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # docs/23 §3 / 03 §5.5: the public half (SPKI, P-256) of a key that needs
    # the user's biometric or device credential for every use; the one
    # outstanding step-up challenge (hash only); when it last verified.
    step_up_public_key: Mapped[str | None] = mapped_column(String, nullable=True)
    step_up_challenge_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    step_up_challenge_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reattested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # docs/23 §4 push wake: this device's own push registration token, bound
    # by the device itself over its authenticated session (never a claim about
    # another device). Unique: one token wakes exactly one device. Cleared on
    # revocation and when the provider reports it dead.
    push_provider: Mapped[str | None] = mapped_column(String(16), nullable=True)
    push_token: Mapped[str | None] = mapped_column(String(4096), nullable=True)
    push_token_registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_devices_user_id", "user_id"),
        Index("ux_devices_push_token", "push_token", unique=True),
    )


class Session(Base):
    __tablename__ = "sessions"

    session_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    device_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("devices.device_id"), nullable=False
    )
    # Denormalized for fast authZ (01 §2.3) — MUST equal Device.user_id.
    # Enforced at construction time by shared.schemas.identity.new_session_for_device;
    # DM-T6 is tested at that boundary (tests/foundation/test_schemas.py),
    # since SQLite cannot express a cross-table equality CHECK constraint.
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    active_graph_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("graphs.graph_id"), nullable=True
    )
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scope: Mapped[list | None] = mapped_column(SAJSON, nullable=True)

    __table_args__ = (
        Index("ix_sessions_device_id", "device_id"),
        Index("ix_sessions_user_id", "user_id"),
    )


class Graph(Base):
    __tablename__ = "graphs"

    graph_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.user_id"), nullable=False
    )
    type: Mapped[GraphType] = mapped_column(_sa_enum(GraphType, "graph_type"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_graphs_owner_user_id", "owner_user_id"),)


class GraphMembership(Base):
    __tablename__ = "graph_memberships"

    membership_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    graph_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("graphs.graph_id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    role: Mapped[MembershipRole] = mapped_column(
        _sa_enum(MembershipRole, "membership_role"), nullable=False
    )
    granted_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # DM-T7: a user has at most one *active* membership per graph.
        # SQLite/Postgres both support partial unique indexes.
        Index(
            "uq_graph_memberships_active",
            "graph_id",
            "user_id",
            unique=True,
            sqlite_where=text("revoked_at IS NULL"),
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_graph_memberships_user_id", "user_id"),
    )


class AgentConfiguration(Base):
    __tablename__ = "agent_configurations"

    config_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    scope_type: Mapped[AgentConfigScopeType] = mapped_column(
        _sa_enum(AgentConfigScopeType, "agentconfig_scope_type"), nullable=False
    )
    scope_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    # Embedded ModelConfiguration (shared.schemas.agent_config) as JSON —
    # secret_ref only inside, never a literal key (01 §4.1/§9.1).
    primary_model: Mapped[dict] = mapped_column(SAJSON, nullable=False)
    model_tools: Mapped[list | None] = mapped_column(SAJSON, nullable=True)
    enabled_tools: Mapped[list | None] = mapped_column(SAJSON, nullable=True)
    granted_capabilities: Mapped[list | None] = mapped_column(SAJSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("uq_agent_configurations_scope", "scope_type", "scope_id", unique=True),
    )


class PresentationSettingsRow(Base):
    """Pilot plan C10 (OD-CHAR-1/2/3): one user's character presentation
    settings, as the validated `CharacterPresentationSettings` document — only
    enumerated, boolean and numeric fields, no free text. Read by clients to
    render; nothing on the server reads it to decide anything (import-linter
    contract "Character presentation never reaches authority")."""

    __tablename__ = "presentation_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), primary_key=True)
    settings: Mapped[dict] = mapped_column(SAJSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CapabilityGrant(Base):
    __tablename__ = "capability_grants"

    grant_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    scope_type: Mapped[CapabilityScopeType] = mapped_column(
        _sa_enum(CapabilityScopeType, "capability_scope_type"), nullable=False
    )
    capability: Mapped[str] = mapped_column(String, nullable=False)
    resource_scope: Mapped[dict | None] = mapped_column(SAJSON, nullable=True)
    granted_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "ix_capability_grants_principal",
            "principal_id",
            "scope_type",
            "capability",
        ),
    )


class ApprovedSite(Base):
    """A site (`scheme://host[:port]`) this user answered "ask once" for: its
    pages may be read in any of their tasks without a new approval (HARD-AI-4)."""

    __tablename__ = "approved_sites"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), primary_key=True)
    site: Mapped[str] = mapped_column(String(300), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SecretReference(Base):
    """Metadata only — see module docstring. There is deliberately no
    column here, or anywhere in this file, capable of holding a secret
    value; that is asserted by test, not just by convention."""

    __tablename__ = "secret_references"

    secret_ref: Mapped[str] = mapped_column(String, primary_key=True)
    owner_scope_type: Mapped[SecretOwnerScopeType] = mapped_column(
        _sa_enum(SecretOwnerScopeType, "secret_owner_scope_type"), nullable=False
    )
    owner_scope_id: Mapped[str | None] = mapped_column(String, nullable=True)
    class_: Mapped[SecretClass] = mapped_column(
        _sa_enum(SecretClass, "secret_class"), name="class", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_secret_references_owner", "owner_scope_type", "owner_scope_id"),
    )


class AuditEvent(Base):
    """Append-only (PERM-006: the agent cannot disable or write false audit
    entries; foundation enforces "append-only" by never exposing an
    update/delete path for this table — there is no repository code for
    this table at all yet)."""

    __tablename__ = "audit_events"

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    # Identifiers, not foreign keys: a refusal's audit row may name an id that
    # does not exist (an unknown graph, a revoked session), and must still be
    # written (02 §1.2). Migration a2d6e8f4c0b9.
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    graph_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    actor: Mapped[AuditActor] = mapped_column(_sa_enum(AuditActor, "audit_actor"), nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    resource: Mapped[str] = mapped_column(String, nullable=False)
    decision: Mapped[PermissionDecisionValue | None] = mapped_column(
        _sa_enum(PermissionDecisionValue, "audit_decision"), nullable=True
    )
    result: Mapped[AuditResult] = mapped_column(_sa_enum(AuditResult, "audit_result"), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_audit_events_request_id", "request_id"),
        Index("ix_audit_events_user_timestamp", "user_id", "timestamp"),
        Index("ix_audit_events_graph_timestamp", "graph_id", "timestamp"),
    )


class UsageEvent(Base):
    __tablename__ = "usage_events"

    usage_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("devices.device_id"), nullable=True
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("sessions.session_id"), nullable=True
    )
    graph_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("graphs.graph_id"), nullable=True)
    kind: Mapped[UsageKind] = mapped_column(_sa_enum(UsageKind, "usage_kind"), nullable=False)
    provider: Mapped[str | None] = mapped_column(String, nullable=True)
    model: Mapped[str | None] = mapped_column(String, nullable=True)
    tool_id: Mapped[str | None] = mapped_column(String, nullable=True)
    tokens_or_units: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_cost: Mapped[float] = mapped_column(Float, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("tokens_or_units >= 0", name="ck_usage_events_tokens_nonneg"),
        CheckConstraint("estimated_cost >= 0", name="ck_usage_events_cost_nonneg"),
        Index("ix_usage_events_user_timestamp", "user_id", "timestamp"),
        Index("ix_usage_events_graph_timestamp", "graph_id", "timestamp"),
    )


class PermissionDecision(Base):
    """Append-only audited output of an authZ check. No repository code
    writes here yet — 04_AUTHORIZATION_GRAPH_RESOURCE.md's job."""

    __tablename__ = "permission_decisions"

    decision_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    principal_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    capability: Mapped[str] = mapped_column(String, nullable=False)
    resource_ref: Mapped[str] = mapped_column(String, nullable=False)
    decision: Mapped[PermissionDecisionValue] = mapped_column(
        _sa_enum(PermissionDecisionValue, "permission_decision_value"), nullable=False
    )
    risk_category: Mapped[RiskCategory] = mapped_column(
        _sa_enum(RiskCategory, "risk_category"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_permission_decisions_request_id", "request_id"),
        Index("ix_permission_decisions_principal_id", "principal_id"),
    )


class FileResource(Base):
    __tablename__ = "file_resources"

    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    source_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    graph_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("graphs.graph_id"), nullable=True)
    visibility: Mapped[Visibility] = mapped_column(
        _sa_enum(Visibility, "file_visibility"), nullable=False, default=Visibility.PRIVATE
    )
    sandbox_root: Mapped[str] = mapped_column(String, nullable=False)
    relative_path: Mapped[str] = mapped_column(String, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("size_bytes >= 0", name="ck_file_resources_size_nonneg"),
        Index("uq_file_resources_root_path", "sandbox_root", "relative_path", unique=True),
        Index("ix_file_resources_graph_owner", "graph_id", "owner_user_id"),
    )


class ScheduledJob(Base):
    __tablename__ = "scheduled_jobs"

    job_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    source_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    graph_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("graphs.graph_id"), nullable=True)
    visibility: Mapped[Visibility] = mapped_column(
        _sa_enum(Visibility, "job_visibility"), nullable=False, default=Visibility.PRIVATE
    )
    # SCHED-001 / DM-T4: never empty. Enforced at the Pydantic layer
    # (shared.schemas.resources.ScheduledJob) AND here at the DB layer
    # (defense in depth) — this is a data-integrity rule, not an
    # authorization decision.
    task_reason: Mapped[str] = mapped_column(String, nullable=False)
    schedule: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        _sa_enum(JobStatus, "job_status"), nullable=False, default=JobStatus.ACTIVE
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # docs/22 §3 — the scheduler backend's own state, kept on the job row so
    # the application database is the one job store: the next instant this job
    # is due (NULL once it will never fire again).
    next_fire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # docs/22 §1 provenance. `reason_source` says whose words `task_reason` is:
    # `user` — typed by the user into `POST /jobs`; `task_input` — copied by the
    # runtime from the user's own task instruction (never the worker's text).
    reason_source: Mapped[str] = mapped_column(String, nullable=False, default="user", server_default="user")
    origin_task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_tasks.task_id"), nullable=True
    )
    created_by_device_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("devices.device_id"), nullable=True
    )
    # docs/29 §17.1 (Phase 4): the agent this reminder offers to run — data
    # only. The scheduler never reads it beyond copying it onto the reminder
    # frame; it authorizes and starts nothing. Set by the Agent Factory through
    # the composition root; no request can name it.
    agent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)

    __table_args__ = (
        CheckConstraint("length(trim(task_reason)) > 0", name="ck_scheduled_jobs_reason_nonempty"),
        CheckConstraint("reason_source IN ('user','task_input')", name="ck_scheduled_jobs_reason_source"),
        Index("ix_scheduled_jobs_owner_status", "owner_user_id", "status"),
        Index("ix_scheduled_jobs_due", "status", "next_fire_at"),
        Index("ix_scheduled_jobs_owner_created", "owner_user_id", "created_at"),
        Index("ix_scheduled_jobs_agent", "agent_id"),
    )


class ScheduledJobFiring(Base):
    """One occurrence of a job coming due (docs/22 §2/§3) and what happened.

    `01` §1.2 locks `job.status` to `active|cancelled|fired`, so the outcomes
    docs/22 names (delivered late, undeliverable, missed, a failed fire-time
    re-check) are recorded here rather than by widening that enum. The unique
    `(job_id, scheduled_for)` makes firing idempotent: a duplicate scheduler
    event for the same due instant cannot fire it twice. No content: the
    reminder's words stay on the job row, owner-only.
    """

    __tablename__ = "scheduled_job_firings"

    firing_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("scheduled_jobs.job_id"), nullable=False)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    # Why a re-check refused, as an identifier (`user_not_active`, ...).
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    late: Mapped[bool] = mapped_column(nullable=False, default=False)
    # Occurrences of a recurring job folded into this one row by a misfire.
    coalesced: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    __table_args__ = (
        CheckConstraint(
            "outcome IN ('delivered','queued','undeliverable','missed','cancelled_recheck')",
            name="ck_scheduled_job_firings_outcome",
        ),
        CheckConstraint("coalesced >= 1", name="ck_scheduled_job_firings_coalesced"),
        Index("uq_scheduled_job_firings_occurrence", "job_id", "scheduled_for", unique=True),
        Index("ix_scheduled_job_firings_owner", "owner_user_id", "fired_at"),
    )


class ReminderDelivery(Base):
    """A reminder owed to one of the owner's devices (docs/22 §2/§3).

    Reminders carry no authority, so unlike device operations they may wait
    for an offline device (docs/23 §4): `pending` until sent on its channel,
    `sent` until the device acknowledges, then `acked`. `dropped` when the job
    was cancelled, the device revoked, or the owner no longer passes the
    re-check; `expired` past `expires_at`. Only ever the job owner's devices.
    """

    __tablename__ = "reminder_deliveries"

    delivery_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    firing_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("scheduled_job_firings.firing_id"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("scheduled_jobs.job_id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    device_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("devices.device_id"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','sent','acked','dropped','expired')",
            name="ck_reminder_deliveries_status",
        ),
        Index("uq_reminder_deliveries_firing_device", "firing_id", "device_id", unique=True),
        Index("ix_reminder_deliveries_device_status", "device_id", "status"),
    )


class VoiceEvent(Base):
    __tablename__ = "voice_events"

    voice_event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("sessions.session_id"), nullable=False)
    transcript: Mapped[str] = mapped_column(String, nullable=False)
    audio_retained: Mapped[bool] = mapped_column(nullable=False, default=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SpeakerContext(Base):
    __tablename__ = "speaker_contexts"

    speaker_context_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    speaker_id: Mapped[str] = mapped_column(String, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    utterance: Mapped[str] = mapped_column(String, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # DM-T8 / INV-14, enforced at the DB layer too (belt-and-suspenders with
    # the Pydantic Literal[False] in shared.schemas.voice.SpeakerContext):
    # this column can never be anything but false.
    is_authorization_signal: Mapped[bool] = mapped_column(nullable=False, default=False)

    __table_args__ = (
        # `NOT col`, not `col = 0`: PostgreSQL has no boolean = integer operator.
        CheckConstraint(
            "NOT is_authorization_signal",
            name="ck_speaker_contexts_never_auth_signal",
        ),
    )


#
# ─── security-core tables ────────────────────────────────────────────────
#
# 01_DATA_MODEL_SCHEMA.md enumerates Track B's *entities*; it does not
# enumerate the protocol/security-infrastructure tables the mechanisms in
# `03`/`07`/`12` need to exist at all (the same reasoning foundation used
# for `idempotency_keys`, below). Each table here names the locked
# requirement it exists to satisfy. None of them holds a secret in the
# clear: credential-shaped values are stored as SHA-256 hashes of
# high-entropy values (a leak yields nothing usable), and the SecretStore's
# material is AEAD ciphertext whose key never lives in this database.
#


class SecretStoreKey(Base):
    """The wrapped data-encryption key (12 §3 "key hierarchy").

    `wrapped_dek` is the DEK sealed under the KEK. `[LOCKED]` (12 §3) the
    KEK itself is **never** in this table, this database, or any file the
    application writes — it is supplied out-of-band at unlock time
    (server/secrets/kek.py). That separation is exactly what makes SS-T3
    ("a DB/backup leak without the KEK yields no usable plaintext") true.
    """

    __tablename__ = "secret_store_keys"

    key_id: Mapped[str] = mapped_column(String, primary_key=True)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    wrap_nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SecretMaterial(Base):
    """AEAD ciphertext of one secret value (12 §3).

    Deliberately a *separate table* from `secret_references`: foundation
    asserts by test that `secret_references` has no column capable of
    holding a value, and that assertion stays true. The AAD binds the
    ciphertext to its own handle, so a ciphertext cannot be swapped between
    handles and still decrypt (12 §3 "a tampered ciphertext must fail").
    """

    __tablename__ = "secret_material"

    secret_ref: Mapped[str] = mapped_column(
        String, ForeignKey("secret_references.secret_ref"), primary_key=True
    )
    key_id: Mapped[str] = mapped_column(
        String, ForeignKey("secret_store_keys.key_id"), nullable=False
    )
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OIDCLoginState(Base):
    """One in-flight OIDC login (03 §2.3 checks 5/6/7).

    Holds the `state`, the `nonce` bound to it, and the PKCE `code_verifier`.
    Single-use (`used_at`) and short-TTL (`expires_at`) — that is what makes
    AUTH-T2 (replaying a used state fails) and the CSRF/replay rows of
    03 §7 hold.
    """

    __tablename__ = "oidc_login_states"

    state: Mapped[str] = mapped_column(String, primary_key=True)
    nonce: Mapped[str] = mapped_column(String, nullable=False)
    code_verifier: Mapped[str] = mapped_column(String, nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # docs/23 §3's App Link handoff: a nonce the *app* generated before opening
    # the browser, echoed back with the bootstrap token so the app accepts only
    # the login it started (login-CSRF). Null for a plain JSON login.
    app_state: Mapped[str | None] = mapped_column(String, nullable=True)
    # OD-DESK-1's loopback handoff: the desktop companion's own nonce (echoed
    # to its loopback listener so it accepts only the login it started), the
    # S256 challenge of the PKCE verifier only the companion holds (the
    # handoff code is useless without it), and the loopback port to return
    # to. All three or none; null for every other login.
    desktop_state: Mapped[str | None] = mapped_column(String, nullable=True)
    desktop_challenge: Mapped[str | None] = mapped_column(String, nullable=True)
    desktop_port: Mapped[int | None] = mapped_column(Integer, nullable=True)


class DesktopHandoff(Base):
    """OD-DESK-1 — the one-time code a desktop login returns to the
    companion's loopback listener, in place of the bootstrap token.

    The code alone is worth nothing: it is redeemed only together with the
    PKCE verifier whose S256 challenge the companion sent when it started the
    login, which never left the companion. Stored as a hash, single-use, short
    TTL; redemption issues a bootstrap token bound to the `desktop` platform,
    so no bearer credential ever appears in a browser URL.
    """

    __tablename__ = "desktop_handoffs"

    code_hash: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    code_challenge: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BootstrapToken(Base):
    """03 §3.2 — short-lived, single-use, register-one-device-only, bound to
    the user who just authenticated. Stored as a hash: the raw value exists
    only in the callback response."""

    __tablename__ = "bootstrap_tokens"

    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # OD-DESK-1: the platform this token may register, when it is bound to
    # one. A token from the desktop handoff registers only a `desktop` device,
    # and a `desktop` device registers only with such a token. Null for the
    # ordinary (phone) login, which cannot register a desktop.
    platform: Mapped[DevicePlatform | None] = mapped_column(
        _sa_enum(DevicePlatform, "bootstrap_platform"), nullable=True
    )


class AccessToken(Base):
    """03 §5.2, resolving OD-AUTH-2 with the doc's `[REC]`: opaque token +
    server lookup, so revocation is immediate rather than bounded by a JWT's
    expiry.

    A separate table rather than columns on `sessions`, so `01` §2.3's
    Session entity keeps exactly the shape `01` defines. `issued_at` doubles
    as the last-re-attestation timestamp for the step-up check (03 §5.5),
    because a token is only ever issued against a freshly verified device
    credential proof.
    """

    __tablename__ = "access_tokens"

    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("sessions.session_id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    device_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("devices.device_id"), nullable=False
    )
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_access_tokens_session_id", "session_id"),)


class DeviceProofNonce(Base):
    """Replay defense for the device-credential proof (03 §4, SESSION-005).

    The device signs a fresh nonce per refresh; a nonce is accepted at most
    once inside the proof's freshness window, so a captured proof cannot be
    replayed.
    """

    __tablename__ = "device_proof_nonces"

    nonce: Mapped[str] = mapped_column(String, primary_key=True)
    device_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("devices.device_id"), nullable=False
    )
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ConfirmationToken(Base):
    """PERM-004 / 05 §4 — a confirmation is a security mechanism bound to one
    exact action, not a reusable "the user said yes" flag.

    `[LOCKED]` by 05 §4/§4.1: no timeout ever auto-approves — expiry here can
    only ever turn into a denial. Single-use is enforced by `used_at` under a
    conditional UPDATE, so two concurrent confirmations cannot both win.
    """

    __tablename__ = "confirmation_tokens"

    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    principal_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.user_id"), nullable=False
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("sessions.session_id"), nullable=True
    )
    task_id: Mapped[str] = mapped_column(String, nullable=False)
    capability: Mapped[str | None] = mapped_column(String, nullable=True)
    operation: Mapped[str] = mapped_column(String, nullable=False)
    resource_type: Mapped[str] = mapped_column(String, nullable=False)
    resource_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    arguments_hash: Mapped[str] = mapped_column(String, nullable=False)
    risk_category: Mapped[RiskCategory] = mapped_column(
        _sa_enum(RiskCategory, "confirmation_risk_category"), nullable=False
    )
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_confirmation_tokens_principal", "principal_user_id", "task_id"),)


class GraphAccessRequest(Base):
    """04 §4.2 / 02 §4 — the pending half of GRAPH-008's request→approval
    flow. `[LOCKED]` (04 §4.2) a request never becomes a membership by
    itself; only an owner's explicit approval creates the GraphMembership."""

    __tablename__ = "graph_access_requests"

    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    graph_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("graphs.graph_id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    message: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.user_id"), nullable=True
    )

    __table_args__ = (
        Index(
            "uq_graph_access_requests_pending",
            "graph_id",
            "user_id",
            unique=True,
            sqlite_where=text("status = 'pending'"),
            postgresql_where=text("status = 'pending'"),
        ),
    )


class IdempotencyKey(Base):
    """Foundation's own addition (not in 01_DATA_MODEL_SCHEMA.md — that doc
    doesn't enumerate protocol-infrastructure tables). Backs the reusable
    idempotency abstraction required by 02_API_PROTOCOL.md §1.4; see
    server/storage/idempotency.py. No endpoint in this branch writes to it
    yet (no state-changing endpoints exist)."""

    __tablename__ = "idempotency_keys"

    idempotency_key: Mapped[str] = mapped_column(String, primary_key=True)
    request_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict] = mapped_column(SAJSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AgentTask(Base):
    """One agent task's **lifecycle** record — `02` §5's `task_id` and
    `AgentResult{status}`. `[PROPOSED]` runtime-branch addition: `01` has no task
    entity (docs/DECISION_REGISTER.md §2).

    What is deliberately **not** here: the working transcript, the model's
    proposals, tool outputs, and the paused action's arguments. Those are
    session-volatile state (MEM-001 — "the moment session state would be written
    to disk/DB, it belongs in Mem0 with a visibility decision"), held in the
    runtime's memory and discarded at task end. A process restart therefore
    fails a paused task closed rather than resuming it from a stored action.

    Owner-scoped: `user_id` is the task's owner, and every read path checks it —
    any of that user's devices may read it (same-user continuity), no other user
    can (it is reported as absent, anti-enumeration).
    """

    __tablename__ = "agent_tasks"

    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    # A present user's task carries the device and session it was started
    # from. docs/29 §15.2 (Phase 5, OD-AF-2): an unattended agent run is a
    # `DelegatedPrincipal`'s task instead — no device, no session, and the
    # standing delegation it runs under. Never both, never neither
    # (`ck_agent_tasks_principal`).
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("devices.device_id"), nullable=True
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("sessions.session_id"), nullable=True
    )
    delegation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("standing_delegations.delegation_id"), nullable=True
    )
    graph_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("graphs.graph_id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String, nullable=False)
    # 18 §3: immutable after creation; the supervisor's mode ceiling reads it.
    mode: Mapped[str] = mapped_column(String, nullable=False, default="execute", server_default="execute")
    failure_code: Mapped[str | None] = mapped_column(String, nullable=True)
    response: Mapped[str | None] = mapped_column(String, nullable=True)
    iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    model_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 18 §7: how many times the supervisor replaced the task's worker.
    worker_switches: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('running','awaiting_confirmation','waiting_for_platform','completed','failed','cancelled')",
            name="ck_agent_tasks_status",
        ),
        CheckConstraint(
            "mode IN ('execute','draft','suggest','observe')", name="ck_agent_tasks_mode"
        ),
        CheckConstraint(
            "(device_id IS NOT NULL AND session_id IS NOT NULL AND delegation_id IS NULL)"
            " OR (device_id IS NULL AND session_id IS NULL AND delegation_id IS NOT NULL)",
            name="ck_agent_tasks_principal",
        ),
        Index("ix_agent_tasks_user_created", "user_id", "created_at"),
    )


class SupervisorLatch(Base):
    """The global emergency latch (18 §5.4) — one row, id 1.

    Persisted so the latch **fails closed across a restart**: an in-memory flag
    would silently clear when the process restarts, i.e. be cleared by
    something other than the operator (18 §5.2). No row means the latch has
    never been set. Only the superuser control path writes it
    (`server/composition/supervisor.py`); the runtime only reads it, through a
    read-only port. `reason` is an identifier, never prose (the audit trail and
    this row carry no free-form text); `changed_by` is the superuser
    credential's non-reversible fingerprint, never the credential.
    """

    __tablename__ = "supervisor_latch"

    latch_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    latched: Mapped[bool] = mapped_column(nullable=False, default=False)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    changed_by: Mapped[str | None] = mapped_column(String, nullable=True)

    __table_args__ = (CheckConstraint("latch_id = 1", name="ck_supervisor_latch_single_row"),)


# ── evaluation (rules evaluator) + the retired Judge's inert tables ─────────
#
# D-JDG-RETIRE: the LLM Judge, its improvement candidates, versioned prompt
# tuning and operator switches were retired. `evaluations` is still written by
# the deterministic RulesEvaluator. `improvement_candidates`, `config_versions`
# and `evaluation_control` are kept **inert** for historical records: no
# server code inserts or updates them, nothing reads them to change behaviour,
# and no route exposes them (tests/evaluation/test_judge_retirement.py checks
# this structurally). The only remaining write is a deletion — an agent's
# historical suggestions go with the agent. Retention and the manual cleanup
# procedure are in docs/RUNNING_EVALUATION.md "Historical Judge records".
# The ORM classes stay so the schema and the models agree (`alembic check`)
# without a destructive migration.


class TaskEvaluation(Base):
    """One evaluation attempt of one task — every outcome recorded.

    Written today by the RulesEvaluator (`recorded` / `unavailable`; `quality`
    is always NULL and the stop columns always false). Historical rows from the
    retired LLM Judge may also carry `malformed` / `over_budget`, a `quality`
    score, a reward and stop flags; they are kept as data.

    A record, never a control: nothing reads it to decide anything. Stored with
    the task's ownership and the most restrictive visibility (owner-private,
    11's triplet); the operator console shows it redacted (28). `findings`
    holds step refs and failure categories — never the trace itself, which is
    not persisted.
    """

    __tablename__ = "evaluations"

    evaluation_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("agent_tasks.task_id"), nullable=False, index=True)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False, index=True)
    graph_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("graphs.graph_id"), nullable=True)
    visibility: Mapped[Visibility] = mapped_column(
        _sa_enum(Visibility, "visibility"), nullable=False, default=Visibility.PRIVATE
    )
    evaluator_id: Mapped[str] = mapped_column(String, nullable=False)
    evaluator_version: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String, nullable=True)
    quality: Mapped[float | None] = mapped_column(Float, nullable=True)
    efficiency: Mapped[float | None] = mapped_column(Float, nullable=True)
    anomaly: Mapped[str] = mapped_column(String, nullable=False, default="none")
    anomaly_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    findings: Mapped[dict | None] = mapped_column(SAJSON, nullable=True)
    stop_requested: Mapped[bool] = mapped_column(nullable=False, default=False)
    stop_honoured: Mapped[bool] = mapped_column(nullable=False, default=False)
    stop_not_honoured_because: Mapped[str | None] = mapped_column(String, nullable=True)
    redactions: Mapped[list | None] = mapped_column(SAJSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class ImprovementCandidateRow(Base):
    """INERT — historical only (D-JDG-RETIRE). The retired Judge's review queue.

    Rows here were written from one user's task trace by an LLM; approving a
    `worker.system_prompt` candidate once put that text into **every** user's
    worker prompt (BR-T2 row 38, docs/OD_A1_BR_T2.md §3e). Nothing writes,
    approves or applies a row any more. `proposed_value` / `expected_effect`
    are user-derived content: treat them as private data (only counts are
    shown in the console). Deleted with their agent; otherwise retained until
    the operator's manual cleanup (docs/RUNNING_EVALUATION.md)."""

    __tablename__ = "improvement_candidates"

    candidate_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    evaluation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("evaluations.evaluation_id"), nullable=False, index=True
    )
    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("agent_tasks.task_id"), nullable=False)
    source_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    evaluator_id: Mapped[str] = mapped_column(String, nullable=False)
    target: Mapped[str] = mapped_column(String, nullable=False)
    subject: Mapped[str | None] = mapped_column(String, nullable=True)
    proposed_value: Mapped[str] = mapped_column(String, nullable=False)
    expected_effect: Mapped[str] = mapped_column(String, nullable=False, default="")
    evidence: Mapped[list] = mapped_column(SAJSON, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String, nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    config_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # docs/29 §18 (Phase 3): for an owner-scoped target (`agent.purpose`), the
    # agent whose run was evaluated — set from the trace, never by the Judge.
    # Such a candidate is reviewed by that agent's owner, never a superuser.
    agent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)


class ConfigVersion(Base):
    """INERT — historical only (D-JDG-RETIRE). The retired Judge's approved
    configuration versions (worker prompt text, tool descriptions, recovery
    thresholds, rubric). **Nothing reads these rows any more**: the worker
    prompt and recovery bounds come from code and the operator's config file
    only. Kept as the audit history of what was once applied."""

    __tablename__ = "config_versions"

    version_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_key: Mapped[str] = mapped_column(String, nullable=False, index=True)
    value: Mapped[str | None] = mapped_column(String, nullable=True)
    action: Mapped[str] = mapped_column(String, nullable=False)  # "approve" | "rollback"
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("improvement_candidates.candidate_id"), nullable=True
    )
    rolled_back_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(String, nullable=False)


class EvaluationControl(Base):
    """INERT — historical only (D-JDG-RETIRE). The retired Judge's operator
    switches (one row, id 1). Nothing reads or writes it; there is no Judge or
    stop request left to switch."""

    __tablename__ = "evaluation_control"

    control_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    judge_enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    stop_requests_enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    changed_by: Mapped[str | None] = mapped_column(String, nullable=True)

    __table_args__ = (CheckConstraint("control_id = 1", name="ck_evaluation_control_single_row"),)


# ── docs/29 — the Agent Factory, Phase 1 (`[PROPOSAL — NOT CANONICAL]`) ────
#
# Three tables, all owner-private and all in the OD-A1 (a) residual class like
# `agent_tasks.response` (docs/29 §22.1). `01` §1.2 has no such entities: they
# are recorded as implemented recommendations pending OD-AF-10
# (docs/DECISION_REGISTER.md §2J), and nothing reaches them unless
# `agents.enabled`.


class AgentDefinitionRow(Base):
    """docs/29 §4.1 — the mutable head of one agent. Every change is a new
    immutable `AgentSpecVersionRow`; this row only says which version is
    current and in what state.

    `owner_user_id` is the principal who approved the creation and `graph_id`
    that principal's active graph at the time — never values from a draft.
    Deleting keeps a tombstone (ids and timestamps only: `name` is cleared and
    every spec version purged, §22.1)."""

    __tablename__ = "agent_definitions"

    agent_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    graph_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("graphs.graph_id"), nullable=True)
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False)
    visibility: Mapped[Visibility] = mapped_column(
        _sa_enum(Visibility, "visibility"), nullable=False, default=Visibility.PRIVATE
    )
    # Provenance, not references: a task or device row outliving (or not) this
    # one changes nothing about the agent.
    created_from_task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    created_by_device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('awaiting_confirmation','active','paused','needs_reapproval','revoked','deleted')",
            name="ck_agent_definitions_status",
        ),
        # v1: every agent is private to its owner (RAUTH-005); graph-shared
        # agents are [FUTURE] (docs/29 §4.1).
        CheckConstraint("visibility = 'private'", name="ck_agent_definitions_private"),
        CheckConstraint("current_version >= 1", name="ck_agent_definitions_version"),
        Index("ix_agent_definitions_owner", "owner_user_id", "status"),
    )


class AgentSpecVersionRow(Base):
    """docs/29 §9.5 — one immutable CompiledAgentSpec, as canonical JSON with
    its hash. Never updated; purged when the agent is deleted."""

    __tablename__ = "agent_spec_versions"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_definitions.agent_id"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    spec_hash: Mapped[str] = mapped_column(String, nullable=False)
    spec_json: Mapped[dict] = mapped_column(SAJSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AgentCompilePreviewRow(Base):
    """docs/29 §9.4 — a compiled spec awaiting the owner's approval. Bound to
    its owner and, when compiled inside a task, to that task; single-use;
    expires after `agents.compile_preview_ttl_minutes`. It is the only
    pre-approval state: no definition row exists until the owner approves
    (so a rejected or expired approval leaves nothing behind)."""

    __tablename__ = "agent_compile_previews"

    compile_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    agent_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    # The version the preview updates (`None` for a new agent): an update
    # compiled against a version that is no longer current is refused.
    base_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spec_hash: Mapped[str] = mapped_column(String, nullable=False)
    spec_json: Mapped[dict] = mapped_column(SAJSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_agent_compile_previews_owner", "owner_user_id"),
        Index("ix_agent_compile_previews_expires_at", "expires_at"),
    )


class StandingDelegationRow(Base):
    """docs/29 §15.3 (Phase 5; OD-AF-2/5/7, register §2K) — the owner's
    step-up-confirmed permission for one agent to run **unattended**, on
    exactly its compiled schedule, within exactly its compiled envelope, under
    explicit budgets, a daily run limit and a mandatory expiry. A ceiling, never
    a grant. Bound to one spec version, hash and envelope hash: any change to
    the spec invalidates it. Kept for audit; it holds no content.

    `created_by_device_id`/`created_by_session_id` are provenance of the grant
    only — never an execution credential (an unattended run has no device and
    no session). `last_occurrence_at` is the last schedule occurrence claimed
    (run or coalesced): the trigger loop claims an occurrence by moving it
    forward, compare-and-set, so concurrent loops never run one twice."""

    __tablename__ = "standing_delegations"

    delegation_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    agent_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("agent_definitions.agent_id"), nullable=False)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    graph_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("graphs.graph_id"), nullable=True)
    spec_version: Mapped[int] = mapped_column(Integer, nullable=False)
    spec_hash: Mapped[str] = mapped_column(String, nullable=False)
    envelope_hash: Mapped[str] = mapped_column(String, nullable=False)
    allowed_trigger_cron: Mapped[str] = mapped_column(String, nullable=False)
    timezone: Mapped[str] = mapped_column(String, nullable=False)
    max_runs_per_day: Mapped[int] = mapped_column(Integer, nullable=False)
    budget_per_run: Mapped[float] = mapped_column(Float, nullable=False)
    budget_per_month: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_with_step_up: Mapped[bool] = mapped_column(nullable=False)
    created_by_device_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_by_session_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_occurrence_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expiry_notice_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('active','revoked','expired','invalidated')",
                        name="ck_standing_delegations_status"),
        CheckConstraint("created_with_step_up", name="ck_standing_delegations_step_up"),
        CheckConstraint("max_runs_per_day >= 1 AND max_runs_per_day <= 24",
                        name="ck_standing_delegations_runs"),
        CheckConstraint("budget_per_run > 0 AND budget_per_month > 0", name="ck_standing_delegations_budget"),
        CheckConstraint("expires_at > created_at", name="ck_standing_delegations_expiry"),
        CheckConstraint("spec_version >= 1", name="ck_standing_delegations_version"),
        # At most one active delegation per agent (docs/29 §15.3).
        Index("uq_standing_delegations_active", "agent_id", unique=True,
              sqlite_where=text("status = 'active'"), postgresql_where=text("status = 'active'")),
        Index("ix_standing_delegations_status", "status"),
        Index("ix_standing_delegations_owner", "owner_user_id"),
    )


class AgentRunRow(Base):
    """docs/29 §22.1 — one run of an agent: which version (and hash) it ran,
    the ordinary task it ran as, and how it ended. A run is always the present
    owner's task: on demand (Phase 2), or tapped from one of the agent's
    reminders on the device that received it (Phase 4, `reminder_tap`)."""

    __tablename__ = "agent_runs"

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    agent_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("agent_definitions.agent_id"), nullable=False)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    spec_hash: Mapped[str] = mapped_column(String, nullable=False)
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_tasks.task_id"), nullable=True, unique=True
    )
    kind: Mapped[str] = mapped_column(String, nullable=False, default="on_demand")
    status: Mapped[str] = mapped_column(String, nullable=False)
    failure_code: Mapped[str | None] = mapped_column(String, nullable=True)
    cost_total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # docs/29 §17.1 (Phase 4): the reminder delivery a `reminder_tap` run was
    # tapped from — unique, so one tap is one run. A reference, not a key.
    reminder_delivery_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    # docs/29 §15.5 (Phase 5): an `unattended` run names the standing
    # delegation it ran under and the schedule occurrence it is — unique
    # together, so one occurrence is at most one run whatever races.
    delegation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("standing_delegations.delegation_id"), nullable=True
    )
    occurrence_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('on_demand','reminder_tap','unattended')", name="ck_agent_runs_kind"),
        CheckConstraint(
            "(kind = 'unattended' AND delegation_id IS NOT NULL AND occurrence_at IS NOT NULL)"
            " OR (kind <> 'unattended' AND delegation_id IS NULL AND occurrence_at IS NULL)",
            name="ck_agent_runs_delegation",
        ),
        Index("uq_agent_runs_reminder_delivery", "reminder_delivery_id", unique=True),
        Index("uq_agent_runs_occurrence", "delegation_id", "occurrence_at", unique=True),
        CheckConstraint(
            "status IN ('queued','running','waiting','completed','failed','cancelled')", name="ck_agent_runs_status"
        ),
        Index("ix_agent_runs_agent_started", "agent_id", "started_at"),
        Index("ix_agent_runs_owner", "owner_user_id"),
    )


class AgentNotebookEntryRow(Base):
    """docs/29 §16.3 — one note in an agent's own notebook: its operational
    state between runs. Owner-private and per agent (the key is the agent's
    plus its own key), bounded in count and size by the service, deleted with
    the agent. It is not memory: nothing here is ever extracted into Mem0."""

    __tablename__ = "agent_notebook_entries"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_definitions.agent_id"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    value: Mapped[str] = mapped_column(String, nullable=False)
    updated_by_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_agent_notebook_entries_owner", "owner_user_id"),)


class AgentRunUsageRow(Base):
    """docs/29 §17 / §22.1 — which usage events an agent run caused. A join
    table, so the locked `usage_events` entity (01) is unchanged: every model
    and tool call of a run is a normal ledger row, and this attributes it."""

    __tablename__ = "agent_run_usage"

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("agent_runs.run_id"), primary_key=True)
    usage_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("usage_events.usage_id"), primary_key=True)

    __table_args__ = (Index("ix_agent_run_usage_usage", "usage_id", unique=True),)


class AgentInboxItemRow(Base):
    """docs/29 §19 — one run's result, delivered to its owner and nobody else.
    Data, never authority: plain text, bounded, not parsed. Deleted by the
    owner or with the agent."""

    __tablename__ = "agent_inbox_items"

    item_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    agent_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("agent_definitions.agent_id"), nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_runs.run_id"), nullable=True, unique=True
    )
    # docs/29 §15 / OD-AF-8 (Phase 5): a `notice` tells the owner about the
    # agent's standing delegation — a closed `notice` code, no run, no body
    # from any agent or model.
    kind: Mapped[str] = mapped_column(String, nullable=False, default="result", server_default="result")
    notice: Mapped[str | None] = mapped_column(String, nullable=True)
    delegation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("standing_delegations.delegation_id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String, nullable=False)
    failure_code: Mapped[str | None] = mapped_column(String, nullable=True)
    body: Mapped[str] = mapped_column(String, nullable=False)
    withheld: Mapped[bool] = mapped_column(nullable=False, default=False)
    truncated: Mapped[bool] = mapped_column(nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('completed','failed','cancelled','notice')", name="ck_agent_inbox_items_status"),
        CheckConstraint(
            "(kind = 'result' AND run_id IS NOT NULL AND notice IS NULL AND status <> 'notice')"
            " OR (kind = 'notice' AND run_id IS NULL AND notice IS NOT NULL AND status = 'notice')",
            name="ck_agent_inbox_items_kind",
        ),
        Index("ix_agent_inbox_items_owner_created", "owner_user_id", "created_at"),
        Index("ix_agent_inbox_items_agent", "agent_id"),
    )


class AgentRunTokenRow(Base):
    """docs/29 §11.3 (Phase 3) — one run token, per run and per gateway
    (`model` or `tool`). Only the SHA-256 of the token is stored; the token
    itself exists once, in the run's context. Bound to the run, the agent and
    the spec hash it was issued for; expires with the run's deadline (+30 s)
    and is revoked when the run stops, is cancelled, the agent is paused,
    changed or deleted. Pruned 24 h after it expires."""

    __tablename__ = "agent_run_tokens"

    token_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("agent_runs.run_id"), nullable=False)
    agent_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("agent_definitions.agent_id"), nullable=False)
    spec_hash: Mapped[str] = mapped_column(String, nullable=False)
    purpose: Mapped[str] = mapped_column(String, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String, nullable=True)

    __table_args__ = (
        CheckConstraint("purpose IN ('model','tool')", name="ck_agent_run_tokens_purpose"),
        Index("ix_agent_run_tokens_run", "run_id"),
        Index("ix_agent_run_tokens_agent", "agent_id"),
        Index("ix_agent_run_tokens_expires_at", "expires_at"),
    )


class AgentGatewayNonceRow(Base):
    """docs/29 §11.3 — the gateway's replay and idempotency ledger: every
    request nonce a token has used, with the digest of what it asked for.
    The same nonce for a different request is a replay; for the same
    request, the stored response is returned and nothing runs twice. The
    response is the bounded, secret-scrubbed observation the caller got —
    owner-private run data, pruned with its token."""

    __tablename__ = "agent_gateway_nonces"

    token_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_run_tokens.token_id"), primary_key=True
    )
    nonce: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    response: Mapped[dict | None] = mapped_column(SAJSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("status IN ('in_progress','done')", name="ck_agent_gateway_nonces_status"),
    )


class IntelligenceProfileRow(Base):
    """docs/30 — one user's named experiment profile. Owned by the
    authenticated user who created it; one private workspace per user, so no
    graph scope (OD-PILOT-2: graph-scoped model configuration is deferred).
    Read by the Workbench and exported to the experiment harness; nothing in
    the production request lifecycle reads it, and selecting anything in it
    grants nothing."""

    __tablename__ = "intelligence_profiles"

    profile_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.user_id"), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("current_version >= 1", name="ck_intelligence_profiles_version"),
        Index("ix_intelligence_profiles_owner", "owner_user_id"),
    )


class IntelligenceProfileVersionRow(Base):
    """docs/30 — one immutable version of a profile: the validated
    `IntelligenceProfileDocument` and its canonical hash. Never updated (an
    attempt raises, see the listener below); a change is a new version, so an
    experiment holding an exported snapshot is never changed under it."""

    __tablename__ = "intelligence_profile_versions"

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("intelligence_profiles.profile_id"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    document: Mapped[dict] = mapped_column(SAJSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_intelligence_profile_versions_version"),
    )


class AutomationInvocationRow(Base):
    """The durable idempotency record of one n8n workflow call (docs/32 §4,
    2026-11-27 hardening). Keyed by a SHA-256 of the authenticated user, the
    task, the workflow and the canonical inputs. Written **before** anything is
    sent, so it survives a restart, eviction and concurrent duplicates:

    `reserved` → `in_progress` (committed just before the POST) → one of
    `completed` (result kept), `failed` (n8n answered with a failure),
    `failed_before_send` (nothing reached n8n — a later attempt may run),
    `outcome_uncertain` (sent, but no usable answer: timeout, connection lost,
    cancelled, crash). A key in any state but `failed_before_send` (or a stale
    `reserved`) is **never executed again** automatically.

    `result_content` is the bounded, untrusted workflow result for a completed
    call (owner-private user data; never an audit field, never a credential).
    `holder` is the current attempt's random fencing token: set on every
    (re-)reservation, and every later write for the key must match it, so an
    attempt whose stale reservation was re-taken cannot move the key or send.
    It is not a credential. Retention: `docs/32_AUTOMATION_N8N.md` §4."""

    __tablename__ = "automation_invocations"

    idempotency_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    workflow_id: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    # NULL only on rows written before the fencing migration; their holders
    # were processes that a restart ended, so no live attempt can match them.
    holder: Mapped[str | None] = mapped_column(String(32), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "state IN ('reserved', 'in_progress', 'completed', 'failed', 'failed_before_send', "
            "'outcome_uncertain')",
            name="ck_automation_invocations_state",
        ),
    )


class ImmutableRowError(Exception):
    """A write tried to change a row the contract says is never updated."""


@event.listens_for(IntelligenceProfileVersionRow, "before_update")
def _refuse_version_update(mapper, connection, target) -> None:  # noqa: ARG001
    raise ImmutableRowError("an intelligence profile version is immutable; save a new version instead")
