"""A stand-in for `ssh` in the DARWIN job tests (docs/34): an executable that records
how it was called and gives a prepared answer, or passes the request to DARWIN's real
`server/job.py gate`, exactly as the server's forced command would."""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

from server.execution.darwin_jobs import DarwinJobRunner, DarwinServer

JOBS = ("hello", "tests", "deadline", "quality", "capacity")

_SCRIPT = """#!{python} -I
import json, os, sys, time
from pathlib import Path
here = Path({here!r})
with (here / "calls").open("a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "env": sorted(os.environ)}}) + "\\n")
if {job!r}:
    env = {{"PATH": "/usr/bin:/bin", "HOME": str(here), "DARWIN_JOBS_ROOT": str(here / "jobs-root"),
           "DARWIN_JOBS_LAUNCHER": "local", "SSH_ORIGINAL_COMMAND": sys.argv[-1]}}
    os.execve(sys.executable, [sys.executable, "-I", {job!r}, sys.argv[-1] if sys.argv[-1] == "init" else "gate"], env)
answer = json.loads((here / "answer").read_text())
time.sleep(answer["sleep"])
sys.stderr.write(answer["stderr"])
sys.stdout.write(answer["stdout"])
sys.exit(answer["code"])
"""


class FakeSsh:
    def __init__(self, directory: Path, *, real_job: str = "") -> None:
        self.directory = directory
        self.path = directory / "ssh"
        self.path.write_text(_SCRIPT.format(python=sys.executable, here=str(directory), job=real_job),
                             encoding="utf-8", newline="\n")
        self.path.chmod(0o700)
        self.answer({})

    def answer(self, body: object, *, code: int = 0, stderr: str = "", sleep: float = 0) -> None:
        stdout = body if isinstance(body, str) else json.dumps(body)
        (self.directory / "answer").write_text(
            json.dumps({"stdout": stdout, "code": code, "stderr": stderr, "sleep": sleep}),
            encoding="utf-8", newline="\n")

    @property
    def calls(self) -> list[dict]:
        record = self.directory / "calls"
        return [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()] if record.exists() else []

    @property
    def requests(self) -> list[list[str]]:
        """What the server would be asked, as words."""
        return [shlex.split(call["argv"][-1]) for call in self.calls]

    def runner(self, *, jobs=JOBS, timeout: float = 30.0) -> DarwinJobRunner:
        return DarwinJobRunner(
            DarwinServer(host="192.0.2.10", user="darwin", identity_file="/keys/id", known_hosts_file="/keys/known",
                         port=2222, timeout_seconds=timeout, ssh=str(self.path)),
            jobs=jobs,
        )
