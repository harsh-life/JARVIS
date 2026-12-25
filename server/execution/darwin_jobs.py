"""The DARWIN job runner as an execution target (docs/34_DARWIN_JOBS.md, [PROPOSAL] OD-COMP-1).

    agent proposes → Track B authorizes (capability, tier, confirmation) →
    **this module executes** → DARWIN's server runs one of its fixed jobs

This is not the Darwin/Blackbox reasoning engine of docs/18 §8, which stays
deferred. It only starts and reads batch jobs (test suites and measurements) on
another machine, and nothing that machine returns can authorize anything.

What this module enforces, behind the engine:

* **no free command.** The request is one of five fixed shapes. The model picks a
  job from the operator's list, a full commit id and simple parameter values, and
  every word is checked against a strict pattern before anything is sent;
* **a fixed connection.** Host, user, key and host key come from the operator's
  configuration. `ssh` is started by argv, never through a shell, with the user's
  and the system's ssh configuration ignored, an unknown host key refused, and all
  forwarding off;
* **bounded.** Time and output are capped, and the process is killed on timeout,
  oversize or cancellation;
* **the same request never starts twice.** The key sent with a submission is
  derived from the user, the task and the request, and the runner starts a key at
  most once. An uncertain outcome can therefore be asked for again safely.

The runner checks everything a second time: its forced command (`job.py gate`)
allows this key only these requests.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import shlex
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from shared.schemas.execution import (
    ExecutionError,
    ExecutionErrorCode,
    ExecutionRequest,
    ExecutionResult,
)

logger = logging.getLogger("hypermind.execution.darwin_jobs")

_JOB_ID = re.compile(r"[0-9a-f]{16}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_PARAM_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
_PARAM_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.]{0,31}")
_MAX_PARAMS = 8
_MAX_RESPONSE_BYTES = 262_144
# The runtime cuts an observation at 4,000 characters from the end, and the end of a
# log is the part that matters, so the log is cut here from its start instead.
_MAX_LOG_CHARS = 3_000
_STATUS_FIELDS = ("id", "template", "commit", "params", "state", "detail", "exit_code", "existing",
                  "submitted_at", "started_at", "finished_at")


@dataclass(frozen=True)
class DarwinServer:
    """Where the runner is. Operator configuration only."""

    host: str
    user: str
    identity_file: str
    known_hosts_file: str
    port: int = 22
    timeout_seconds: float = 40.0
    ssh: str = "/usr/bin/ssh"

    def argv(self, words: Sequence[str]) -> list[str]:
        options = {
            "BatchMode": "yes",
            "IdentitiesOnly": "yes",
            "IdentityAgent": "none",
            "PreferredAuthentications": "publickey",
            "StrictHostKeyChecking": "yes",
            "UserKnownHostsFile": self.known_hosts_file,
            "GlobalKnownHostsFile": "/dev/null",
            "UpdateHostKeys": "no",
            "ClearAllForwardings": "yes",
            "PermitLocalCommand": "no",
            "ControlPath": "none",
            "ConnectTimeout": "10",
            "ServerAliveInterval": "10",
            "LogLevel": "ERROR",
        }
        return [
            self.ssh, "-F", "none", "-T", "-a", "-x", "-i", self.identity_file,
            *(word for name, value in options.items() for word in ("-o", f"{name}={value}")),
            "-p", str(self.port), "-l", self.user, "--", self.host, shlex.join(words),
        ]


def _invalid(message: str) -> ExecutionError:
    return ExecutionError(ExecutionErrorCode.INVALID_ARGUMENTS, message)


def _unavailable(message: str) -> ExecutionError:
    return ExecutionError(ExecutionErrorCode.COMPUTE_UNAVAILABLE, message)


class DarwinJobRunner:
    def __init__(self, server: DarwinServer, *, jobs: Sequence[str]) -> None:
        self._server = server
        self.jobs = tuple(jobs)

    @property
    def timeout_seconds(self) -> float:
        return self._server.timeout_seconds

    async def run(self, request: ExecutionRequest) -> ExecutionResult:
        words = self._words(request)
        answer = await self._ask(words)
        if request.operation == "overview":
            answer["templates"] = {k: v for k, v in _mapping(answer.get("templates")).items() if k in self.jobs}
        elif request.operation == "job_logs":
            answer = {"id": answer.get("id"), "state": answer.get("state"),
                      "log": str(answer.get("log", ""))[-_MAX_LOG_CHARS:]}
        else:
            answer = {k: answer[k] for k in _STATUS_FIELDS if k in answer}
        return ExecutionResult(content=json.dumps(answer, ensure_ascii=False))

    # ── the five requests ──────────────────────────────────────────────────

    def _words(self, request: ExecutionRequest) -> list[str]:
        args = request.arguments
        if request.operation == "overview":
            _only(args)
            return ["overview"]
        if request.operation == "submit_job":
            return self._submission(request)
        command = {"job_status": "status", "job_logs": "logs", "cancel_job": "cancel"}.get(request.operation)
        if command is None:
            raise ExecutionError(ExecutionErrorCode.PLATFORM_UNSUPPORTED,
                                 f"unsupported operation {request.operation!r}")
        _only(args, "job_id")
        job_id = args.get("job_id")
        if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
            raise _invalid("job_id must be 16 hexadecimal characters")
        return [command, job_id]

    def _submission(self, request: ExecutionRequest) -> list[str]:
        args = request.arguments
        _only(args, "job", "commit", "params")
        job, commit, params = args.get("job"), args.get("commit"), args.get("params", {})
        if not isinstance(job, str) or job not in self.jobs:
            raise _invalid("job is not one of the operator's allowed jobs")
        if commit is not None and (not isinstance(commit, str) or not _COMMIT.fullmatch(commit)):
            raise _invalid("commit must be the full 40-character id")
        if not isinstance(params, dict) or len(params) > _MAX_PARAMS:
            raise _invalid("params must be a small object")
        pairs: dict[str, str] = {}
        for name, value in params.items():
            text = str(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""
            if not isinstance(name, str) or not _PARAM_NAME.fullmatch(name) or not _PARAM_VALUE.fullmatch(text):
                raise _invalid("a parameter has a name or value that is not allowed")
            pairs[name] = text
        canonical = json.dumps([str(request.user_id), str(request.task_id), job, commit, pairs], sort_keys=True)
        key = "jarvis-" + hashlib.sha256(canonical.encode()).hexdigest()[:32]
        return ["submit", job, "--key", key, *(("--commit", commit) if commit else ()),
                *(word for name in sorted(pairs) for word in ("--param", f"{name}={pairs[name]}"))]

    # ── the connection ─────────────────────────────────────────────────────

    async def _ask(self, words: Sequence[str]) -> dict[str, Any]:
        code, out, err = await self._ssh(words)
        if code == 255:  # ssh's own failure: no connection, a refused key, a changed host key
            logger.warning("darwin jobs: ssh failed: %s", err[-300:].strip())
            raise _unavailable("the DARWIN server could not be reached")
        try:
            answer = json.loads(out)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            logger.warning("darwin jobs: unreadable answer (exit code %d): %s", code, err[-300:].strip())
            raise _unavailable("the DARWIN server gave an unreadable answer")
        if "error" in answer:
            logger.info("darwin jobs: %s refused: %s", words[0], str(answer["error"])[:300])
            raise ExecutionError(
                ExecutionErrorCode.COMPUTE_BUSY if answer.get("code") == "busy" else ExecutionErrorCode.COMPUTE_REFUSED,
                "the DARWIN server refused the request",
            )
        return answer

    async def _ssh(self, words: Sequence[str]) -> tuple[int, str, str]:
        try:
            process = await asyncio.create_subprocess_exec(
                *self._server.argv(words), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, start_new_session=True,
                # From scratch, like every child of this server: nothing of its own leaks.
                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            )
        except OSError:
            raise _unavailable("ssh could not be started") from None
        try:
            async with asyncio.timeout(self._server.timeout_seconds):
                out, err = await asyncio.gather(_bounded(process.stdout), _bounded(process.stderr))
                return await process.wait(), out, err
        except TimeoutError:
            raise _unavailable("the DARWIN server did not answer in time") from None
        finally:
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await asyncio.shield(process.wait())


def _only(args: Mapping[str, Any], *allowed: str) -> None:
    unknown = set(args) - set(allowed)
    if unknown:
        raise _invalid("unknown argument")


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, dict) else {}


async def _bounded(stream: asyncio.StreamReader | None) -> str:
    assert stream is not None
    data = bytearray()
    while chunk := await stream.read(65_536):
        data += chunk
        if len(data) > _MAX_RESPONSE_BYTES:
            raise ExecutionError(ExecutionErrorCode.RESPONSE_TOO_LARGE, "the DARWIN server sent too much")
    return data.decode("utf-8", errors="replace")


__all__ = ["DarwinJobRunner", "DarwinServer"]
