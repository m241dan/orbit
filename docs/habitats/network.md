---
type: concept
title: Network modes and allowed hosts
description: The [habitats] network mode, open, allow-list or mirrors-only, and the rules in orbit.agent.domain.egress that choose the hosts each workspace's runs may reach, the runtimes' exact hosts, the https origin's host, open_network, and the fetch_blocked hosts fetch_page will refuse; the gateway's proxy applies them, as runs, checks, proofs and builds go through it on their run network with HTTPS_PROXY, HTTP_PROXY and NO_PROXY, quiet settings per runtime, mirror_env in mirrors-only, where a proposal naming a public host is refused.
covers:
  - src/orbit/agent/domain/egress.py
  - src/orbit/agent/domain/habitat_settings.py
  - src/orbit/agent/domain/run_proxy.py
  - src/orbit/agent/application/gateway_link.py
---

# Network modes and allowed hosts

While habitats are on, `[habitats] network` in your own `config.toml` (see
[Habitat settings](settings.md)) says what a workspace's runs may reach. The rules that choose
each workspace's hosts live in `orbit.agent.domain.egress`. The gateway's HTTPS proxy applies
them, each workspace's list told to it before every contained run, check, proof and build, as
the workspace opens and once the owner confirms new hosts, and refuses the rest with 403 (see
[The gateway](gateway.md#the-proxy)). Every contained run, check, proof and build goes through
it, as [Through the proxy](#through-the-proxy) says.

## The modes

`choose_egress` takes the settings, the workspace's id, its habitat record's `allowed_hosts`,
the host of its `origin` remote and the runtimes its roles use, and answers `EgressOpen`, any
host, or `EgressList`, a set of lowercase host names without a trailing dot, as `list_egress`
builds it:

| Mode | What runs may reach |
|---|---|
| `open`, the default | any host |
| `allow-list` | the runtimes' hosts, `public_registries`, the habitat's `allowed_hosts` and the `origin` host |
| `mirrors-only` | the runtimes' hosts, `mirror_hosts` and the `origin` host; the registries and the habitat's hosts are left out |

`open_network` lists workspaces, by id, kept `EgressOpen` in `allow-list`; in `mirrors-only` it's
ignored, and those workspaces get a list like any other. A repository's own config can't open its
network: these settings are only the machine's.

## The runtimes' hosts

`RUNTIME_HOSTS` names the hosts each runtime needs, allowed in every mode, for every runtime the
workspace's roles use:

- Claude Code (`claude`): `api.anthropic.com`, `platform.claude.com`.
- Kiro (`kiro`): `runtime.us-east-1.kiro.dev`, `q.us-east-1.amazonaws.com`,
  `management.us-east-1.kiro.dev`, `prod.us-east-1.auth.desktop.kiro.dev`, `app.kiro.dev`,
  `assets.app.kiro.dev`, `oidc.us-east-1.amazonaws.com`.

They're exact names, never wildcards: allowing `*.amazonaws.com` would open every bucket and
service under it to a prompt-injected run. A runtime orbit doesn't know brings no hosts.

## Matching a host

`is_allowed` lets any host through `EgressOpen`, and through `EgressList` only one it holds
exactly, in any case, a trailing dot ignored: `API.anthropic.com.` matches `api.anthropic.com`,
and `evil-api.anthropic.com` or `x.api.anthropic.com` doesn't.

## The origin's host

`find_remote_host` reads the host of the workspace's `origin` URL, as `git remote get-url origin`
gives it, only when it's `https`, with or without user info and port:
`https://user@gitlab.example.com:8443/x` gives `gitlab.example.com`. An SSH remote
(`git@github.com:a/b.git` or `ssh://…`), `http`, `file`, a local path or anything that isn't a
URL gives none, so a remote reached over SSH isn't reachable from runs.

## Blocked pages

`fetch_blocked` lists hosts `fetch_page` will refuse; `is_fetch_blocked` holds a host blocked
when it is an entry or ends in `.` and one, in any case: with `example.com` blocked,
`docs.example.com` is, and `notexample.com` isn't.

## Through the proxy

With habitats on, every container orbit starts for a run sits on its workspace's run network,
in every mode, `open` included: each turn's, each verification and check step's (see
[Verification steps](../verification/steps.md#in-the-habitat)) and each proof step's (see
[Building and proving habitats](building.md)). The run network has no route out but the
gateway, so `open` still reaches everything, only through the proxy.

Before each one starts, orbit asks the runner for the gateway (`GatewayLink.find_route`, in
`orbit.agent.application.gateway_link`), which tells it the workspace's list and answers its MCP
URL, and gives the container the variables `build_run_env` (in `orbit.agent.domain.run_proxy`)
makes of it:

- `HTTPS_PROXY` and `HTTP_PROXY`, `http://<gateway>:3128`, the gateway's host on its proxy port;
- `NO_PROXY`, the gateway's host, so the run reaches orbit's MCP relay directly;
- `https_proxy`, `http_proxy` and `no_proxy`, the same, which many tools read instead;
- in `mirrors-only`, `mirror_env`, such as `PIP_INDEX_URL = "https://pypi.example.com/simple"`;
  no mirror variable overrides the proxy's.

Each runtime is also kept quiet, so it asks no host beyond those it needs:

- Claude Code turns get `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `DISABLE_AUTOUPDATER=1` and
  `DISABLE_TELEMETRY=1` (`QUIET_ENV`);
- Kiro turns' `~/.kiro/settings/cli.json`, written fresh as a home file, holds
  `"telemetry.enabled": false` and `"app.disableAutoupdates": true` (`build_kiro_home_files`, in
  `orbit.agent.external.kiro_agents`).

A habitat's build runs the same way: the builder asks for the gateway first, so the workspace's
list is set, then has the runner build on the workspace's run network with those variables as
build arguments (see [The runner](runner.md#the-wire)). Proxy variables are predefined build
arguments, so every `RUN` step sees them; a `mirror_env` variable reaches a step only where the
Dockerfile declares it with `ARG`, as `ARG PIP_INDEX_URL`. The agent slice, orbit's own
Dockerfile, isn't built this way. A gateway the runtime refuses or fails fails the run, step or
build that asked for it; one that fails as the workspace opens or the owner confirms is recorded
on the span current, and the next run tells the gateway again.

In `mirrors-only`, a habitat proposal whose `allowed_hosts` names a host outside `mirror_hosts`,
matched as the proxy matches hosts, is refused rather than held for the owner's confirmation:
`Orbit refused your proposal: Only mirror hosts can be allowed while the network is
mirrors-only: pypi.org.` (see [The habitat builder](builder.md#how-a-proposal-is-taken)).
