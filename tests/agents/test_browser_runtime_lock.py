"""The Browser Use image lock honours its security overrides (2026-12-10).

`runtime/browser_use/overrides.txt` replaces transitive pins of
browser-use==0.13.10 that carry known advisories. The image installs
`requirements.lock` with `--no-deps --require-hashes`, so the lock is exactly
what runs. These pin that a regenerated lock cannot quietly fall back below an
override, that every locked package is hash-pinned, and that browser-use itself
stays the version the registry and the entrypoint were written for.

Read statically, so it runs everywhere; the image build and smoke test are
`.github/workflows/runtime-image.yml`, and the advisory audit is
`.github/workflows/security-scan.yml`.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from server.agents.registry.runtimes import BROWSER_USE_RUNTIME

RUNTIME = Path(__file__).resolve().parents[2] / "runtime" / "browser_use"
_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s\\;]+)")


def _locked() -> dict[str, Version]:
    pins: dict[str, Version] = {}
    for line in (RUNTIME / "requirements.lock").read_text(encoding="utf-8").splitlines():
        if match := _PIN.match(line):
            pins[canonicalize_name(match[1])] = Version(match[2])
    return pins


def _overrides() -> list[Requirement]:
    lines = (RUNTIME / "overrides.txt").read_text(encoding="utf-8").splitlines()
    return [Requirement(line.strip()) for line in lines if line.strip() and not line.lstrip().startswith("#")]


def test_the_lock_is_non_empty_and_every_entry_is_hash_pinned():
    text = (RUNTIME / "requirements.lock").read_text(encoding="utf-8")
    entries = re.split(r"\n(?=[A-Za-z0-9])", text.strip())
    assert len(entries) == len(_locked()) > 50
    for entry in entries:
        assert "--hash=sha256:" in entry, entry.splitlines()[0]


@pytest.mark.parametrize("override", _overrides(), ids=lambda r: r.name)
def test_every_override_is_what_the_lock_installs(override: Requirement):
    locked = _locked()
    name = canonicalize_name(override.name)
    assert name in locked, f"{override.name} is overridden but not in the lock"
    assert locked[name] in override.specifier, f"{override.name}=={locked[name]} is outside {override.specifier}"


def test_browser_use_is_the_version_the_registry_names():
    assert BROWSER_USE_RUNTIME.version_pin == "browser-use==0.13.10"
    assert _locked()["browser-use"] == Version("0.13.10")
    requirements_in = (RUNTIME / "requirements.in").read_text(encoding="utf-8").split()
    assert requirements_in == ["browser-use==0.13.10"]
