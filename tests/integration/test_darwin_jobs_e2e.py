"""docs/34 ([PROPOSAL] OD-COMP-1) end to end: the agent proposes a DARWIN job, Track B
authorizes it and asks the human, and only then is the job server contacted.

Runs the production composition root with the real Security Core and confirmation
tokens. The model is scripted (it is the untrusted component) and `ssh` is a stand-in
(tests/darwin_ssh.py)."""

from __future__ import annotations

import pytest

from server.storage.models import CapabilityGrant
from server.tools.platforms import darwin_jobs_tool
from tests.darwin_ssh import FakeSsh
from tests.runtime.conftest import ask, call, final, pending_of
from tests.support import requires_posix_host

pytestmark = requires_posix_host  # the stand-in ssh is a POSIX script

TOOL, CAPABILITY = "compute.darwin_jobs", "compute.jobs"
JOB = {"job": "deadline", "commit": "a" * 40, "params": {"tier": "1"}}
JOB_ID = "0123456789abcdef"


@pytest.fixture
def ssh(tmp_path) -> FakeSsh:
    directory = tmp_path / "ssh"
    directory.mkdir()
    fake = FakeSsh(directory)
    fake.answer({"id": JOB_ID, "template": "deadline", "state": "running"})
    return fake


def completed(resp) -> dict:
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "completed", resp.text
    return resp.json()


async def test_a_job_starts_only_after_the_human_confirms_exactly_that_job(make_harness, ssh):
    h = await make_harness(extra_tools=[darwin_jobs_tool(ssh.runner())])
    alice = await h.user("alice")
    await h.grant(alice, CAPABILITY)

    h.model.push(ask(CAPABILITY), call(TOOL, "overview"), call(TOOL, "submit_job", args=JOB))
    paused = pending_of(await h.submit(alice, "run the 1 s deadline test"))
    # Reading needed no question. Starting did, and the card shows the exact job.
    assert ssh.requests == [["overview"]]
    assert paused["pending"]["operation"] == "submit_job"
    assert paused["pending"]["risk_category"] == "consequential"
    assert paused["pending"]["arguments"] == JOB

    h.model.push(final("started"))
    completed(await h.confirm(alice, paused["task_id"], paused["confirmation_token"]))
    assert [words[:2] for words in ssh.requests] == [["overview"], ["submit", "deadline"]]
    assert JOB_ID in h.model.all_text()

    replay = await h.confirm(alice, paused["task_id"], paused["confirmation_token"])
    assert replay.status_code in (404, 409)
    assert len(ssh.requests) == 2


@pytest.mark.parametrize("operation, args", [("submit_job", JOB), ("cancel_job", {"job_id": JOB_ID})])
async def test_declining_sends_nothing(make_harness, ssh, operation, args):
    h = await make_harness(extra_tools=[darwin_jobs_tool(ssh.runner())])
    alice = await h.user("alice")
    await h.grant(alice, CAPABILITY)
    h.model.push(ask(CAPABILITY), call(TOOL, operation, args=args))
    paused = pending_of(await h.submit(alice))
    h.model.push(final("not done"))
    completed(await h.confirm(alice, paused["task_id"], paused["confirmation_token"], approve=False))
    assert ssh.calls == []


async def test_without_a_grant_even_reading_sends_nothing(make_harness, ssh):
    h = await make_harness(extra_tools=[darwin_jobs_tool(ssh.runner())])
    mallory = await h.user("mallory")
    h.model.push(call(TOOL, "overview"), ask(CAPABILITY))
    paused = pending_of(await h.submit(mallory))
    assert paused["pending"]["kind"] == "capability_activation"
    h.model.push(final("no access"))
    completed(await h.confirm(mallory, paused["task_id"], paused["confirmation_token"], approve=False))
    assert ssh.calls == []
    assert await h.rows(CapabilityGrant) == []


async def test_a_busy_server_is_reported_as_busy(make_harness, ssh):
    ssh.answer({"error": "job x is running; one job runs at a time", "code": "busy"}, code=2)
    h = await make_harness(extra_tools=[darwin_jobs_tool(ssh.runner())])
    alice = await h.user("alice")
    await h.grant(alice, CAPABILITY)
    h.model.push(ask(CAPABILITY), call(TOOL, "submit_job", args=JOB))
    paused = pending_of(await h.submit(alice))
    h.model.push(final("another job is running"))
    completed(await h.confirm(alice, paused["task_id"], paused["confirmation_token"]))
    assert "compute_busy" in h.model.all_text()
