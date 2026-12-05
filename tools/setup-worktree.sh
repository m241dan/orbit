#!/bin/sh
# Brings a worktree's environments in line with their lock files: Python's, then the web app's.
set -eu
uv sync --frozen
npm --prefix web ci
