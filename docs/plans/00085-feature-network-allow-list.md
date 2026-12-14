---
type: plan
title: Network allow-list requirements
status: in-progress
date: 2026-12-14
---

# Network allow-list requirements

The requirements for step 9 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code and spikes S2 (`00079-spike-s2-mcp-through-gateway.md`) and S5 (`00080-spike-s5-runtime-hosts.md`); this record stands without the design. Everything here runs only with `[habitats] enabled`; the default network mode stays `open` until step 11 makes `allow-list` the default.

## Goal

A prompt-injected run must not be able to send anything anywhere (design decisions 20, 29, 35, 37). Run containers already sit on an internal network with no route out (step 7); this step gives them one way out, the gateway's HTTPS proxy, which allows only the hosts their work needs, and gives roles with web access an Orbit tool, `fetch_page`, in place of the runtimes' own page fetching.

## Definition of done

With `[habitats] enabled` and `network = "allow-list"`:
- Inside a run, a request to an allowed host succeeds and to any other host fails; a refused host shows in telemetry with the run's task id. `network = "open"` behaves as before.
- In `mirrors-only`: a habitat build whose Dockerfile runs `pip install` succeeds through a mirror named in `mirror_env` and fails when it names `pypi.org` directly; a habitat change asking for a public host is refused, not offered.
- An agent's `fetch_page` returns a public page and logs it with the task id; `fetch_page` to `127.0.0.1`, a `10.x` address or `orbit-web` is refused; `WebFetch` from the same run is denied; in `mirrors-only` `fetch_page` is refused; with `fetch_blocked = ["example.com"]` it refuses `https://docs.example.com/` and a redirect that lands there, saying the owner blocked it.

## Settings

1. `[habitats]` gains `network` (`open`, `allow-list` or `mirrors-only`; default `open` until step 11), `public_registries` (default `["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "crates.io", "static.crates.io", "proxy.golang.org", "deb.debian.org", "packages.wolfi.dev"]`), `mirror_hosts` (default `[]`), `mirror_env` (default `{}`), `open_network` (workspace ids kept `open` in `allow-list`; ignored in `mirrors-only`) and `fetch_blocked` (default `[]`). A repository's own config can't open its network.

## What a run may reach

2. In `allow-list`: the runtime's hosts, `public_registries`, the habitat's `allowed_hosts` and the host of the repository's `origin` when it's an `https` URL. In `mirrors-only`: the runtime's hosts, `mirror_hosts` and the `origin` host; the registries and the habitat's hosts are ignored. In `open`: everything, through the proxy all the same.
3. The runtime's hosts, allowed in every mode (spike S5): Claude Code `api.anthropic.com`, `platform.claude.com`; Kiro `runtime.us-east-1.kiro.dev`, `q.us-east-1.amazonaws.com`, `management.us-east-1.kiro.dev`, `prod.us-east-1.auth.desktop.kiro.dev`, `app.kiro.dev`, `assets.app.kiro.dev`, `oidc.us-east-1.amazonaws.com`. Hosts match exactly, never by wildcard. Kiro's `eu-central-1` hosts are left out until a profile there needs them.
4. Only HTTPS through `CONNECT` is proxied; plain HTTP is refused. A git remote reached over SSH isn't reachable from runs. Over tunnelling SSH: out of scope until a repository needs it.

## The proxy

5. The gateway proxies `CONNECT` on a port of its own on each run network, beside its MCP relay. It knows which workspace a connection comes from by its source address's run network, and allows that workspace's list. A refusal answers `403`. Over identifying runs by a proxy credential: the per-workspace networks already tell them apart, and a credential could leak into logs.
6. Each refusal is reported to `orbit serve` (the gateway's upstream, on a path of its own, authenticated by a token Orbit gives the gateway at its start) with the source address and the host; Orbit maps the address to the container it started and records a telemetry event, `orbit.egress.refused`, with the workspace, task id, role and host. Over the gateway recording telemetry itself: the gateway knows no task.
7. Runs, verification and check steps and proofs get `HTTPS_PROXY` and `HTTP_PROXY` naming the gateway's proxy and `NO_PROXY` naming the gateway's MCP host, and sit on the workspace's run network in every mode. Claude Code runs also get `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `DISABLE_AUTOUPDATER=1` and `DISABLE_TELEMETRY=1`; Kiro's fresh `~/.kiro/settings/cli.json` sets `"telemetry.enabled": false` and `"app.disableAutoupdates": true`.

## Builds

8. Habitat builds, in every mode, run on the workspace's run network with the proxy passed as build arguments (`HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`), and in `mirrors-only` with `mirror_env` as build arguments too. Image pulls are the runner's Podman's own and don't go through the gateway; limiting them to `[images]` registries comes with step 11, when the runner owns its Podman's `registries.conf`.
9. In `mirrors-only`, a habitat proposal whose `allowed_hosts` names a host outside `mirror_hosts` is refused, not offered for confirmation.

## Web pages

10. With habitats enabled, Claude Code's `WebFetch` is denied in every run, and Kiro's `web_fetch`. Roles with `web = true` get Orbit's `fetch_page(url)` instead; `WebSearch` is unchanged (it runs inside the model call). Kiro's `web_search` runs in AWS, not from the client (spike S5), so it needs no host of its own.
11. `fetch_page` runs in `orbit serve`: GET only, `https` only, no cookies, credentials or headers from the run, at most 5 redirects each checked again, at most 2 MB read, HTML turned into Markdown, other text returned as is, anything else refused; the result is marked as untrusted page text. It refuses hosts that resolve to private, loopback, link-local or otherwise non-public addresses (checked after resolving, and the connection made to the address checked), the stack's own service names (`orbit`, `orbit-web`, `nginx`, `runner`, `podman-test` and the telemetry services), and hosts matching `fetch_blocked` (an entry matches the host or any host ending in `.` plus it), saying the owner blocked it. In `mirrors-only` it's off. Every call is a telemetry event with the task id and the URL.
12. HTML becomes Markdown with `markdownify` (MIT, with BeautifulSoup), a new dependency used only in `orbit.agent.external`. Over hand-written HTML stripping: agents read structure (headings, links, code) better.

## How it will be built

1. Write this record.
2. Add the network settings and the Domain rules choosing each workspace's allowed hosts (`orbit.agent.domain.egress`).
3. Add the gateway's `CONNECT` proxy with per-network lists and refusal reports.
4. Put runs, checks, proofs and builds behind the proxy, with the runtimes' quiet settings and `mirror_env`, and refuse public hosts in `mirrors-only` proposals.
5. Add `fetch_page` and deny the runtimes' own page fetching.
6. Prove the allow-list against real Podman, and mark this record done.

## Out of scope

- Limiting image pulls to `[images]` registries: step 11.
- Tunnelling SSH git remotes.
