---
type: plan
title: Spike S5, the hosts agents need
status: done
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

Run by orbit's coder on 2026-12-14 against the test Podman. What a runtime reaches without a login was observed; what a logged-in turn reaches comes from the vendors' pages and is marked documented.

### Result

**Hosts:** without a login, Claude Code reaches only `api.anthropic.com` from `claude -p` and `claude mcp list`, and at interactive start-up also `platform.claude.com` and `raw.githubusercontent.com` (the changelog). Kiro reaches `cognito-identity.us-east-1.amazonaws.com`, `client-telemetry.us-east-1.amazonaws.com` and, for its device-flow login, `oidc.us-east-1.amazonaws.com`. Anthropic's and Kiro's pages add the hosts of a logged-in turn: for Claude Code `api.anthropic.com` (model, feature flags, telemetry, WebFetch's domain check), `platform.claude.com` and `claude.ai` (sign-in and token refresh); for Kiro `runtime.us-east-1.kiro.dev`, `q.us-east-1.amazonaws.com`, `management.us-east-1.kiro.dev`, `prod.us-east-1.auth.desktop.kiro.dev` and `app.kiro.dev`. Everything else seen can be turned off: `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` stops the changelog and all of `claude -p`'s unauthenticated traffic, and Kiro's `telemetry.enabled` set to `false` in `~/.kiro/settings/cli.json` before the first start stops all of its unauthenticated traffic. Both runtimes carry on when a host is refused: same output, same exit status, no retries seen and no delay. **Proxy:** both send every TCP connection through `HTTPS_PROXY` as an HTTP `CONNECT`, honour `NO_PROXY`, and work through a proxy that only tunnels, with replies coming back through the tunnel. Tracing every `connect()` found no bypass in either. **Search:** Kiro's `web_search` runs in AWS, not from the client: Kiro's page says so, and the binary shows the tool calling the service's `InvokeMCP` operation. It wasn't observed, as that needs a login.

### Host

- Orbit's container: Ubuntu 26.10, uid 1001.
- Test Podman: `podman-remote` 5.8.6 client, server 5.6.2, rootful, `netavark` networking, storage driver `overlay` (spike S4 has the rest).
- Runtimes: Claude Code 2.1.304 and kiro-cli 2.32.0 (the musl build), as `deploy/Containerfile`'s `orbit-tools` stage pins them, from `podman-remote build --target orbit-tools --label orbit.test=spike-s5 -t localhost/s5-tools:1`. A second image on top of it added `strace` and `procps`, to trace connections.
- Network: an internal network, `podman-remote network create --internal --label orbit.test=spike-s5 s5-internal`. A container on it couldn't resolve or reach any outside host (`curl: (6) Could not resolve host: api.anthropic.com`). Its only way out was `s5-proxy`, a container on both `s5-internal` and the default `podman` network, running a 60-line asyncio `CONNECT` proxy on `python:3.14-slim` that logged each host asked for, whether it was allowed, and the bytes each way when a tunnel closed. It took an allow-list for the refusal tests, answering `403` to anything else, and refused plain HTTP. With two networks, the proxy's resolver order varied and the internal network's DNS answered NXDOMAIN for outside names, so the proxy was given a `resolv.conf` naming only the default network's resolver.
- Every runtime ran as uid 1000 with a fresh `tmpfs` home, so no login of any kind was present:

```sh
podman-remote --url "$ORBIT_TEST_CONTAINER_HOST" run --rm -i --label orbit.test=spike-s5 \
  --network s5-internal --cap-add SYS_PTRACE --tmpfs /home/agent:rw,exec,mode=1777 \
  -e HOME=/home/agent --user 1000:1000 -e HTTPS_PROXY=http://s5-proxy:3128 localhost/s5-tools-strace:1 \
  strace -f -qq -e trace=connect -o /home/agent/st claude -p hi
```

  Interactive start-ups ran under `script -qfec "<command>"` for 25 s with `TERM=xterm`. Each run first asked the proxy for `mark-<name>.invalid`, so its lines in the proxy's log could be told apart. Every `connect()` in the trace that wasn't to the proxy (port 3128) or the network's DNS (port 53) would have been a bypass. No credential, token or login was copied anywhere. Kiro's device-flow login was started only to see where it asks for a code, and its code was left unused.
- Everything was removed at the end: the containers, `s5-internal`, both images and their build layers, and the proxy's files under `$ORBIT_TEST_SCRATCH`. The test Podman was left with the images, networks and no containers it had before.

### 1. Hosts

**Claude Code 2.1.304, observed without a login.** `claude -p hi` prints `Not logged in · Please run /login` and exits 1 in about a second, after two tunnels to `api.anthropic.com` (one sent 225 KB up, the other 1.9 KB). `claude mcp list` makes one. `claude --version` makes none. Interactive `claude` shows its welcome and theme screens, and in 25 s reaches:

```text
02:06:50 CONNECT raw.githubusercontent.com:443 OK
02:06:50 CONNECT api.anthropic.com:443 OK
02:06:50 CLOSED raw.githubusercontent.com:443 up 1812 down 544476
02:06:50 CONNECT platform.claude.com:443 OK
02:07:00 CONNECT api.anthropic.com:443 OK
02:07:15 CONNECT api.anthropic.com:443 OK
```

| Setting | `claude -p hi` | interactive start-up |
| --- | --- | --- |
| none | `api.anthropic.com` ×2 | `raw.githubusercontent.com`, `platform.claude.com`, `api.anthropic.com` ×3 (at start, 10 s, 25 s) |
| `DISABLE_TELEMETRY=1` | `api.anthropic.com` ×1 | `raw.githubusercontent.com`, `platform.claude.com`, `api.anthropic.com` ×1 |
| `DISABLE_ERROR_REPORTING=1`, `DISABLE_AUTOUPDATER=1` or `CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY=1` | unchanged | unchanged |
| `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` | nothing | `api.anthropic.com`, `platform.claude.com` |

So `DISABLE_TELEMETRY` stops the periodic event uploads, and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` also stops the changelog and the one remaining unauthenticated `-p` call, which Anthropic's page suggests is the feature-flag fetch. The tunnel shows only hosts, not paths, so which call is which is inferred from what each setting removes.

**Claude Code, documented.** [Network access requirements](https://code.claude.com/docs/en/network-config) lists as required `api.anthropic.com` ("Claude API requests, including the WebFetch domain safety check, feature flag fetches, and telemetry event logging"), `claude.ai` (account authentication), `platform.claude.com` (Console sign-in, and "OAuth token exchange, refresh, and revocation also go to this host for claude.ai accounts"), `claude.com`, and sign-in helpers (`sso.claude.com`, `hcaptcha.com`, `challenges.cloudflare.com`). It lists as optional `downloads.claude.ai` (installer, auto-updater, update checks, plugins), `storage.googleapis.com`, `raw.githubusercontent.com` (the changelog, "fetched at interactive startup when the cache is stale"), `api.github.com`, `github.com`, `registry.npmjs.org`, `mcp-proxy.anthropic.com` (claude.ai MCP connectors, off with `ENABLE_CLAUDEAI_MCP_SERVERS=false`), `http-intake.logs.us5.datadoghq.com` (telemetry, off with `DISABLE_TELEMETRY`) and `browser-intake-us5-datadoghq.com` (error reports, off with `DISABLE_ERROR_REPORTING`). Neither Datadog host was seen without a login. [Environment variables](https://code.claude.com/docs/en/env-vars) and [Data usage](https://code.claude.com/docs/en/data-usage) say `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` opts out of "all non-essential traffic, including surveys" (feature flags included, which "can make Remote Control unavailable"), but "doesn't affect the WebFetch check or official plugin marketplace auto-install"; `DISABLE_TELEMETRY` also stops feature flags; `DISABLE_AUTOUPDATER=1` stops background updates and `DISABLE_UPDATES=1` all updates; and these variables are on when set to any non-empty value, `0` included. WebFetch sends the hostname to `api.anthropic.com` for a blocklist check (off with `skipWebFetchPreflight: true`) and fetches the page from the client. WebSearch uses "Anthropic's web search backend", not a host the client calls ([Tools reference](https://code.claude.com/docs/en/tools-reference)).

**Kiro CLI 2.32.0, observed without a login.** `kiro-cli chat --no-interactive hi` fails at once (`Failed to open browser for authentication`), `kiro-cli whoami` prints `Not logged in`, and `kiro-cli mcp list` says `You are not logged in`. Each first reaches `cognito-identity.us-east-1.amazonaws.com` (2.8 KB up, 8 KB down, an anonymous telemetry identity) and then `client-telemetry.us-east-1.amazonaws.com`. `kiro-cli --version` reaches nothing. `kiro-cli login --use-device-flow`, choosing Builder ID, reaches `oidc.us-east-1.amazonaws.com` and shows a code to confirm at `https://view.awsapps.com/start/#/device?user_code=…` (that page is the user's browser's, not the CLI's). `kiro-cli settings telemetry.enabled false` itself sends one last event, to `telemetry.us-east-1.kiro.dev`, so the setting is best written before the first start:

```sh
mkdir -p ~/.kiro/settings && echo '{"telemetry.enabled": false}' > ~/.kiro/settings/cli.json
kiro-cli chat --no-interactive hi; kiro-cli whoami   # the proxy logged nothing
```

**Kiro, documented.** [Firewalls](https://kiro.dev/docs/privacy-and-security/firewalls/) lists `app.kiro.dev`, `eu-central-1.app.kiro.dev` and `assets.app.kiro.dev` as "required by all Kiro products (IDE, CLI, and Web)", and in a table headed for the IDE `prod.us-east-1.auth.desktop.kiro.dev` (token exchange and refresh), `runtime.us-east-1.kiro.dev` (the Kiro service), `management.us-east-1.kiro.dev`, `telemetry.us-east-1.kiro.dev`, and `q.us-east-1.amazonaws.com`, of which "you must still allowlist them alongside the runtime, management, and telemetry endpoints" (and the `eu-central-1` twins). Google and GitHub sign-in need `cognito-identity.us-east-1.amazonaws.com` and, for GitHub, `*.awswaf.com`. IAM Identity Center needs `oidc.<region>.amazonaws.com` and the portal's hosts. The page doesn't list `client-telemetry.us-east-1.amazonaws.com` or `prod.download.cli.kiro.dev`, though the CLI uses both (the second for its updates; both hosts and `q.us-east-1.amazonaws.com`, `runtime.*.kiro.dev` and `prod.us-east-1.auth.desktop.kiro.dev` are among the URLs in `kiro-cli-chat`). [Settings](https://kiro.dev/docs/reference/settings/) documents `telemetry.enabled`, `codeWhisperer.shareCodeWhispererContentWithAWS` and `app.disableAutoupdates` (lowercase `true` or `false` only), no environment variable for any of them, and that transient failures "are retried automatically with backoff".

**When a host is refused.** With the proxy allowing only `api.anthropic.com`, interactive `claude` still showed its welcome screen after `platform.claude.com` and `raw.githubusercontent.com` were refused once each, without retrying them in 25 s. With `api.anthropic.com` refused too, it still did. `claude -p` gave the same message and exit status whether its host was reachable or not (with no proxy set it made 12 DNS lookups and gave up). With only `oidc.us-east-1.amazonaws.com` allowed, Kiro's `whoami` and `chat` gave their usual output within a second, after `cognito-identity` was refused, and didn't then try `client-telemetry`. What a logged-in turn does when its model host is refused wasn't seen; Kiro's page says it retries with backoff.

### 2. Proxy

- **`HTTPS_PROXY`.** Every TCP connection either runtime made went to the proxy. The traces held only `connect()`s to the proxy and to the network's DNS, in every run above: Claude Code's single binary (its own runtime, its feature-flag and telemetry calls, its changelog fetch) and Kiro's static binary (Cognito, telemetry, OIDC). Claude Code also honours lowercase `https_proxy` alone, as [Network configuration](https://code.claude.com/docs/en/network-config) says, where it also says SOCKS isn't supported.
- **`NO_PROXY`.** With `NO_PROXY=api.anthropic.com`, Claude Code asked the proxy for nothing and tried to resolve the host itself (6 DNS lookups, no proxy `connect()`). With `NO_PROXY=.amazonaws.com`, Kiro likewise made no proxy `connect()`. Both honour it, suffixes included.
- **A tunnelling proxy.** The proxy only relayed bytes. Replies came back through every tunnel (544 KB of changelog, Cognito's 8 KB, Kiro's device code), so TLS was completed end to end and neither runtime pinned anything a tunnel would break. Neither vendor documents pinning. Anthropic's page says TLS-inspecting proxies work if their root is trusted (`NODE_EXTRA_CA_CERTS`), and Kiro's [TLS inspection](https://kiro.dev/docs/enterprise/tls-inspection/) page notes inspecting proxies that reset its post-quantum key exchange; neither matters to a proxy that doesn't inspect.
- **Not seen.** Kiro extracts and runs a `node` and its `kas` packages only once logged in (spike S4), so whether those honour the proxy wasn't observed. Kiro's [web tools](https://kiro.dev/docs/tools/web/) page says `web_fetch` "honors standard proxy environment variables (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY`)". Claude Code's MCP servers and the tools an agent runs are separate processes, which inherit the variables but may or may not honour them.

### 3. Kiro's `web_search`

Not observed, as a search needs a login. Kiro's [Privacy and security](https://kiro.dev/docs/privacy-and-security/) page says "the query is processed within AWS infrastructure. Importantly, search queries are not sent to a third-party search engine or routed outside AWS." The `kiro-cli-chat` binary agrees: beside `web_search.rs` it holds `Failed to invoke MCP` and `Searching the web for:`, and its streaming client, `amzn-codewhisperer-streaming-client`, has an `invoke_mcp` operation (`CodeWhispererStreaming.InvokeMCP`). So the search is a call to Kiro's own service host, which a run already needs, and adds no host to allow. `web_fetch` is different: it "runs from your machine" in CLI sessions, so it reaches whatever site it's asked for, through the proxy.

### Hosts per runtime

| Runtime | Host | What for | Observed or documented | Can be turned off (how) | What happens when refused |
| --- | --- | --- | --- | --- | --- |
| Claude Code | `api.anthropic.com` | model API, feature flags, telemetry events, WebFetch's domain check | observed (flags, telemetry, unauthenticated); documented (model, WebFetch check) | no; its telemetry with `DISABLE_TELEMETRY=1`, its flags with `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, the WebFetch check with `skipWebFetchPreflight: true` | without a login it carries on; a turn can't work |
| Claude Code | `platform.claude.com` | Console sign-in, OAuth token exchange and refresh | observed at interactive start-up; documented | no | start-up carries on; refresh not seen |
| Claude Code | `claude.ai`, `claude.com`, `sso.claude.com`, captcha hosts | interactive sign-in | documented | not needed once logged in with a token | not seen |
| Claude Code | `raw.githubusercontent.com` | changelog at interactive start-up | observed; documented | yes, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` | carries on, no retry |
| Claude Code | `downloads.claude.ai`, `storage.googleapis.com` | updates, plugins | documented | yes, `DISABLE_AUTOUPDATER=1` (`DISABLE_UPDATES=1` for all updates) | not seen |
| Claude Code | `http-intake.logs.us5.datadoghq.com`, `browser-intake-us5-datadoghq.com` | telemetry, error reports | documented | yes, `DISABLE_TELEMETRY=1`, `DISABLE_ERROR_REPORTING=1` | not seen |
| Claude Code | `mcp-proxy.anthropic.com` | claude.ai MCP connectors | documented | yes, `ENABLE_CLAUDEAI_MCP_SERVERS=false` | not seen |
| Kiro | `runtime.us-east-1.kiro.dev`, `q.us-east-1.amazonaws.com`, `management.us-east-1.kiro.dev` | Kiro service (model, `web_search`), configuration | documented | no | retried with backoff (documented) |
| Kiro | `prod.us-east-1.auth.desktop.kiro.dev`, `app.kiro.dev`, `assets.app.kiro.dev` | token exchange and refresh; the app hosts "required by all Kiro products (IDE, CLI, and Web)" | documented | no | not seen |
| Kiro | `oidc.us-east-1.amazonaws.com` | Builder ID and Identity Center login (device flow) | observed | only needed to log in | not seen |
| Kiro | `cognito-identity.us-east-1.amazonaws.com` | telemetry identity; Google and GitHub sign-in | observed; documented | telemetry use, yes: `telemetry.enabled` false in `~/.kiro/settings/cli.json` | carries on at once, skips telemetry |
| Kiro | `client-telemetry.us-east-1.amazonaws.com`, `telemetry.us-east-1.kiro.dev` | telemetry | observed | yes, `telemetry.enabled` false | carries on |
| Kiro | `prod.download.cli.kiro.dev` | CLI updates | in the binary, not seen | yes, `app.disableAutoupdates` true | not seen |

### Recommendation for step 9

- **Hosts to allow in every mode.** Claude Code: `api.anthropic.com` and `platform.claude.com` (token refresh). `claude.ai` is needed only for an interactive browser sign-in, which runs don't do. Kiro: `runtime.us-east-1.kiro.dev`, `q.us-east-1.amazonaws.com`, `management.us-east-1.kiro.dev`, `prod.us-east-1.auth.desktop.kiro.dev`, `app.kiro.dev` and `assets.app.kiro.dev` (Kiro's Firewalls page calls them required by the CLI too, and no logged-in turn was seen to show otherwise), plus `oidc.us-east-1.amazonaws.com` if Builder ID or Identity Center tokens are refreshed through it, and the `eu-central-1` twins (`eu-central-1.app.kiro.dev` among them) when a profile lives there. Allow by exact host, not `*.amazonaws.com`, which would open all of AWS.
- **Environment for runs.** Claude Code: `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` (it covers telemetry, error reports, feature flags, surveys and the changelog), with `DISABLE_AUTOUPDATER=1` and `DISABLE_TELEMETRY=1` beside it to say so explicitly. Set them to `1`, never `0`, since any non-empty value turns them on. Kiro has no environment variables for this: write `{"telemetry.enabled": false, "app.disableAutoupdates": true}` to `~/.kiro/settings/cli.json`, which decision 21 already writes fresh each turn, before kiro-cli starts. Don't use `kiro-cli settings` to do it, as that command reports itself first.
- **The proxy holds.** Both runtimes send everything through `HTTPS_PROXY` as `CONNECT`, honour `NO_PROXY`, and work through a tunnel without TLS interception, so the gateway can enforce the allow-list by the `CONNECT` host. The IP-range fallback isn't needed. Set `NO_PROXY` for the gateway's own MCP host (spike S2) and nothing outside the run's network. Because a refused host doesn't break either runtime, the gateway can refuse with a plain `403`.

### Not covered

- A logged-in turn of either runtime: what it reaches beyond the documented hosts, whether token refresh goes where the pages say, what happens when the model host is refused mid-turn, and whether Kiro's extracted `node` and `kas` packages honour the proxy. Nothing of the owner's could be used for it.
- Paths and payloads inside the tunnels, so which `api.anthropic.com` call is telemetry and which is feature flags is inferred from the settings that remove them.
- Plain HTTP (`HTTP_PROXY`): the proxy refused it, and neither runtime asked for it.
- MCP servers and tools an agent runs (git, package managers): they inherit the variables, and each honours them or not on its own.
- Kiro's `web_search` traffic itself (documented and read from the binary, not observed).
