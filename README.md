<p align="center">
  <img src="docs/images/desktop/idle.gif" alt="The JARVIS desktop character in its seven expressions" width="720">
</p>

<h1 align="center">JARVIS</h1>

<p align="center">
  <b>A personal AI assistant you host yourself.</b><br>
  The AI can only <i>suggest</i> actions. Plain code decides what's allowed, and you approve anything risky.
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#what-makes-it-special">What makes it special</a> ·
  <a href="#the-workbench-web-app">Workbench</a> ·
  <a href="#the-desktop-character">Desktop character</a> ·
  <a href="#under-the-hood">Under the hood</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

> [!WARNING]
> **Pre-release. Use test or throwaway data only.** It isn't cleared for real personal data yet. See [Limitations](#limitations).

---

## Contents

- [Why JARVIS?](#why-jarvis)
- [What makes it special](#what-makes-it-special)
- [How it works](#how-it-works)
- [What's ready and what isn't](#whats-ready-and-what-isnt)
- [Where it runs](#where-it-runs)
- [Quick start](#quick-start) (with a setup map)
- [Run your first task](#run-your-first-task)
- [The Workbench (web app)](#the-workbench-web-app)
- [The desktop character](#the-desktop-character)
- [Android app](#android-app)
- [Configuration cheat sheet](#configuration-cheat-sheet)
- [Under the hood](#under-the-hood) (small code tours)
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

## What makes it special

<table>
<tr>
<td width="50%" valign="top">

### 🛡️ The AI never holds the keys
The model only **proposes**. A deterministic rule engine says yes or no, and risky steps wait for **your** tap. A CI check makes sure the AI code physically **can't import** the secrets or permissions code.

</td>
<td width="50%" valign="top">

### 🧾 You see exactly what you approve
<img src="docs/images/android/approval-card-closeup.png" alt="Approval card on the Android app showing the exact workflow and inputs" width="100%">

A confirmation card shows the real tool, operation and arguments, not a vague "JARVIS wants to do something". The approval token works **once**, for **that** action only.

</td>
</tr>
<tr>
<td valign="top">

### ⚙️ Pick your own brain, safely
<img src="docs/images/workbench/workbench-central.png" alt="Workbench: choosing the production model" width="100%">

The **Workbench** web app lets you switch models from an operator-approved list. Your API key is stored write-only and never reaches a prompt.

</td>
<td valign="top">

### 🧸 A desktop friend that can only watch
<img src="docs/images/desktop/ci-windows-msi-on-top.png" alt="The character floating above a Windows console" width="100%">

A pixel-art character sits on your desktop and shows how JARVIS is doing. It has a **read-only** token, so it can never approve or run anything.

</td>
</tr>
<tr>
<td valign="top">

### 🔒 Fails closed, not open
If your OS lacks a safety feature (say, Linux-only process isolation on a Mac), the action is **refused**, never run with weaker protection.

</td>
<td valign="top">

### 🏠 Yours, end to end
Self-hosted. Free local model by default (**Ollama**). Secrets encrypted with a master key you keep. CI needs **no secrets at all** to test it.

</td>
</tr>
</table>

---

## How it works

Every task follows the same loop. The model suggests, code decides, and you're asked only when it matters:

```mermaid
sequenceDiagram
    autonumber
    actor You as You (phone / API)
    participant S as JARVIS server
    participant M as Model (Ollama or hosted)
    participant R as Rule engine
    participant T as Sandboxed tool

    You->>S: "Delete old.txt from my notes"
    S->>M: task + available tools
    M-->>S: proposal: files.write → delete_file(old.txt)
    S->>R: allowed? (who, what you granted, risk tier)
    R-->>S: consequential → needs confirmation
    S-->>You: confirmation card (exact action)
    You->>S: Approve ✅
    S->>T: run in sandbox
    T-->>S: done
    S->>M: result
    M-->>S: final answer
    S-->>You: "Deleted notes/old.txt"
```

The main ideas, briefly:

- **Agent loop.** Propose → check → (confirm) → run → observe, with **hard limits** on steps, model calls, time and money.
- **Capabilities and risk tiers.** Every action belongs to a capability (like `file.read`) and a tier: `low_read`, `low_write`, `consequential` or `high_irreversible`. The tier decides whether you're asked.
- **Least privilege per task.** A task starts with **no** permissions, and a one-off grant ends when the task ends.
- **Step-up.** `high_irreversible` actions need a fresh sign-in, so an old token isn't enough.
- **Sandbox.** Files are pinned to allowed folders (no symlink escapes). Network is **default-deny** (blocked unless allowed). Commands run as a plain argument list (`argv`), never through a shell.
- **Sign-in.** Google (**OIDC**), then a per-device key (**Ed25519**). Access tokens last 15 minutes and can be revoked.
- **Secrets.** Encrypted with **AES-256-GCM** under a master key (the **KEK**, key-encryption key) that lives outside the database.

---

## What's ready and what isn't

| Status | Features |
|---|---|
| ✅ **Working** (covered by automated tests) | Agent loop with confirmations · Google sign-in and per-device keys · pick your own model · sandboxed files, network and processes · reminders · Android client · desktop character · Workbench web app |
| 🔧 **Built, off by default** (turn on in `config.yaml`) | Long-term memory (**Mem0**) and a Git-backed Knowledge Vault · Agent Factory (your own private agents, including a sandboxed browser agent) · rule-based task scoring (`RulesEvaluator`, no AI involved) · Android device channel and push wake · desktop character sign-in · server-side voice · read-only operator console |
| 🧪 **Experimental** | The experiment harness in [`experiments/`](experiments/). Production code never imports it. |
| ❌ **Not built** | Browser sign-in · browser chat page · account deletion · Darwin · a real `IntelligenceProvider` · Letta / LangGraph / MCP integrations |

Not on this list? Assume it doesn't exist. [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) has the details.

> "Working" means the automated suite passes. The Google sign-in step and the Android app on a real phone haven't been verified end to end for this release yet.

---

## Where it runs

| Your machine | Use it for | Notes |
|---|---|---|
| 🐧 **Linux** | **Hosting the server** (the main target) | All security features work |
| 🍎 macOS | Development and testing | Process sandboxing needs Linux, so those actions **refuse** |
| 🪟 Windows | Development, desktop character, web client | Not a server host: sandboxed actions are refused |

Details are in [docs/PLATFORM_SUPPORT.md](docs/PLATFORM_SUPPORT.md).

---

## Quick start

**You need:** Python 3.11+, git, a Google OIDC client ([setup guide](docs/GOOGLE_OIDC_SETUP.md)), and [Ollama](https://ollama.com) if you want to run tasks. The Workbench doesn't need a model.

### Setup map

```mermaid
flowchart LR
    A["1 · Install<br/>clone + uv pip install"] --> B["2 · Configure<br/>config.yaml + Google client id"]
    B --> C["3 · Database + KEK<br/>alembic upgrade · save the key!"]
    C --> D["4 · Start server<br/>uvicorn · check /ready"]
    D --> E["5 · Get a token<br/>Google → device → token"]
    E --> F["🎉 Use it<br/>tasks · Workbench · desktop"]
```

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

Open `config.yaml` and change two things:

```yaml
security:
  oidc:
    client_id: "1234567890-abc.apps.googleusercontent.com"   # ← your Google client id
    # client_secret_ref: "env:JARVIS_GOOGLE_CLIENT_SECRET"   # ← only for a "Web application" client

workbench:            # ← add this block to turn the Workbench API on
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
# {"ready":true,"database":true,"migrations":true,"secrets":true}   ← all four should be true
```

### 5. Get an access token

There's no browser login yet, so you sign in once with Google, register a device, then swap that device's signed proof for a short-lived token:

```mermaid
sequenceDiagram
    actor You
    participant G as Google
    participant S as JARVIS server

    You->>S: a) GET /auth/oidc/start
    S-->>You: redirect_url
    You->>G: sign in (browser)
    G-->>S: callback
    S-->>You: bootstrap_token (10 min)
    You->>S: b) POST /devices (with bootstrap_token)
    S-->>You: device_id + device_credential (shown once!)
    You->>S: c) POST /sessions/token (signed proof)
    S-->>You: access_token (15 min)
```

First, add `http://127.0.0.1:8000/api/v1/auth/oidc/callback` as an **authorized redirect URI** on your Google client. Then:

```bash
BASE=http://127.0.0.1:8000/api/v1

# a) Sign in: open the "redirect_url" from this in a browser.
curl -s $BASE/auth/oidc/start
#    The callback page shows {"bootstrap_token": "..."}.

# b) Register a device. The credential is shown ONCE, so keep it private.
#    ("android" is the only accepted platform, so this is a stand-in device.)
curl -s -X POST $BASE/devices -H "Authorization: Bearer <bootstrap_token>" \
     -H 'Content-Type: application/json' -d '{"platform":"android"}'
export DEVICE_ID=<device_id>  DEVICE_CREDENTIAL=<device_credential>

# c) Swap a signed proof for an access token (repo root, venv active).
PROOF=$(python3 -c "import os,uuid; from server.auth.device import build_device_proof as p; print(p(device_id=uuid.UUID(os.environ['DEVICE_ID']), device_credential=os.environ['DEVICE_CREDENTIAL']))")
curl -s -X POST $BASE/sessions/token -H 'Content-Type: application/json' \
     -d "{\"device_credential\": \"$PROOF\"}"
```

The response has an `access_token`. It lasts **15 minutes**, so repeat step (c) for a fresh one.

---

## Run your first task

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
| `403 confirmation_required` | Paused on a risky step | Read the card in `error.details`, then approve or reject |
| `429 rate_limited` | Too many requests or tasks | Wait and retry |
| `503 dependency_unavailable` | The model (or a device) isn't reachable | Check that Ollama is running |

A paused task gives you a **confirmation card** like this (shortened):

```json
{
  "error": {
    "code": "confirmation_required",
    "details": {
      "task_id": "3f1c…",
      "confirmation_token": "ct_…",
      "pending": {
        "kind": "tool_operation",
        "capability": "file.write",
        "tool_id": "files.write",
        "operation": "delete_file",
        "risk_category": "consequential",
        "arguments": { "path": "notes/old.txt" },
        "requires_step_up": false
      }
    }
  }
}
```

Approve (or reject) it:

```bash
curl -s -X POST $BASE/agent/tasks/<task_id>/confirm \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"confirmation_token": "<token>", "approve": true}'      # "approve": false to reject
```

Other useful calls: `GET /agent/tasks/<id>` (status), `POST /agent/tasks/<id>/cancel`, `GET /config/tools` (what the agent may use, and at which risk tier).

> **Why the `Idempotency-Key`?** If your request is retried (a flaky network, say), the server returns the first result instead of running the task twice.

More in [docs/RUNNING_RUNTIME.md](docs/RUNNING_RUNTIME.md).

---

## The Workbench (web app)

Open **<http://127.0.0.1:8000/ui/>** and paste your access token.

![Connect: paste your access token](docs/images/workbench/workbench-connect.png)

The Workbench is a **settings page**, not a chat. It never runs a model, a tool or a permission. Only one thing in it changes real behaviour: **your model choice**.

| | |
|---|---|
| <img src="docs/images/workbench/workbench-central.png" alt="Central intelligence tab" width="100%"><br>**Central intelligence**: pick the model your tasks use. Paid models need your own key (write-only). *Return to server default* undoes it. | <img src="docs/images/workbench/workbench-orchestration.png" alt="Orchestration tab" width="100%"><br>**Orchestration**: a read-only list of the planning backends the operator offers. Unwired ones say **Not integrated**. |
| <img src="docs/images/workbench/workbench-specialists.png" alt="Specialists tab" width="100%"><br>**Specialists**: helper roles (Research, Assessment, Planning). A specialist sees only the evidence it's handed: no memory, no tools. | <img src="docs/images/workbench/workbench-profile.png" alt="Experiment profile" width="100%"><br>**Experiment profiles**: build a test setup. **Validate** checks it, **Create** saves v1, and edits save as v2, v3… Old versions never change. |

*Screenshots are from a local instance. Sign-in used a stand-in identity provider instead of Google; the page and API are real.*

**How it's built:** plain HTML, CSS and JavaScript modules in [`web/`](web/) (about 650 lines, **no build step**, no framework), served by the server at `/ui`. It calls only a handful of endpoints: `/me`, `/intelligence/*`, `/config/model` and `/secrets` (to store your key write-only). The token is kept **in memory only**, so reloading the page signs you out.

**Try a profile.** Click **Export snapshot**, then run it in the harness:

```bash
python -m experiments run central --snapshot path/to/profile-<id>-v1.json
```

Without `--live`, this uses **scripted stand-ins, not real models**. It checks the plumbing and reports `"mode": "scripted"`. See [docs/31](docs/31_INTELLIGENCE_EXPERIMENTS.md) for `--live` runs.

---

## The desktop character

A small pixel-art character for Linux, macOS and Windows that shows **how JARVIS is doing**: busy, idle, struggling or done. It's built with **Tauri** (a lightweight desktop-app framework using the OS's own web view).

![The seven expressions](docs/images/desktop/expressions.png)

| Expression | Shown when |
|---|---|
| 😊 `happy` | lots of useful requests and productive work |
| 🙂 `satisfied` | normal, steady operation |
| 😐 `default` | the neutral baseline |
| 😴 `sleepy` | nothing has happened for a while |
| 😮 `surprised` | something unexpected: an internal error, a lost dependency |
| 😠 `angry` | overload or too much work. **Never anger at you** |
| 😢 `sad` | failed or interrupted work |

These describe **JARVIS's workload**, not feelings, and not you.

**Intensity.** Each mood comes in three strengths (low 1–3, normal 4–7, high 8–10), shown with small effects:

<p align="center"><img src="docs/images/desktop/bands.png" alt="Happy, angry and sleepy at low, normal and high intensity" width="480"></p>

**Running on each OS** (captured by CI from the real installers):

| macOS (DMG) | Windows (MSI, on top of another window) | Linux (.deb, X11) |
|---|---|---|
| <img src="docs/images/desktop/ci-macos-dmg.png" alt="Character on macOS" width="240"> | <img src="docs/images/desktop/ci-windows-msi-on-top.png" alt="Character on Windows" width="240"> | <img src="docs/images/desktop/ci-linux-x11-composited.png" alt="Character on Linux" width="240"> |

### How the mood is picked

```mermaid
flowchart LR
    A[(Your task history)] --> B["Activity scorer<br/>(server, no AI)"]
    B -->|"GET /presentation/activity<br/>every 15 s"| C["Activity policy<br/>(smoothing + cooldowns)"]
    C --> D["Renderer<br/>sprite atlas → animation"]
```

The server turns **your own** recent tasks into a 1–10 score for every mood:

```json
{
  "scores":     { "happy": 8, "satisfied": 8, "default": 5, "sleepy": 1, "surprised": 1, "angry": 2, "sad": 1 },
  "components": { "engagement": 61, "productivity": 88, "steadiness": 100, "failure": 0,
                  "pressure": 8, "surprise": 0, "inactivity": 0 }
}
```

The app then **smooths** this (cooldowns stop it flickering between faces) and plays the matching animation from one sprite sheet (`desktop/src/sprites/jarvis-atlas.png`). The same policy code is shared with Android, held to the same test vectors.

### Install it

1. On the server, set `desktop: {enabled: true}` in `config.yaml` and restart.
2. Install from a GitHub Release: `.dmg` (macOS), `.msi` (Windows), `.deb` or AppImage (Linux). Builds are **unsigned** for now, so your OS will ask you to confirm. Linux also needs WebKitGTK 4.1, a keyring (GNOME Keyring or KDE Wallet) and AppIndicator for the tray.
3. Right-click the character → **Settings…** → enter your server address (`https://…`) → **Sign in with the browser**.
4. It appears in your device list as `desktop`. Revoke it there any time.

**Build it yourself** (needs Rust, Node 22+ and your OS's web view):

```bash
cd desktop && npm ci && npx tauri build
```

More in [docs/CHARACTER_DESKTOP_PROPOSAL.md](docs/CHARACTER_DESKTOP_PROPOSAL.md) and [docs/CHARACTER_PRESENTATION.md](docs/CHARACTER_PRESENTATION.md).

---

## Android app

The Kotlin app in [`android/`](android/) is your **remote control** for JARVIS: you ask, it shows what's happening, and you approve or decline risky steps with one tap.

**A task, start to finish:**

| 1 · Ask | 2 · Approve the exact action | 3 · Done |
|---|---|---|
| <img src="docs/images/android/home.png" alt="Tasks tab with the Ask JARVIS box" width="240"> | <img src="docs/images/android/approval-card.png" alt="Approval card showing workflow id and inputs" width="240"> | <img src="docs/images/android/task-done.png" alt="Task finished with the result shown" width="240"> |
| Type or **Speak** a request in the *Tasks* tab. The status ring shows the connection state. | The task pauses. The card lists the action, tool and inputs, plus when the approval expires. | One approval runs exactly one action. The result appears below, and can be read aloud. |

**The other tabs:**

| This phone | App permissions | Settings |
|---|---|---|
| <img src="docs/images/android/this-phone.png" alt="This phone tab: server, push wake, accessibility and notification access" width="240"> | <img src="docs/images/android/app-permissions.png" alt="App permissions tab: per-app switches" width="240"> | <img src="docs/images/android/settings.png" alt="Settings tab with the character preview" width="240"> |
| The server connection and the Android permissions JARVIS uses, each **off** until you turn it on. | **Per-app switches** (read the screen, tap and type, screenshots). Turning one off stops it at once. Turning one on also needs the server to record your consent. | The floating status bubble, *Remove this phone* (asks to confirm first) and, in debug builds, a preview of every face. |

**The same character, on the phone** (the face follows JARVIS's activity, just like the desktop one):

![The seven faces on the Android app](docs/images/android/faces.png)

**How it's built:**

- **Kotlin + Jetpack Compose** UI in `android/app`.
- **A shared wire contract** (`android/contract`, plain Kotlin) tested against the same sample files as the server (`shared/android/`), so the phone and server can't drift apart.
- **A device-side guard:** even an action the server approved is checked again on the phone before it runs, against your per-app switches.
- **Brand icons rendered at build time** from `assets/character/default/satisfied.png`, so no copied art lives in `android/`.

<sub>Screenshots are from the Android emulator. *This phone*, *App permissions* and *Settings* were captured on 10 Dec 2026 from a build with the same Android code as `main`. The server address is hidden. The task flow was captured on 27 Nov 2026 during an end-to-end test against a live server, using the off-by-default n8n test workflow `jarvis.echo`.</sub>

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
| `agent.provider` / `agent.model` | `ollama` / `qwen2.5:3b-instruct` | The default model. A paid provider **must** declare pricing, or startup fails. |
| `agent.bounds.*` | 12 steps, 16 model calls, 120 s, budget `0.0` | Hard limits per task. A budget of `0.0` blocks paid calls. |
| `security.oidc.client_id` | — | Your Google sign-in client. |
| `security.oidc.allowed_emails` / `allowed_domains` | open on localhost | **Required** once the server is reachable from other machines. |
| `workbench.enabled` | off | The Workbench web app's API. |
| `desktop.enabled` | off | Desktop character sign-in. |
| `memory.enabled` / `vault.enabled` | off | Long-term memory and the Knowledge Vault. |
| `scheduler.enabled` | **on** | Reminders. |
| `evaluation.enabled` | off | Rule-based task scoring (informational only). |

Turning on a hosted model, for example, looks like this. Note the key is a **reference**, never the key itself:

```yaml
agent:
  provider: "openai"                             # also: deepseek, groq, openai_compatible
  model: "<model-name>"
  secret_ref: "env:AGENT_MODEL_API_KEY"          # read from the environment at use
  pricing: { input_per_1k_tokens: <price>, output_per_1k_tokens: <price> }   # your provider's prices
  bounds:
    per_task_budget: 0.05                        # allow up to $0.05 per task
```

See [config.example.yaml](config.example.yaml) for every option, and [config.pilot.example.yaml](config.pilot.example.yaml) for a production-style setup.

---

## Under the hood

Small, real excerpts that show how the safety promises are actually kept.

**1. Risk is a fixed table, not the AI's opinion.** Simplified from [`server/capabilities/registry.py`](server/capabilities/registry.py):

```python
CapabilityDefinition(
    name="file.write",
    operations={
        "write_file":  RiskCategory.LOW_WRITE,
        "create_file": RiskCategory.LOW_WRITE,
        # A delete is not recoverable from inside the sandbox, so it
        # is never automatic even though its sibling writes are.
        "delete_file": RiskCategory.CONSEQUENTIAL,
        "bulk_delete": RiskCategory.HIGH_IRREVERSIBLE,
    },
    scope_keys={"sandbox_root"},
)
```

**2. The AI code can't even import the secrets.** An **import-linter** rule in [`pyproject.toml`](pyproject.toml) fails CI if it tries:

```toml
[[tool.importlinter.contracts]]
name = "Agent never imports raw secrets resolution"
type = "forbidden"
source_modules = ["server.agent"]
forbidden_modules = ["server.secrets"]
```

There are 39 of these: the dashboard can't change anything, the scheduler can't execute, voice can't confirm, and so on.

**3. The approval card is a strict schema.** Simplified from [`shared/schemas/agent.py`](shared/schemas/agent.py). Unknown fields are rejected, so nothing can sneak in:

```python
class PendingAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str                     # "tool_operation" | "capability_activation"
    capability: str
    risk_category: RiskCategory
    tool_id: str | None = None
    operation: str | None = None
    arguments: dict[str, Any] = {}
    requires_step_up: bool = False
```

**4. One request, start to finish:**

```text
gateway/routers/agent.py   → HTTP: POST /agent/tasks
agent/                     → the loop asks the model for a proposal
graph/ + capabilities/     → is it allowed? which risk tier?
tools/                     → the matching tool (checked against the capability table)
execution/ · fs/ · net/    → runs it in the sandbox
```

---

## Project map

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
│   ├── presentation/      activity scores for the character
│   ├── memory/ vault/     long-term memory and Knowledge Vault (off by default)
│   ├── scheduler/         reminders
│   ├── voice/             speech-to-text and text-to-speech
│   ├── agents/            Agent Factory (off by default)
│   ├── evaluation/        RulesEvaluator: rule-based scoring, no AI
│   └── dashboard/         read-only operator views
├── shared/              Schemas and test vectors shared by server, Android and desktop
├── web/                 The Workbench web app, served at /ui
├── desktop/             Tauri desktop character (src/ = renderer, src-tauri/ = Rust shell)
├── android/             Kotlin Android app (+ :contract wire module)
├── assets/character/    Source character art
├── experiments/         Isolated experiment harness (never used by production)
├── runtime/             Container image for the sandboxed browser agent
├── deploy/              systemd, Caddy, Cloudflare tunnel, backup, key rotation
├── tests/               Test suites, one folder per subsystem
├── docs/                Guides, architecture, decisions, images
└── config.example.yaml  Start here for configuration
```

---

## For developers

```bash
python -m pytest tests/ -q --ignore=tests/memory        # main test suite
python -m pytest tests/runtime -q                       # one subsystem
lint-imports --config pyproject.toml                    # module-boundary check (its own CI job)
alembic upgrade head && alembic downgrade base && alembic upgrade head && alembic check   # migrations both ways
```

- **CI needs no secrets.** Tests make their own throwaway config and keys, and run on both SQLite and PostgreSQL.
- **Before adding an import between server packages**, run `lint-imports`. Each rule in `pyproject.toml` explains *why* the boundary exists.
- **SQLite** is fine for development. Real deployments use **PostgreSQL** with a single server process.
- More commands and the full architecture are in [CLAUDE.md](CLAUDE.md).

**Deploying for real:** a single-host pilot with systemd, PostgreSQL, and Caddy or a Cloudflare tunnel. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

---

## Troubleshooting

| Problem | Likely cause and fix |
|---|---|
| Server won't start: "literal secret" | You pasted a real key into `config.yaml`. Use `env:NAME` and export the variable. |
| Server won't start on a public address | Set `security.oidc.allowed_emails` / `allowed_domains`, or deliberately set `allow_open_registration: true`. |
| `/ready` shows `"secrets": false` | `HYPERMIND_KEK` isn't exported in this terminal, or the SecretStore bootstrap wasn't run. |
| Google says `redirect_uri_mismatch` | Add `http://127.0.0.1:8000/api/v1/auth/oidc/callback` to your client's authorized redirect URIs, exactly. |
| Workbench API returns `503` | Add `workbench: {enabled: true}` to `config.yaml` and restart. |
| `401` after a while | Access tokens last 15 minutes. Get a new one with step (c). |
| `401 step_up_required` | A `high_irreversible` action needs a fresh token. Re-issue it, then confirm again. |
| `503 dependency_unavailable` on tasks | Ollama isn't running, or the model isn't pulled. |
| macOS: "app can't be opened" for the desktop character | The build is unsigned. Right-click → **Open**, or allow it in System Settings → Privacy & Security. |
| Sandboxed action refused on macOS or Windows | Expected. Those protections need Linux, so JARVIS refuses instead of running unprotected. |

---

## Limitations

- **Not cleared for real data.** Some release checks haven't run yet (the Android app on a real phone, a real-integration smoke test, some owner decisions). All users share one server process: that keeps their data apart logically, but isn't a defence against code running inside the app. See [docs/RELEASE_VALIDATION.md](docs/RELEASE_VALIDATION.md) and [docs/OD_A1_BR_T2.md](docs/OD_A1_BR_T2.md).
- **Only secrets are encrypted at rest.** The database, memory, its search index, task responses and backups are not. See [docs/DATA_AT_REST.md](docs/DATA_AT_REST.md).
- **Sign-in is Google only.** There's no browser login or chat page. Devices are `android`, plus the view-only `desktop` character.
- **The Workbench is operator-controlled.** You can't add an arbitrary model or endpoint, and experiment-only models can't become your production model.
- **Experiment profiles do nothing in production.** Offline harness runs are scripted, not real model output.
- **Desktop builds are unsigned.** macOS Gatekeeper and Windows SmartScreen will warn. On Wayland the character can't stay on top or remember its position.
- **The n8n automation target is a proposal**, off by default, local-only and limited to test workflows. See [docs/32_AUTOMATION_N8N.md](docs/32_AUTOMATION_N8N.md).
- **The connection to DARWIN's job server is off by default**, and has not yet been run against a real server. It starts fixed batch jobs over SSH, with your approval each time. It is not the Darwin engine, which is not built. See [docs/34_DARWIN_JOBS.md](docs/34_DARWIN_JOBS.md).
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
| Desktop character | [Install and behaviour](docs/CHARACTER_DESKTOP_PROPOSAL.md) · [How moods are chosen](docs/CHARACTER_PRESENTATION.md) |
| Deploying a pilot | [Deployment](docs/DEPLOYMENT.md) |
| Security rules and decisions | [Capability matrix](docs/CAPABILITY_MATRIX.md) · [Decision register](docs/DECISION_REGISTER.md) |
| Android | [Android client](docs/23_ANDROID_CLIENT_PERCEPTION.md) |
| Developer commands | [CLAUDE.md](CLAUDE.md) |
| Full product spec | [Canonical PRD](Working%20Markdown/00_CANONICAL_PRD.md) |
