#!/bin/sh
# Brings a worktree's environments in line with their lock files: Python's, then the web app's,
# then the headless Chromium its browser tests run in, which goes where PLAYWRIGHT_BROWSERS_PATH says:
# in Orbit's habitat, the worktree's own web/node_modules.
set -eu
uv sync --frozen
npm --prefix web ci
npm --prefix web run e2e:browser
