"""docs/34 ([PROPOSAL] OD-COMP-1): DARWIN's job server as an execution target.

These tests pin what the executor enforces on its own: the fixed requests, the
fixed connection, the limits, and that a repeated request keeps its key. `ssh` is a
stand-in (tests/darwin_ssh.py). Set `JARVIS_DARWIN_JOB_RUNNER` to the path of
DARWIN's `server/job.py` to run the contract test against the real runner.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid

import pytest

from server.capabilities.registry import lookup
from server.capabilities.risk import requires_confirmation
from server.config.schema import AppConfig, DarwinJobsConfig
from server.tools.platforms import darwin_jobs_tool
from server.tools.registry import ToolRegistry
from shared.schemas.agent import ExecutionPlatform, ToolInvocation
from shared.schemas.enums import RiskCategory
from shared.schemas.execution import ExecutionError, ExecutionErrorCode, ExecutionRequest
from tests.darwin_ssh import FakeSsh
from tests.support import requires_posix_host

pytestmark = requires_posix_host  # the stand-in ssh is a POSIX script

REAL_RUNNER = os.environ.get("JARVIS_DARWIN_JOB_RUNNER", "")
COMMIT = "a" * 40
JOB_ID = "0123456789abcdef"


@pytest.fixture
def ssh(tmp_path) -> FakeSsh:
    return FakeSsh(tmp_path)


def request(operation: str, args: dict | None = None, *, task: int = 2, user: int = 1) -> ExecutionRequest:
    return ExecutionRequest.from_invocation(ToolInvocation(
        tool_id="compute.darwin_jobs", operation=operation, arguments=args or {},
        user_id=uuid.UUID(int=user), task_id=uuid.UUID(int=task), platform=ExecutionPlatform.SERVER,
    ))


async def refused(ssh: FakeSsh, operation: str, args: dict | None = None, **kw) -> ExecutionErrorCode:
    with pytest.raises(ExecutionError) as exc:
        await ssh.runner(**kw).run(request(operation, args))
    return exc.value.code


async def test_a_submission_is_one_fixed_command(ssh):
    ssh.answer({"id": JOB_ID, "template": "deadline", "state": "running", "key": "k", "files": {"log.txt": "x"}})
    result = await ssh.runner().run(request(
        "submit_job", {"job": "deadline", "commit": COMMIT, "params": {"tier": 0.1, "instances": 10}}))
    (words,) = ssh.requests
    assert words[:3] == ["submit", "deadline", "--key"]
    assert words[3].startswith("jarvis-") and len(words[3]) == 39
    assert words[4:] == ["--commit", COMMIT, "--param", "instances=10", "--param", "tier=0.1"]
    # Only the fields the model needs come back.
    assert json.loads(result.content) == {"id": JOB_ID, "template": "deadline", "state": "running"}


async def test_the_connection_is_the_operators_and_inherits_nothing(ssh, monkeypatch):
    monkeypatch.setenv("HYPERMIND_KEK", "not-a-real-kek")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent")
    await ssh.runner().run(request("job_status", {"job_id": JOB_ID}))
    (call,) = ssh.calls
    argv = call["argv"]
    assert argv[:2] == ["-F", "none"]
    assert argv[argv.index("-i") + 1] == "/keys/id"
    assert argv[-7:] == ["-p", "2222", "-l", "darwin", "--", "192.0.2.10", f"status {JOB_ID}"]
    for option in ("StrictHostKeyChecking=yes", "UserKnownHostsFile=/keys/known", "BatchMode=yes",
                   "IdentityAgent=none", "ClearAllForwardings=yes"):
        assert option in argv
    assert not {"HYPERMIND_KEK", "SSH_AUTH_SOCK", "HOME"} & set(call["env"])


@pytest.mark.parametrize("operation, args", [
    ("submit_job", {"job": "limit-memory"}),
    ("submit_job", {"job": "rm -rf /"}),
    ("submit_job", {"job": "--key"}),
    ("submit_job", {}),
    ("submit_job", {"job": "tests", "commit": "HEAD"}),
    ("submit_job", {"job": "tests", "commit": COMMIT + "\n"}),
    ("submit_job", {"job": "tests", "commit": COMMIT, "key": "2"}),
    ("submit_job", {"job": "deadline", "params": {"tier": "1; ls"}}),
    ("submit_job", {"job": "deadline", "params": {"tier": "$(id)"}}),
    ("submit_job", {"job": "deadline", "params": {"tier": "--key"}}),
    ("submit_job", {"job": "deadline", "params": {"tier": True}}),
    ("submit_job", {"job": "deadline", "params": {"tier": ["1"]}}),
    ("submit_job", {"job": "deadline", "params": {"a=b": "1"}}),
    ("submit_job", {"job": "deadline", "params": "tier=1"}),
    ("submit_job", {"job": "deadline", "params": {f"p{i}": "1" for i in range(9)}}),
    ("job_status", {}),
    ("job_status", {"job_id": "../../etc"}),
    ("job_status", {"job_id": JOB_ID + "\n"}),
    ("cancel_job", {"job_id": 5}),
    ("job_logs", {"job_id": JOB_ID, "lines": 5}),
    ("overview", {"host": "evil.example"}),
])
async def test_a_bad_request_is_refused_before_anything_is_sent(ssh, operation, args):
    assert await refused(ssh, operation, args) is ExecutionErrorCode.INVALID_ARGUMENTS
    assert ssh.calls == []


async def test_a_job_the_operator_did_not_allow_is_neither_shown_nor_started(ssh):
    ssh.answer({"templates": {"hello": {}, "tests": {}}, "commits": [], "jobs": []})
    shown = await ssh.runner(jobs=("hello",)).run(request("overview"))
    assert set(json.loads(shown.content)["templates"]) == {"hello"}
    assert await refused(ssh, "submit_job", {"job": "tests"}, jobs=("hello",)) is ExecutionErrorCode.INVALID_ARGUMENTS
    assert ssh.requests == [["overview"]]


async def test_only_the_identical_request_keeps_its_key(ssh):
    runner = ssh.runner()
    base = {"job": "tests", "commit": COMMIT}
    for args, who in ((base, {}), (base, {}), (base, {"task": 3}), (base, {"user": 9}),
                      ({**base, "commit": "b" * 40}, {}), ({**base, "params": {"x": "1"}}, {})):
        await runner.run(request("submit_job", args, **who))
    keys = [words[3] for words in ssh.requests]
    assert keys[0] == keys[1]
    assert len(set(keys)) == 5


@pytest.mark.parametrize("answer, code", [
    (({"error": "job x is running", "code": "busy"}, 2), ExecutionErrorCode.COMPUTE_BUSY),
    (({"error": "no such job", "code": "refused"}, 2), ExecutionErrorCode.COMPUTE_REFUSED),
    (({"error": "an older runner sends no code"}, 2), ExecutionErrorCode.COMPUTE_REFUSED),
    (("", 255), ExecutionErrorCode.COMPUTE_UNAVAILABLE),
    (("Welcome!", 0), ExecutionErrorCode.COMPUTE_UNAVAILABLE),
    (([1, 2], 0), ExecutionErrorCode.COMPUTE_UNAVAILABLE),
    (("x" * 300_000, 0), ExecutionErrorCode.RESPONSE_TOO_LARGE),
])
async def test_every_failure_has_its_own_code(ssh, answer, code):
    ssh.answer(answer[0], code=answer[1])
    assert await refused(ssh, "job_status", {"job_id": JOB_ID}) is code


async def test_a_silent_server_is_given_up_on(ssh):
    ssh.answer({}, sleep=60)
    async with asyncio.timeout(20):
        assert await refused(ssh, "overview", timeout=1.0) is ExecutionErrorCode.COMPUTE_UNAVAILABLE


async def test_a_missing_ssh_program_is_unavailable(ssh):
    ssh.path.unlink()
    assert await refused(ssh, "overview") is ExecutionErrorCode.COMPUTE_UNAVAILABLE


async def test_the_end_of_a_long_log_is_kept(ssh):
    ssh.answer({"id": JOB_ID, "state": "failed", "log": "start " + "x" * 10_000 + " the error"})
    seen = json.loads((await ssh.runner().run(request("job_logs", {"job_id": JOB_ID}))).content)
    assert seen["log"].endswith(" the error") and "start" not in seen["log"]
    assert len(seen["log"]) == 3_000


# ── capability, registry, configuration ───────────────────────────────────


def test_reading_is_automatic_and_starting_or_cancelling_is_confirmed():
    operations = lookup("compute.jobs").operations
    confirmed = {name for name, tier in operations.items() if requires_confirmation(tier)}
    assert confirmed == {"submit_job", "cancel_job"}
    assert {operations[n] for n in ("overview", "job_status", "job_logs")} == {RiskCategory.LOW_READ}


def test_the_tool_passes_registry_validation(ssh):
    handle = ToolRegistry().register(darwin_jobs_tool(ssh.runner()), enabled=True)
    assert handle.tool_id == "compute.darwin_jobs"
    assert handle.timeout_seconds > ssh.runner().timeout_seconds


GOOD = {"enabled": True, "host": "192.0.2.10", "identity_file": "/var/lib/jarvis/darwin/id",
        "known_hosts_file": "/var/lib/jarvis/darwin/known_hosts"}


@pytest.mark.parametrize("change, message", [
    ({"host": None}, "needs host"),
    ({"identity_file": None}, "needs identity_file"),
    ({"known_hosts_file": None}, "needs known_hosts_file"),
    ({"host": "-oProxyCommand=sh"}, "host"),
    ({"host": "a b"}, "host"),
    ({"user": "-l"}, "user"),
    ({"identity_file": "~/.ssh/id"}, "identity_file"),
    ({"known_hosts_file": "/keys/%h"}, "known_hosts_file"),
    ({"jobs": ["limit-memory"]}, "jobs"),
    ({"jobs": []}, "jobs"),
    ({"ssh": "/bin/sh"}, "ssh"),
])
def test_configuration_is_refused_when_unsafe(change, message):
    DarwinJobsConfig.model_validate(GOOD)
    with pytest.raises(ValueError, match=message):
        DarwinJobsConfig.model_validate({**GOOD, **change})


def test_the_tool_exists_only_when_the_operator_turns_it_on():
    from server.composition.execution_tools import build_execution_tools
    from tests.runtime.conftest import base_config_payload

    def tool_ids(payload: dict) -> set[str]:
        return {t.contract.tool_id for t in build_execution_tools(AppConfig.model_validate(payload))}

    assert "compute.darwin_jobs" not in tool_ids(base_config_payload())
    assert "compute.darwin_jobs" in tool_ids({**base_config_payload(), "compute": {"darwin": GOOD}})


# ── the contract with DARWIN's real runner ────────────────────────────────


@pytest.mark.skipif(not REAL_RUNNER, reason="set JARVIS_DARWIN_JOB_RUNNER to DARWIN's server/job.py")
async def test_against_darwins_own_job_runner(tmp_path):
    ssh = FakeSsh(tmp_path, real_job=REAL_RUNNER)
    init = await asyncio.create_subprocess_exec(str(ssh.path), "init", stdout=asyncio.subprocess.DEVNULL)
    assert await init.wait() == 0
    runner = ssh.runner()

    async def ask(operation: str, args: dict | None = None) -> dict:
        return json.loads((await runner.run(request(operation, args))).content)

    assert set((await ask("overview"))["templates"]) == set(runner.jobs)
    job = await ask("submit_job", {"job": "hello"})
    assert (await ask("submit_job", {"job": "hello"}))["existing"] is True
    async with asyncio.timeout(30):
        while (state := (await ask("job_status", {"job_id": job["id"]}))["state"]) == "running":
            await asyncio.sleep(0.1)
    assert state == "succeeded"
    assert "log" in await ask("job_logs", {"job_id": job["id"]})
    assert (await ask("cancel_job", {"job_id": job["id"]}))["state"] == "succeeded"  # already over
    for args in ({"job": "tests"}, {"job": "tests", "commit": COMMIT}, {"job": "hello", "params": {"x": "1"}}):
        with pytest.raises(ExecutionError) as exc:
            await runner.run(request("submit_job", args))
        assert exc.value.code is ExecutionErrorCode.COMPUTE_REFUSED
