# JARVIS

**A personal AI assistant you host yourself. The AI can only *suggest* actions. Plain code decides what's allowed, and you approve anything risky.**

```text
the model PROPOSES  →  code AUTHORIZES  →  tools EXECUTE  →  you CONFIRM (when it's risky)
```

> [!WARNING]
> **Pre-release. Use test or throwaway data only.** It isn't cleared for real personal data yet. See [Limitations](#limitations).

---

## Contents

- [Why JARVIS?](#why-jarvis)
- [What you can do with it](#what-you-can-do-with-it)
- [How it works](#how-it-works)
- [What's ready and what isn't](#whats-ready-and-what-isnt)
- [Where it runs](#where-it-runs)
- [Quick start](#quick-start)
- [Run your first task](#run-your-first-task)
- [The Workbench (web page)](#the-workbench-web-page)
- [Desktop companion](#desktop-companion)
- [Android app](#android-app)
- [Configuration cheat sheet](#configuration-cheat-sheet)
- [Project map](#project-map)
- [For developers](#for-developers)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)
- [Learn more](#learn-more)

---

## Why JARVIS?

Most AI assistants let the model act directly. If the model gets something wrong, or a web page or document tricks it (**prompt injection**: hidden text that hijacks the model's instructions), that mistake becomes a real action on your phone, files or accounts.

JARVIS separates **thinking** from **doing**:

| Who | Their job | Can it be tricked? |
|---|---|---|
| The model (AI) | Reads your request and suggests steps | Yes, so it gets no power |
| The server's rule engine | Checks each step against who you are, what you allowed and a fixed risk table | No. It's ordinary code, not AI |
| Tools | Do the work inside a locked-down sandbox | They only run steps that were already approved |
| You | Approve anything consequential on a confirmation card | — |

**You might want this if you:**

- want an assistant that can touch your phone or files, but don't want to trust an AI with that power,
- want your data on **your own server**, not a vendor's,
- want to choose your own model: a free local one, or a hosted one with your own API key,
- are building or researching **safe AI agents** and want a working reference design.

---

## What you can do with it

Practical examples of what works today:

- **Ask it to do a task.** "Read my notes file and summarise it." The model proposes reading the file, the server checks you allowed file reads, the sandboxed tool reads it, and you get the summary.
- **Approve risky steps from your phone.** If a step would write, delete or send something, the task pauses. Your Android app shows a card with the **exact** action (tool, file, arguments). Nothing happens until you tap Approve.
- **Set reminders.** A reminder only delivers a message to your devices. It never runs anything by itself.
- **Pick your model.** Choose from the list your server's operator approved, in the Workbench web page.
- **Watch it work.** A small pixel-art JARVIS on your desktop shows what it's busy with. It can only watch; it can't approve or run anything.
- **Try out AI setups safely.** Build and version "experiment profiles" and test them in an isolated harness that never touches production.

---

## How it works

```text
 ┌──────────┐   task    ┌──────────────────────────── JARVIS server ────────────────────────────┐
 │  Phone / │ ────────▶ │  1. Model proposes a step   (Ollama locally, or a hosted model)        │
 │  API     │           │  2. Rule engine checks it   (who you are, what you granted, risk tier) │
 │          │ ◀──────── │  3. Risky?  → pause, send a confirmation card to you                   │
 │          │  approve  │  4. Tool runs in a sandbox  (locked files, blocked network by default) │
 │          │ ────────▶ │  5. Result goes back to the model → next step, or the final answer     │
 └──────────┘           └────────────────────────────────────────────────────────────────────────┘
```

The main ideas, briefly:

- **Agent loop.** The repeat cycle above: propose → check → (confirm) → run → observe. It has **hard limits** on steps, model calls, time and money, so a task can't run forever or overspend.
- **Capabilities and risk tiers.** Every action belongs to a named capability (like `file.read` or `net.request`) and a risk tier: `low_read`, `low_write`, `consequential` or `high_irreversible`. The tier decides whether you need to confirm.
- **Least privilege per task.** A task starts with **no** permissions. It asks for what it needs, and a one-off grant ends when the task ends.
- **Step-up.** For `high_irreversible` actions, your sign-in must be fresh. An old token isn't enough.
- **Sandbox.** File access is pinned to allowed folders (no path tricks or symlink escapes). Outgoing network is **default-deny** (blocked unless allowed). Commands run as a plain argument list (`argv`), never through a shell.
- **Sign-in.** Google sign-in (**OIDC**). Each device then gets its own key (**Ed25519**). Access tokens expire after 15 minutes and can be revoked at any time.
- **Secrets.** API keys go into a **SecretStore**, encrypted with **AES-256-GCM** under a master key (the **KEK**, key-encryption key) that you keep outside the database. The model never sees a key.
- **Enforced boundaries.** The code is split into modules, and a CI check (**import-linter**) fails the build if, say, the AI loop tries to import the secrets or permissions code directly.

Want the full story? Read [How JARVIS works](docs/HOW_JARVIS_WORKS.md) and [Architecture](docs/ARCHITECTURE.md).

---

## What's ready and what isn't

| Status | Features |
|---|---|
| ✅ **Working** (covered by automated tests) | Agent loop with confirmations · Google sign-in and per-device keys · pick your own model · sandboxed files, network and processes · reminders · Android client · desktop companion · Workbench web page |
| 🔧 **Built, off by default** (turn on in `config.yaml`) | Long-term memory (**Mem0**) and a Git-backed Knowledge Vault · Agent Factory (your own private agents, including a sandboxed browser agent) · rule-based task scoring (`RulesEvaluator`, no AI involved) · Android device channel and push wake · desktop companion sign-in · server-side voice · read-only operator console |
| 🧪 **Experimental** | The experiment harness in [`experiments/`](experiments/). Production code never imports it. |
| ❌ **Not built** | Browser sign-in · browser chat page · account deletion · Darwin · a real `IntelligenceProvider` · Letta / LangGraph / MCP integrations |

Not on this list? Assume it doesn't exist. [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) has the details.

> "Working" means the automated suite passes. The Google sign-in step and the Android app on a real phone haven't been verified end to end for this release yet.

---

## Where it runs

| Your machine | Use it for | Notes |
|---|---|---|
| **Linux** | **Hosting the server** (the main target) | All security features work |
| macOS | Development and testing | Process sandboxing needs Linux, so those actions **refuse** instead of running unprotected |
| Windows | Development, desktop companion, web client | Not a server host: sandboxed actions are refused |

Rule of thumb: if a safety feature is missing on your OS, JARVIS **refuses** the action instead of running it with weaker protection. Details are in [docs/PLATFORM_SUPPORT.md](docs/PLATFORM_SUPPORT.md).

---

## Quick start

**You need:** Python 3.11+, git, a Google OIDC client ([setup guide](docs/GOOGLE_OIDC_SETUP.md)), and [Ollama](https://ollama.com) if you want to run tasks. The Workbench page doesn't need a model.

### 1. Install

```bash
git clone https://github.com/harsh-life/JARVIS.git
cd JARVIS
uv venv .venv && source .venv/bin/activate     # or: python -m venv .venv
uv pip install -e ".[dev]"                     # add ",memory" for long-term memory
ollama pull qwen2.5:3b-instruct                # the default local model
```

### 2. Configure

```bash
cp config.example.yaml config.yaml             # git-ignored, never commit it
```

Open `config.yaml` and set `security.oidc.client_id` to your Google client id. To use the Workbench page, also add:

```yaml
workbench:
  enabled: true
```

> **Secrets are never typed into the config.** Write a reference like `env:MY_API_KEY` instead. A real-looking secret in the file **stops the server from starting**, on purpose.

### 3. Create the database and master key

```bash
export HYPERMIND_DATABASE_URL="sqlite+aiosqlite:///./data/hypermind.db"
mkdir -p data && alembic upgrade head          # creates the tables

export HYPERMIND_KEK="$(python3 -m server.secrets.kek)"   # a harmless RuntimeWarning may print
echo "$HYPERMIND_KEK"                          # SAVE THIS somewhere safe, outside the repo
```

The **KEK** locks every stored secret. **If you lose it, those secrets are gone.** Export both variables again in every new terminal.

<details>
<summary><b>First run only:</b> set up the SecretStore (safe to re-run)</summary>

```bash
python3 - <<'PY'
import asyncio
from server.config import load_config
from server.gateway.security import build_security_core, unlock_secret_store
from server.storage import SQLAlchemyStorageBackend

async def main():
    config = load_config()
    storage = SQLAlchemyStorageBackend(config.database_url)
    core = build_security_core(config)
    await unlock_secret_store(core, storage, bootstrap=True)
    await storage.dispose()
    print("SecretStore bootstrapped")

asyncio.run(main())
PY
```

</details>

### 4. Start the server

```bash
uvicorn server.composition.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, check it's healthy:

```bash
curl http://127.0.0.1:8000/api/v1/ready
# {"ready":true,"database":true,"migrations":true,"secrets":true}
```

### 5. Get an access token

There's no browser login yet, so you sign in once with Google, register a device, then swap the device's signed proof for a short-lived token. It's a developer flow, not a consumer login.

First, add `http://127.0.0.1:8000/api/v1/auth/oidc/callback` as an authorized redirect URI on your Google client. A "Web application" client also needs its secret, set by reference in `security.oidc.client_secret_ref` ([guide](docs/GOOGLE_OIDC_SETUP.md)).

```bash
BASE=http://127.0.0.1:8000/api/v1

# a) Sign in: open the "redirect_url" from this in a browser.
curl -s $BASE/auth/oidc/start
#    The callback page shows {"bootstrap_token": "..."}. It's valid for 10 minutes.

# b) Register a device. The credential is shown ONCE, so keep it private.
#    ("android" is the only accepted platform, so this is a stand-in device.)
curl -s -X POST $BASE/devices -H "Authorization: Bearer <bootstrap_token>" \
     -H 'Content-Type: application/json' -d '{"platform":"android"}'
export DEVICE_ID=<device_id>  DEVICE_CREDENTIAL=<device_credential>

# c) Swap a signed proof for an access token (run from the repo root, venv active).
PROOF=$(python3 -c "import os,uuid; from server.auth.device import build_device_proof as p; print(p(device_id=uuid.UUID(os.environ['DEVICE_ID']), device_credential=os.environ['DEVICE_CREDENTIAL']))")
curl -s -X POST $BASE/sessions/token -H 'Content-Type: application/json' \
     -d "{\"device_credential\": \"$PROOF\"}"
```

The response has an `access_token`. It lasts **15 minutes**. Repeat step (c) for a fresh one.

---

## Run your first task

With the server running, a model pulled and a token in hand:

```bash
export TOKEN=<access_token>

curl -s -X POST $BASE/agent/tasks \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H 'Content-Type: application/json' \
  -d '{"input": "What tools can you use right now?"}'
```

What can come back:

| Response | Meaning | What to do |
|---|---|---|
| `200` + result | Done | Read the answer |
| `403 confirmation_required` | Paused on a risky step. `error.details` holds the `task_id`, a `confirmation_token` and the exact pending action | Review it, then approve or reject (below) |
| `429 rate_limited` | Too many requests or tasks | Wait and retry |
| `503 dependency_unavailable` | The model (or a device) isn't reachable | Check that Ollama is running |

To approve a paused step:

```bash
curl -s -X POST $BASE/agent/tasks/<task_id>/confirm \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"confirmation_token": "<token>", "approve": true}'      # "approve": false to reject
```

Other useful calls: `GET /agent/tasks/<id>` (status), `POST /agent/tasks/<id>/cancel`, `GET /config/tools` (what the agent may use, and at which risk tier).

> **Why the `Idempotency-Key`?** If your request is retried (a flaky network, say), the server returns the first result instead of running the task twice.

More detail is in [docs/RUNNING_RUNTIME.md](docs/RUNNING_RUNTIME.md).

---

## The Workbench (web page)

Open <http://127.0.0.1:8000/ui/> and paste your access token. The token stays in memory only, so reloading the page signs you out.

The Workbench is a **settings page**. It never runs a model, a tool or a permission. Only one thing in it changes real behaviour: your model choice.

| Tab | What it's for |
|---|---|
| **Central intelligence** | Pick the model your tasks use, from the operator's approved list. Paid models need your own API key (stored write-only). *Return to server default* undoes the choice. |
| **Orchestration** | Read-only list of the planning backends the operator offers. Anything not wired up is marked **Not integrated**. |
| **Specialists** | The helper roles (Research, Assessment, Planning). A specialist sees only the evidence it's given: no memory, no tools. |
| **Experiment profiles** | Build a test setup (model, backend, specialists, limits). **Validate** checks it without saving, **Create** saves v1, and later edits save as v2, v3… Old versions never change. |

**Try a profile in the harness.** Click **Export snapshot**, then:

```bash
python -m experiments run central --snapshot path/to/profile-<id>-v1.json
```

Without `--live`, this uses **scripted stand-ins, not real models**. It checks the plumbing and reports `"mode": "scripted"`. Results go to `experiments/results/` (git-ignored). See [docs/31](docs/31_INTELLIGENCE_EXPERIMENTS.md) for `--live` runs and the other experiments.

<details>
<summary><b>Screenshots</b></summary>

From a local instance. Sign-in used a stand-in identity provider instead of Google; the page and API are the real ones.

**Connect:** ![Connect panel](docs/images/workbench/workbench-connect.png)

**Central intelligence:** ![Central intelligence tab](docs/images/workbench/workbench-central.png)

**Orchestration:** ![Orchestration tab](docs/images/workbench/workbench-orchestration.png)

**Specialists:** ![Specialists tab](docs/images/workbench/workbench-specialists.png)

**Experiment profile:** ![Experiment profile](docs/images/workbench/workbench-profile.png)

</details>

---

## Desktop companion

A small pixel-art JARVIS for Linux, macOS and Windows that shows what JARVIS is doing. It's built with **Tauri** (a lightweight desktop-app framework). It has **read-only** access: it can never approve, confirm or run anything.

1. On the server, set `desktop: {enabled: true}` in `config.yaml` and restart.
2. Install it from a GitHub Release: `.dmg` (macOS), `.msi` (Windows), `.deb` or AppImage (Linux). The builds are **unsigned** for now, so your OS will ask you to confirm. On Linux you also need WebKitGTK 4.1, a keyring (GNOME Keyring or KDE Wallet) and AppIndicator for the tray icon.
3. Right-click the character, open **Settings…**, enter your server address (`https://…`), then choose **Sign in with the browser**.
4. It shows up in your device list as `desktop`. You can revoke it there at any time.

**Build it yourself** (needs Rust, Node 22+ and your OS's WebView):

```bash
cd desktop && npm ci && npx tauri build
```

More in [docs/CHARACTER_DESKTOP_PROPOSAL.md](docs/CHARACTER_DESKTOP_PROPOSAL.md).

---

## Android app

The Kotlin app in [`android/`](android/) is where you submit tasks, see confirmation cards and run on-device actions. Its wire format comes from a shared contract module (`:contract`), so the phone and server can't drift apart.

```bash
cd android
./gradlew --no-daemon :app:assembleDebug                         # build the app
./gradlew --no-daemon :contract:test :app:testDebugUnitTest      # run its tests
```

More in [docs/23_ANDROID_CLIENT_PERCEPTION.md](docs/23_ANDROID_CLIENT_PERCEPTION.md).

---

## Configuration cheat sheet

Everything lives in `config.yaml`. These are the switches you'll touch most:

| Setting | Default | What it does |
|---|---|---|
| `agent.provider` / `agent.model` | `ollama` / `qwen2.5:3b-instruct` | The default model. A paid provider **must** declare pricing, or startup fails (unpriced calls can't be budgeted). |
| `agent.bounds.*` | 12 steps, 16 model calls, 120 s, budget `0.0` | Hard limits per task. A budget of `0.0` blocks paid calls until you raise it. |
| `security.oidc.client_id` | — | Your Google sign-in client. |
| `security.oidc.allowed_emails` / `allowed_domains` | open on localhost | **Required** once the server is reachable from other machines. |
| `workbench.enabled` | off | The `/ui` settings page's API. |
| `desktop.enabled` | off | Desktop companion sign-in. |
| `memory.enabled` / `vault.enabled` | off | Long-term memory and the Knowledge Vault. |
| `scheduler.enabled` | **on** | Reminders. |
| `evaluation.enabled` | off | Rule-based task scoring (informational only). |

All values support `env:NAME` references for secrets. See [config.example.yaml](config.example.yaml) for every option with comments, and [config.pilot.example.yaml](config.pilot.example.yaml) for a production-style setup.

---

## Project map

Where things live, so you know where to look:

```text
JARVIS/
├── server/              The Python (FastAPI) server, one folder per job:
│   ├── composition/       app entry point (main.py) that wires everything together
│   ├── gateway/           HTTP API routes (/api/v1/...)
│   ├── auth/              Google sign-in, device keys, tokens, step-up
│   ├── graph/ + capabilities/   the rule engine: who may do what, at which risk tier
│   ├── secrets/           SecretStore (encrypted API keys)
│   ├── agent/             the propose → check → confirm → run loop
│   ├── models/            model adapters (Ollama, OpenAI-compatible)
│   ├── tools/             the tool list, checked against the capability list
│   ├── execution/ fs/ net/   the sandbox: processes, files, network
│   ├── memory/ vault/     long-term memory and Knowledge Vault (off by default)
│   ├── scheduler/         reminders
│   ├── voice/             speech-to-text and text-to-speech
│   ├── agents/            Agent Factory (off by default)
│   ├── evaluation/        RulesEvaluator: rule-based scoring, no AI
│   └── dashboard/         read-only operator views
├── shared/              Data schemas shared by the server and the Android app
├── android/             Kotlin Android app (+ :contract wire module)
├── desktop/             Tauri desktop companion
├── web/                 The Workbench page served at /ui
├── experiments/         Isolated experiment harness (never used by production)
├── runtime/             Container image for the sandboxed browser agent
├── deploy/              systemd, Caddy, Cloudflare tunnel, backup, key rotation
├── tests/               Test suites, one folder per subsystem
├── docs/                Guides, architecture, decisions
└── config.example.yaml  Start here for configuration
```

**Following a request through the code:** `gateway/routers/agent.py` (HTTP) → `agent/` (loop) → `graph/` + `capabilities/` (allowed?) → `tools/` → `execution/` / `fs/` / `net/` (sandboxed run).

---

## For developers

```bash
python -m pytest tests/ -q --ignore=tests/memory        # main test suite
python -m pytest tests/runtime -q                       # one subsystem
lint-imports --config pyproject.toml                    # module-boundary check (its own CI job)
alembic upgrade head && alembic downgrade base && alembic upgrade head && alembic check   # migrations both ways
```

- **CI needs no secrets.** Tests make their own throwaway config and keys, and run on both SQLite and PostgreSQL.
- **Before adding an import between server packages**, run `lint-imports`. The rules in `pyproject.toml` explain *why* each boundary exists.
- **SQLite** is fine for development. Real deployments use **PostgreSQL** with a single server process.
- More commands and the full architecture are in [CLAUDE.md](CLAUDE.md).

**Deploying for real:** single-host pilot with systemd, PostgreSQL, and Caddy or a Cloudflare tunnel. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

---

## Troubleshooting

| Problem | Likely cause and fix |
|---|---|
| Server won't start: "literal secret" | You pasted a real key into `config.yaml`. Use `env:NAME` and export the variable. |
| Server won't start on a public address | Set `security.oidc.allowed_emails` / `allowed_domains`, or deliberately set `allow_open_registration: true`. |
| `/ready` shows `"secrets": false` | `HYPERMIND_KEK` isn't exported in this terminal, or the SecretStore bootstrap wasn't run. |
| Workbench API returns `503` | Add `workbench: {enabled: true}` to `config.yaml` and restart. |
| `401` after a while | Access tokens last 15 minutes. Get a new one with step (c). |
| `401 step_up_required` | A `high_irreversible` action needs a fresh token. Re-issue it, then confirm again. |
| `503 dependency_unavailable` on tasks | Ollama isn't running, or the model isn't pulled. |
| Sandboxed action refused on macOS or Windows | Expected. Those protections need Linux, so JARVIS refuses instead of running unprotected. |

---

## Limitations

- **Not cleared for real data.** Some release checks haven't run yet (the Android app on a real phone, a real-integration smoke test, some owner decisions). All users share one server process: that keeps their data apart logically, but isn't a defence against code running inside the app. See [docs/RELEASE_VALIDATION.md](docs/RELEASE_VALIDATION.md) and [docs/OD_A1_BR_T2.md](docs/OD_A1_BR_T2.md).
- **Only secrets are encrypted at rest.** The database, memory, its search index, task responses and backups are not. See [docs/DATA_AT_REST.md](docs/DATA_AT_REST.md).
- **Sign-in is Google only.** There's no browser login or chat page. Devices are `android`, plus the view-only `desktop` companion.
- **The Workbench is operator-controlled.** You can't add an arbitrary model or endpoint, and experiment-only models can't become your production model.
- **Experiment profiles do nothing in production.** Offline harness runs are scripted, not real model output.
- **Desktop builds are unsigned.** macOS Gatekeeper and Windows SmartScreen will warn. On Wayland the companion can't stay on top or remember its position.
- **The n8n automation target is a proposal**, off by default, local-only and limited to test workflows. See [docs/32_AUTOMATION_N8N.md](docs/32_AUTOMATION_N8N.md).
- **The browser agent's network filter controls hosts and addresses**, not what happens inside an encrypted (TLS) connection. See [docs/ADR_EGRESS_TLS_ORIGIN.md](docs/ADR_EGRESS_TLS_ORIGIN.md).

---

## Learn more

| Topic | Doc |
|---|---|
| The big picture, as a story | [How JARVIS works](docs/HOW_JARVIS_WORKS.md) |
| Trust boundaries, modules, diagrams | [Architecture](docs/ARCHITECTURE.md) |
| What's built and what isn't | [Project status](docs/PROJECT_STATUS.md) |
| OS support and refusals | [Platform support](docs/PLATFORM_SUPPORT.md) |
| Running each part | [foundation](docs/RUNNING_FOUNDATION.md) · [security core](docs/RUNNING_SECURITY_CORE.md) · [runtime](docs/RUNNING_RUNTIME.md) · [execution](docs/RUNNING_EXECUTION.md) · [memory](docs/RUNNING_MEMORY.md) · [scheduler](docs/RUNNING_SCHEDULER.md) · [voice](docs/RUNNING_VOICE.md) · [console](docs/RUNNING_CONSOLE.md) |
| Workbench and experiments | [Workbench](docs/30_INTELLIGENCE_WORKBENCH.md) · [Experiment harness](docs/31_INTELLIGENCE_EXPERIMENTS.md) |
| Deploying a pilot | [Deployment](docs/DEPLOYMENT.md) |
| Security rules and decisions | [Capability matrix](docs/CAPABILITY_MATRIX.md) · [Decision register](docs/DECISION_REGISTER.md) |
| Clients | [Android](docs/23_ANDROID_CLIENT_PERCEPTION.md) · [Desktop companion](docs/CHARACTER_DESKTOP_PROPOSAL.md) |
| Developer commands | [CLAUDE.md](CLAUDE.md) |
| Full product spec | [Canonical PRD](Working%20Markdown/00_CANONICAL_PRD.md) |
