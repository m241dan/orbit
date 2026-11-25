---
type: concept
title: Health checks
description: The /healthz and /readyz endpoints a service manager watches orbit serve with.
covers:
  - src/orbit/agent/domain/health.py
  - src/orbit/agent/external/control_plane.py
---

# Health checks

A service manager or container orchestrator can watch `orbit serve` on its
main port, without the token, with `GET /healthz` and `GET /readyz`; both answer in
`application/health+json`, and the status code is what counts:

| Path | Answer | When |
| --- | --- | --- |
| `/healthz` | 200 `{"status": "pass"}` | the server is running |
| `/readyz` | 200 `{"status": "pass"}` | it's serving, with the store open, the workspaces loaded and storage working |
| `/readyz` | 200 `{"status": "warn", "output": "read_only"}` | another orbit owns the repository of a workspace served, so it's read-only there |
| `/readyz` | 503 `{"status": "fail", "output": "starting"}` | it isn't accepting frontends yet |
| `/readyz` | 503 `{"status": "fail", "output": "shutting_down"}` | it's stopping |
| `/readyz` | 503 `{"status": "fail", "output": "storage_halted"}` | storage is halted until resumed |

They say nothing more: no version, paths or details. Under mTLS they answer without a client
certificate too, so a probe needs no secrets.

The [health checks and container hosting plan](../plans/00012-feature-health-and-container.md) records
why the status code is the contract and why read-only answers `warn` rather than failing.
