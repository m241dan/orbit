#!/bin/sh
# Brings a worktree's environments in line with their lock files: Python's, then the web app's,
# then the headless Chromium its browser tests run in, which ~/.cache/ms-playwright keeps, so only
# the first worktree downloads it.
set -eu
uv sync --frozen
npm --prefix web ci
npm --prefix web run e2e:browser
