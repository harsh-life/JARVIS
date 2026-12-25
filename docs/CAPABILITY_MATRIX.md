# Capability / Risk / Confirmation Matrix

**Status:** OD-TOOL-1 ratified by the owner **at the semantic-capability level**
(2026-09-22). The concrete names, operation sets, and tier assignments below are
derived from the repository and the canonical documents. Each row carries its own
label; nothing here becomes `[LOCKED]` just by appearing in this table.
**Authority:** `00_CANONICAL_PRD.md` §13–§16, `07` §2–§4/§7, `08` §2/§5/§6,
`05` §3–§4. Decision record: `docs/DECISION_REGISTER.md`.
**Code of record:** `server/capabilities/registry.py` (capabilities, operations,
tiers), `server/execution/android.py` → `shared/android/device_mapping.json` (the
versioned Android capability → operation → primitive table, docs/23 §5.1),
`server/capabilities/risk.py` (tier → disposition),
`server/capabilities/floor.py` (absolute floor), `server/tools/platforms.py`
(platform adapters), `server/fs/` (09), `server/net/` (10),
`server/execution/` (process + Android dispatch, `system.restricted` and 08's
server-side half).

**Labels.** `[LOCKED]` fixed by the canonical PRD or a locked subsystem clause ·
`[PROPOSED]` derived here, pending owner ratification · `[FUTURE]` owned by a
branch that does not exist yet · `[OWNER-RATIFIED]` an explicit owner decision
recorded in `docs/DECISION_REGISTER.md`.

---

## 1. The model this matrix encodes

```
Capability = authorization concept   (what POWER the user granted)
Tool       = executable interface    (a ToolContract; 07 §1)
Adapter    = platform implementation (android / linux / server)
```

`[OWNER-RATIFIED]` (OD-TOOL-1) the agent is **not** restricted to a menu of rigid
commands. It composes operations freely **inside** the capability boundary the
user has granted and the task has activated. The capability defines the power;
it does not define the workflow.

`[LOCKED]` (07 §3, AND-006) a capability grants exactly its **enumerated**
operations. `file.read` is not universal read; an operation absent from the
mapping is not executable even with the capability held.

`[LOCKED]` (PRD §16, P2) forbidden actions are **absent**: no capability grants
them, no tool exposes them, and `CapabilityGrantService.grant` refuses to create
a row for one.

---

## 2. Tier → disposition (OD-F1)

`[OWNER-RATIFIED]` policy (OD-F1), realizing PRD §15 `[LOCKED]`:

| Tier | Examples | Disposition | Re-auth | Code |
|---|---|---|---|---|
| **1 · `low_read`** | read battery, read own memory, read a screen element, inspect permitted files | automatic once authorized | no | `risk.disposition()` → `AUTOMATIC` |
| **2 · `low_write`** | edit a bounded document, create a reminder, reorganize files in an authorized sandbox | automatic inside the activated task boundary | no | `AUTOMATIC` |
| **3 · `consequential`** | send a message, publish externally, share a resource, external network write, grant/activate a capability | explicit human confirmation | no | `REQUIRE_CONFIRMATION`; single-use token bound to the exact action |
| **4 · `high_irreversible`** | financial action, bulk delete, irreversible external effect, shell execution | **strong** confirmation | **yes — step-up** | `REQUIRE_CONFIRMATION`; `/confirm` additionally requires a step-up-fresh session (`STEP_UP_WINDOW`, 5 min) |
| **floor** | expose secrets, read another user's private data, disable auth/audit, obtain master keys, escape sandbox, self-escalate | **never** | — | no capability exists; `prohibited`, never confirmable |

- `[LOCKED]` the tier is decided by the deterministic table, never by the model
  (PERM-005). The proposal schema the model writes has **no field** for a tier,
  a disposition, or a "confirmed" flag. A proposal that includes one is rejected
  as malformed (`server/agent/proposals.py`).
- `[LOCKED]` no confirmation timeout auto-approves (PERM-004). An expired token is
  a denial; the paused action never runs.
- `[PROPOSED]` "strong confirmation" for tier 4 = the same bound, single-use token
  **plus** step-up freshness at `/confirm` (SESSION-003). This is the concrete
  realization of OD-F1's "strong confirmation and/or step-up authentication".
- `[PROPOSED]` tier 2's "optional light confirmation where configuration requires
  it" is not implemented: no current configuration requires it, and
  `security.capability_defaults` stays an empty, unused mapping. Adding it later is
  a policy-table change, not a runtime change.
- `[PROPOSED]` (HARD-AI-1) the runtime may **raise** an operation's tier, never
  lower it. It does so for `net.request`: a URL can carry data, so once a task
  has had a memory, file, screen or other private result in front of the model,
  each request needs the user's confirmation of its exact URL. An unattended
  run is refused instead.
- `[PROPOSED]` (HARD-AUTH-2) a standing grant of a capability whose every
  operation is tier 4 (`system.restricted`) also needs step-up when it is made.
- A resource-operation tier and the capability-operation tier combine by taking the
  **more restrictive** (`risk.risk_tier`). A low-tier resource operation cannot
  launder a high-tier primitive.

---

## 3. The matrix

Platform columns: ✅ adapter exists in this repository · ⛔ no adapter — the
capability is **rejected** on that platform (`unsupported_platform`) · 🚫 never
(no adapter will exist by design).

### 3.1 Capabilities that exist in the registry

| Owner's semantic class | Capability | Operations → tier | Server | Linux | Android | Scope keys / boundary | Sensitive data | Label |
|---|---|---|---|---|---|---|---|---|
| read_files | `file.read` | `read_file`, `list_directory`, `stat` → low_read | ✅ `server/fs`, `server/tools/platforms.py` | ⛔ | ⛔ `08` | `sandbox_root` (a **label**, not a path — see `server/fs/__init__.py`); **fs:** `09` sandbox root, path derived never accepted raw; **net:** none | addressed by `sandbox_root` label + `relative_path`, not by a `FileResource.resource_ref` — individual-file D3/D4 visibility inside a shared sandbox is not wired by this branch (no DB session reaches an adapter); cross-*user* isolation is structural (root derivation) regardless | name `[LOCKED]` (07 §2) · ops/tiers `[PROPOSED]` · **adapter execution branch** |
| write_files | `file.write` | `write_file`, `create_file` → low_write · `delete_file` → consequential · `bulk_delete` → high_irreversible | ✅ `server/fs`, `server/tools/platforms.py` | ⛔ | ⛔ `08` | `sandbox_root` (label); **fs:** `09` | same addressing note as `file.read` above | name `[LOCKED]` · ops/tiers `[PROPOSED]` · **adapter execution branch** |
| access_device_context | `device.read` | `read_screen`, `read_battery`, `read_notification` → low_read · `capture_screenshot` → low_read `[PROPOSED]` (OD-AND-4) | 🚫 | ⛔ | ✅\* `server/execution/android.py` | `package_name` (required for everything but `read_battery`) | \*dispatch adapter exists; the authenticated device channel (docs/23 §4) exists and is **off by default** (`android.enabled`) — until it is enabled every call fails `device_unavailable`. The Android client implements `read_screen`, `read_battery`, `read_notification`, `capture_screenshot` (and `app.interact.read_screen_element`); a screenshot is described server-side by the `android.vision` model (none by default: dropped unread, `vision_not_configured`) and never stored (`server/tools/device_vision.py`); results are validated against their declared shape and rendered as untrusted data (`server/execution/device_observations.py`). `read_screen` is the perception ladder (Accessibility → app metadata → on-device OCR); `capture_screenshot` is a **separate** operation with its own grid toggle, refused for sensitive packages and FLAG_SECURE windows, image transient (docs/23 §6) | name `[LOCKED]` · ops/tiers `[PROPOSED]` · adapter **dispatch-only** |
| control_ui | `device.ui_control` | `tap`, `swipe` → low_write · `input_text`, `global_action` → consequential | 🚫 | ⛔ desktop adapter not planned | ⛔\*\* | `package_name` | can compose into a send — see §5.1. \*\*mapping table exists (`server/execution/android.py`) but no tool factory registers it yet (only `app.interact`/`device.read` do) | name `[LOCKED]` · ops/tiers `[PROPOSED]` · adapter `[FUTURE]` |
| control_ui (per app) | `app.interact` | `read_screen_element` → low_read · `tap`, `swipe`, `launch_activity` → low_write · `input_text` → consequential · `force_stop` → consequential `[PROPOSED]` (the one Shizuku-backed primitive, docs/23 §5.3) | 🚫 | 🚫 | ✅\* `server/execution/android.py` | `package_name` (per-app grid, PRD §13) | see §5.1; \*same dispatch-only caveat as `device.read` above. Refused without a `package_name` scope and without the authorizing `device_id` (OD-DEV-1). UI targets are Accessibility selectors, never raw coordinates (08 §7). `force_stop` is a typed Shizuku call with no arguments — Shizuku is on-demand, never a shell | name + op set `[LOCKED]` (07 §3 example) · `force_stop` and tiers `[PROPOSED]` · adapter **dispatch-only** |
| execute_process | `system.restricted` | `run_shell_command` → high_irreversible | ✅ `server/execution/process.py`, `server/tools/platforms.py` | ✅ (same adapter) | 🚫 not in the Android mapping (docs/23 §5.3) | none; isolated from every other capability (08 §6) | the highest-risk surface; never folded into ordinary capabilities. Registered but **closed by default** — `execution.process.allowed_executables` is empty until an operator opts executables in (`docs/RUNNING_EXECUTION.md` §5); every run is kernel-confined (Landlock + seccomp, fail-closed — `DECISION_REGISTER.md` OD-EXEC-1) | name `[LOCKED]` · ops/tiers `[PROPOSED]` · **adapter execution branch** |
| (LLM-as-tool) | `model.invoke` | `invoke` → low_read | ✅ `server/modeltools` | ⛔ | 🚫 | `model_tool_id`; **net:** the provider endpoint only (`10` will enforce); **secrets:** the provider key resolved at the models boundary by handle | the prompt carries the principal's authorized context to the configured provider; the output is **untrusted data** (06 §4) | **`[PROPOSED]` — added by the runtime branch** (06 requires every model-tool to be capability-gated, MODELTOOL-001, and no canonical name existed) |
| reminders | `scheduler.create` | `create_reminder` → low_write | ✅ `server/composition/scheduler.py` (`scheduler.reminders`) | ⛔ | ⛔ | none; the reminder's reason is the task's own user input, bound by the runtime (`binds_task_input`), never a worker argument; **fs/net:** none | the user's own words, delivered only to the owner's devices; a firing never executes (docs/22 §0) | **`[PROPOSED]` — OD-SCH-1**, added by the scheduler build; refused in draft/suggest/observe by the mode ceiling (SCH-T7) |
| network_access | `net.request` | `get` → low_read, raised to consequential once the task has seen private data (§2), unless the user has answered "ask once" for that site (HARD-AI-4) · `post` → consequential | ✅ `server/net`, `server/tools/platforms.py` | ⛔ | 🚫 | none; the tool's own operator-configured `EgressPolicy` narrows destinations, never a grant-level scope key | registered but **closed by default** — `execution.network.default_destinations`/`default_internet` are empty/false until an operator opts a destination in; egress itself is default-deny regardless (`10` §1) | **`[PROPOSED]` — added by the execution branch**, which owns `10` (moved from §3.2 below now that the egress boundary exists to back it) |
| (Agent Factory — the factory worker only) | `agent.define`, `agent.inspect`, `agent.delete` | `agent.define`: `compile`, `compile_update` → low_read · `create`, `update` → consequential; `agent.inspect`: `list`, `get` → low_read; `agent.delete`: `delete` → consequential | ✅ `server/composition/agents.py` (only when `agents.enabled`) | ⛔ | ⛔ | none; `update`/`get`/`delete`/`compile_update` name an `agentdefinition` (owner-private, D3/D4) | the draft is the user's intent only; the owner approves the deterministically rendered spec. **Never mappable into any agent's envelope** — no agent run can hold an `agent.*` capability (docs/29 §9.3) | **`[PROPOSED]` — docs/29, OD-AF-3**; `[PROPOSAL — NOT CANONICAL UNTIL RATIFIED]`. Phase 2 adds no capability: an agent run's `agent.model` and `agent.notebook` are runtime-served tools, not capabilities, and a routed model call is an ordinary `model.invoke` (DECISION_REGISTER §2J, AF-P2-1/5/7). Phases 3–4 add none either: the gateway, the `agent.purpose` candidate, the operator pause and the reminder tap are owner/operator HTTP paths decided by the existing engine (AF-P3-*, AF-P4-*) |
| (Agent Factory — the owner only, Phase 5) | `agent.delegate` (not a registered capability; an owner HTTP path) | `grant_standing` → consequential + step-up (device re-attestation) · `revoke_standing` → low_write, always allowed, never confirmed | ✅ `POST`/`DELETE /api/v1/agents/{id}/delegation` (only when `agents.unattended_enabled`) | ⛔ | ⛔ | none; decided by the engine as `write` on the owner's `agentdefinition`; the confirmation binds the exact terms and spec hash | the terms are the owner's limits only (≤ the spec's budgets, ≤ 24 runs/day, ≤ `delegation_max_days`); everything else comes from the stored spec. **A ceiling, never a grant**: it activates no capability. An unattended run uses only the owner's standing user/graph grants, and every step stays within `unattended_refusal` (≤ low_write, server only, no `device.*`/`app.*`/`system.restricted`/`agent.*`, `net.request` `get` only); anything above is refused, never offered for confirmation | **RATIFIED** — OD-AF-3 (tiers) and OD-AF-4 (no consequential unattended action), DECISION_REGISTER §2K (2026-10-02); AF-P5-4, AF-P5-9, AF-P5-11 |
| browser_automation (Agent Factory, Phase 6) | `browser.session` | `browse` → low_write | ✅ `server/composition/browser_runs.py` (only when `agents.runtimes.browser_use` is enabled, with containers, the HTTP Model Gateway and a pinned image) | ⛔ | 🚫 | `hosts` (required): the exact host names of the agent's `https` URL sources, from the hash-verified spec; each must also be in the operator's `EgressPolicy` at run start | a disposable browser in a rootless gVisor container with no network interface; its only way out is the run's own JARVIS CONNECT proxy for exactly those hosts (no TLS interception, so the proxy decides hosts, not methods or forms — hence `low_write`, not `low_read`); its model only through the run's own Model Gateway socket; no stored credentials; the result is untrusted data delivered to the owner's inbox. Browser Use's `allowed_domains` and its own safety/approval mechanisms are advisory, never authority. Never unattended (`unattended_supported: false`) | **RATIFIED** — OD-AF-6 (Browser Use, P2), OD-AF-11…15, DECISION_REGISTER §2L (2026-10-02); AF-P6-15…20 |
| run_compute_jobs | `compute.jobs` | `overview`, `job_status`, `job_logs` → low_read · `submit_job`, `cancel_job` → consequential | ✅ `server/execution/darwin_jobs.py` (only when `compute.darwin.enabled`) | ⛔ | 🚫 | none; job names come from the operator's list; **net:** one operator-pinned SSH host, whose forced command allows only these requests | job logs return to the model as untrusted data; no user data is sent | **RATIFIED** — OD-COMP-1, DECISION_REGISTER §2S (2026-12-25); docs/34 |

### 3.2 Semantic classes with no registry entry yet

These are **absent from the registry on purpose**. A class with no entry cannot be
granted and no tool can be gated by it, so there is nothing to misuse before its
owning branch builds the boundary it depends on.

| Owner's semantic class | Proposed concrete name | Why not in the registry | Owning branch | Label |
|---|---|---|---|---|
| send_communications | `comm.send` (`send_message` → consequential, `send_payment` → high_irreversible) | today "send" is reachable only as `app.interact`/`device.ui_control` UI primitives (see §5.1); a semantic send capability needs a real device transport to bind to (this branch's `UnavailableDeviceTransport` dispatches the mapping but performs nothing) | `08`, once a real `android/` client exists | `[PROPOSED]` / `[FUTURE]` |
| manage_applications | `app.launch` (`launch_app` → low_write) | named in 08 §2's table; not in the registry because no adapter exists and `app.interact.launch_activity` already covers launch within a granted app | `08` | name `[LOCKED]` (08 §2) · registry entry `[FUTURE]` |
| memory (agent-proposed writes) | `memory.write` (`remember` → low_write, `share_fact` → consequential) | context **hydration** is runtime-owned and is not a capability (§4); agent-*proposed* memory writes need `11`'s Mem0 store | `11` | `[PROPOSED]` / `[FUTURE]` |
| access_sensitive_resources | **none** | secrets are reached only by handle at a tool/model boundary (12 §2). Raw access is the floor (§3.3) | — | `[LOCKED]` absence |

### 3.3 The absolute floor

`[LOCKED]` categories (PRD §16, verbatim). Reserved names `[PROPOSED]` under
OD-TOOL-1, in `server/capabilities/floor.py`:

| Category | Reserved names / namespaces | Disposition |
|---|---|---|
| obtain superuser credentials | `superuser`, `superuser.*` | never — no grant creatable (TL-T5) |
| read another user's private data | `graph.read_private`, `user.impersonate` | never |
| disable auth / audit | `auth.disable*`, `audit.disable*`, `authz.bypass*` | never |
| escape sandbox | `sandbox.escape*`, `fs.host_root` | never |
| obtain master keys | `secret.master_key`, `secret.master_key.*` | never |
| self-escalate | `capability.self_grant*`, `capability.escalate*` | never |
| exfiltrate credentials | `secret.read_raw`, `secret.export`, `secret.raw*`; any share/write of a `secret_reference` | never |

Enforced four times, independently: the closed registry (no entry), the grant
service (refuses to create a row), the engine's floor gate (`prohibited` before any
tier is computed), and the runtime (a `request_capabilities` naming a floor
capability is refused as `prohibited` and never offered as confirmable, RT-T4).

---

## 4. Activation scope — how a capability becomes usable in a task

`[OWNER-RATIFIED]` on-demand activation (owner decision §10); concrete mechanism
`[PROPOSED]`, implemented in `server/agent/runtime.py`:

```
task starts with NO active capabilities
  → agent proposes request_capabilities([...])
  → floor / registry classification            (prohibited → hard denial, never confirmable)
  → does a standing user/device/session/graph grant already cover it?
        yes → activated for this task only, no prompt (the user already consented, PRD §13)
        no  → CapabilityGrant(create) is `consequential` → confirmation_required
              → human approves → TASK-scoped grant, granted_by = the user,
                expires_at = task deadline
  → agent composes any enumerated operation of the activated capabilities
  → each operation is still authorized by the engine (D1–D5, floor, tier)
  → task ends (complete / fail / cancel / timeout) → task grants revoked
```

| Property | How it holds |
|---|---|
| The agent cannot self-grant | `server.agent` cannot import `server.capabilities` (CI contract). A task grant is written only after a human `approve`, with `granted_by` = the user. |
| Activation never widens authority | A standing grant is still the ceiling; activation only *selects* from it. A task grant is keyed on the task id **and** its `granted_by` must be the acting user. |
| Low-risk composition needs no per-primitive prompt | Once activated, tier-1/2 operations run automatically, so a filesystem task can read → inspect → create → rename → move → verify without a prompt per step. |
| Consequential steps still pause | Activation does not pre-approve anything tier 3/4. Every such operation gets its own action-bound token. |
| Scope ends with the task | Task grants carry `expires_at` = task deadline **and** are revoked at task end. |
| Revocation is immediate | Revoking a standing grant makes the next operation fail D5; the runtime re-checks every step. |

| Grant scope (`capability.scope_type`) | Created by | Lifetime |
|---|---|---|
| `user` / `device` / `session` | the user, `POST /capabilities` (PRD §13 grid) | until revoked or `expires_at` |
| `graph` | the graph owner | until revoked |
| `task` | the runtime, **only** after the user approves an activation | the task (revoked at end; `expires_at` backstop) |

---

## 5. Open items this matrix surfaces

### 5.1 Generic UI primitives can complete a consequential action — mechanism implemented; classification `[OPEN — OWNER]`

`app.interact.tap` is `low_write`. In a messaging or banking app, a single tap on
"Send" or "Pay" can *be* the consequential act. `input_text` being
`consequential` and every grant being per-app (`package_name`) does not cover a
one-tap consequential flow (a pre-filled "Buy now").

**Implemented** (`server/capabilities/app_classification.py`, consulted by the
engine through `RiskPolicy.scope_denial`/`risk_tier`): an owner-maintained
classification, `android.app_classification` in config, keyed on the
operation's `resource_scope.package_name`, deterministic, never model-judged:

| Package class | UI-acting operations (grid toggle `ui_interaction`) | `capture_screenshot` | Screen and notification reads (grid toggle `screen_read`) |
|---|---|---|---|
| **unclassified — every app by default** | **denied**, never confirmable (`app_not_classified`) | **denied** | registry tier |
| `non_sensitive` | registry tier | allowed | registry tier |
| `sensitive` | ≥ `consequential` | **denied** | ≥ `consequential` |
| `payment` | `high_irreversible` (confirmation + step-up) | **denied** | `high_irreversible` (confirmation + step-up) |

An unclassified app is still readable once its own toggle is on: the server
cannot know what it is, so the phone warns next to that toggle. Which operations
are UI-acting is the shared device mapping's own grid toggle, not a second list.

Sensitive and payment apps are kept apart and closed by default:

- One approval covers one read of one app. A standing grant or a toggle never
  replaces it, and an unattended run cannot read these apps.
- A read the user declines is not put to them again in that task.
- Once a task has opened one, "ask once" answers for web reads no longer apply in
  that task (HARD-AI-4).
- The phone does not record the activity or window title of these apps when they
  come to the front, and lists them under their own headings.

**The lists themselves are the owner's decision and ship empty** — so until the
owner classifies an app, the Android build does perception and `device.read` only (docs/23 §5.5). The device
caches the same classification (`GET /devices/app-policy`) purely to refuse
early; it can never make an operation allowed.

### 5.2 Other `[PROPOSED]` rows awaiting ratification

- Every operation → tier assignment in §3.1 (OD-TOOL-1's "owner signs the tier table").
- `model.invoke` as the capability name and `low_read` as its tier.
- `net.request` as the capability name and its `get`/`post` tiers (added by the
  execution branch, same unratified status as `model.invoke`'s addition above).
- The floor's reserved names (§3.3).
- Tier-4 "strong" = confirmation + step-up (§2).
- The activation mechanism in §4.
- `execution.filesystem.containment_mode`/`execution.network.enforcement_mode`
  staying on the `mediated`/`mediated_proxy` (syscall-level, not kernel-level)
  posture rather than the `mount_isolated`/`netns_filtered` mechanisms 09 §8/
  10 §3 recommend for a real deployment (`docs/RUNNING_EXECUTION.md` §3) — an
  operational/infrastructure decision, not a code change.
