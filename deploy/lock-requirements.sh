#!/bin/sh
# Rewrites deploy/requirements.lock: every package the server installs, at one
# version, with its hashes (docs/DEPLOYMENT.md §2). Run it after a dependency
# change in pyproject.toml or to take updates, then review the diff. Needs uv.
#
#   deploy/lock-requirements.sh                  # keep current versions where possible
#   deploy/lock-requirements.sh --upgrade        # take the newest allowed versions
set -eu
cd "$(dirname "$0")/.."
exec uv pip compile pyproject.toml deploy/requirements-build.in --extra memory \
    --universal --python-version 3.11 --generate-hashes --quiet \
    --custom-compile-command deploy/lock-requirements.sh \
    --output-file deploy/requirements.lock "$@"
