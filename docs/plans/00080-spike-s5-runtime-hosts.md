---
type: plan
title: Spike S5, the hosts agents need
status: in-progress
date: 2026-12-14
---

# Spike S5, the hosts agents need

Spike S5 of the Habitat Builder design (`.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`; this record stands without it): which hosts Claude Code and Kiro reach, and whether they go through a proxy named by `HTTPS_PROXY`. Step 9 (network allow-list) follows its result. It changes no code.

## Why

- **Decision 20.** Once step 9 lands, a run's network is default-deny with an allow-list: the runtime's model API hosts, the public package registries, the habitat's own hosts and the git remote. The runtime's hosts stay allowed in every mode, since agents can't work without them.
- **Decision 29.** The gateway proxies HTTPS for runs; runs get it as `HTTPS_PROXY`. A runtime that ignores the variable, or pins certificates a proxy would break, needs another way out.

## Questions

1. **Hosts.** Which hosts does each runtime (Claude Code and Kiro, at the versions Orbit's `orbit-tools` stage pins) reach: model API, authentication and token refresh, telemetry and error reporting, update checks, feature flags, anything else? Which of them can be turned off by settings or environment (such as `DISABLE_AUTOUPDATER`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`, Kiro's telemetry settings), and what does each runtime do when one is refused: fail, retry, or carry on?
2. **Proxy.** Does each runtime send its traffic through `HTTPS_PROXY` (an HTTP `CONNECT` proxy), honour `NO_PROXY`, and work with a proxy that only tunnels (no TLS interception)? Does any part of it (a bundled helper, Node's fetch, a native module) bypass the proxy?
3. **Search.** Does Kiro's `web_search` call out from the client, and to which host, or run inside the model service?

## Method

- Observed: each runtime runs in a container on an internal network of the test Podman (`podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, `PODMAN_USERNS` unset, a `HOME` and `XDG_RUNTIME_DIR` the client owns, bind sources under `$ORBIT_TEST_SCRATCH`, everything labelled `orbit.test=spike-s5` and removed at the end), whose only way out is a logging `CONNECT` proxy container that records each host asked for. Commands that need no login are run (`--version`, start-up, `claude -p` and Kiro's chat without credentials, MCP listing); what they reach before and after failing to authenticate is recorded.
- Documented: the vendors' own network requirements pages (for example Anthropic's list of domains for corporate networks, Kiro's documentation) fill in what a logged-in turn reaches, each marked as documented, not observed.
- No credential, token or login of the owner's is copied into any container or this record. Runtimes come from an image built from the `orbit-tools` stage of `deploy/Containerfile`.
- Scripts used stay out of the repository; the commands that matter are quoted in the results.

## Fallback

If a runtime won't go through a proxy, allow it by IP ranges on the internal network instead.

## Results

Not yet run.
