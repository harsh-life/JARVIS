# 34 — DARWIN's job server: an execution target, never an authority

> **[PROPOSAL — NOT CANONICAL UNTIL RATIFIED]** — owner decision **OD-COMP-1** (§7).
> The owner asked for the connection on 2026-12-25. It is built **off by default**
> (`compute.darwin.enabled: false`), and nothing in the runtime depends on it.

**This is not the Darwin / Blackbox engine of docs/18 §8.** That stays deferred until the
real-data gate opens. This connects JARVIS to a machine that runs DARWIN's test suites and
measurements as batch jobs. No DARWIN code runs inside JARVIS, and no user data is sent.

## 1. The rule

```
user request → model proposes `submit_job` → JARVIS checks the capability and asks the
user, showing the exact job, commit and parameters → JARVIS runs one fixed SSH request →
the job server runs the job → its answer returns to the model as untrusted data
```

| Operation | Tier | Asks the user? | Arguments |
|---|---|---|---|
| `overview` | `low_read` | no | none |
| `job_status`, `job_logs` | `low_read` | no | `job_id` |
| `submit_job` | `consequential` | **every time** | `job`, `commit`, `params` |
| `cancel_job` | `consequential` | **every time** | `job_id` |

The capability is `compute.jobs`; the tool is `compute.darwin_jobs`. As with every
capability, the user must grant it first. Unattended agents cannot start or cancel a job
(`consequential` is above their ceiling), and no agent ability maps to this capability.

## 2. Two independent checks

**JARVIS** (`server/execution/darwin_jobs.py`) refuses a request before anything is sent unless:

* the job is on the operator's list (`compute.darwin.jobs`);
* the commit is a full 40-character id, a job id is 16 hexadecimal characters, and parameters
  are short plain names and values;
* there is no other argument.

`ssh` is started by argv with a from-scratch environment. It ignores every ssh configuration
file, refuses an unknown or changed host key, uses only the configured key and allows no
forwarding. Time and output are limited.

**The job server** (DARWIN's `server/job.py gate`) is the forced command of JARVIS's SSH key.
Whatever JARVIS sends, that key can only do these five things. It cannot open a shell, copy
files, send code, or cancel a job that JARVIS did not start. So a compromised JARVIS could
start allowed jobs without asking, but nothing worse on that machine.

## 3. Repeats and failures

The submission key is a hash of the user, the task and the request, and the server starts a
key at most once. **Sending the same request again in the same task is therefore safe**, even
after a lost connection. A new task makes a new key, so the user can run a job again on purpose.

| Error the model sees | Meaning |
|---|---|
| `invalid_arguments` | JARVIS refused the request; nothing was sent |
| `compute_busy` | Another job is running; the server runs one at a time |
| `compute_refused` | The server refused it, for example an unknown commit; the reason is in JARVIS's log |
| `compute_unavailable` | No usable answer. For `submit_job` the outcome is unknown; repeating it is safe |

## 4. Set it up

DARWIN's `server/README.md` sets up the job server itself. Then, **where JARVIS runs**
(replace `ADDRESS`; use `127.0.0.1` if it is the same machine):

```bash
sudo install -d -m 700 -o jarvis -g jarvis /var/lib/jarvis/darwin
sudo -u jarvis ssh-keygen -t ed25519 -N '' -C jarvis -f /var/lib/jarvis/darwin/id_ed25519
ssh-keyscan -t ed25519 ADDRESS | sudo -u jarvis tee /var/lib/jarvis/darwin/known_hosts
sudo -u jarvis ssh-keygen -l -f /var/lib/jarvis/darwin/known_hosts
```

**Compare the last line's fingerprint** with the one DARWIN's setup script printed. If they
differ, stop. Then copy `id_ed25519.pub` to the Mac and, in the DARWIN folder, run
`python3 server/client.py connect-jarvis id_ed25519.pub`.

```yaml
compute:
  darwin:
    enabled: true
    host: "192.168.1.20"
    identity_file: "/var/lib/jarvis/darwin/id_ed25519"
    known_hosts_file: "/var/lib/jarvis/darwin/known_hosts"
    jobs: [hello, tests, deadline, quality, capacity]   # leave out what JARVIS may not start
```

Restart JARVIS, grant `compute.jobs`, and ask for the `hello` job first. To take the access
away, run `python3 server/client.py disconnect-jarvis` on the Mac.

## 5. Limits

* **JARVIS cannot send code.** It can run only commits that were already sent from the Mac.
* **JARVIS does not announce when a job ends.** Ask for its status, or set a reminder.
* **Result files stay on the server.** Fetch them on the Mac, where their hashes are checked.
* **The end of a log goes to the user's configured model**, which may be a remote one. These
  logs are test output, but do not add a job that prints private data.
* If JARVIS shares the machine with the job server, it can disturb timed runs.

## 6. Tests

`tests/execution/test_darwin_jobs.py` and `tests/integration/test_darwin_jobs_e2e.py` use a
stand-in for `ssh`. To test against DARWIN's own code:

```bash
JARVIS_DARWIN_JOB_RUNNER=/path/to/DARWIN/server/job.py \
  python -m pytest tests/execution/test_darwin_jobs.py -q
```

The real SSH key restriction is tested in DARWIN's `server.yml` workflow.

## 7. Open decisions (owner)

* **OD-COMP-1** — ratify the job server as an execution target with these tiers, or not.
* **OD-COMP-2** — the SSH key is a file owned by the JARVIS user, because `ssh` reads files.
  It is not in the SecretStore, so it is not encrypted at rest. It can do only what §2 lists.
  Accept that, or ask for the key to be kept in the SecretStore and handed to `ssh` per call.
