---
type: plan
title: Web frontend requirements
status: done
date: 2026-12-05
---

# Web frontend requirements

The requirements agreed for orbit's web frontend: a browser app with everything the TUI does, run
in its own container and connected to an `orbit serve`. The tasks below build it, in phases.

## Goal

A web app that does everything the TUI does, run as its own process or container and joined to
a running `orbit serve` over the network. The first use is local: no login in the browser, with
the user reaching it through an SSH tunnel to its port on the server's loopback.

**Done** when:

1. `podman-compose up -d` starts an `orbit-web` container beside `orbit`, and after
   `ssh -L 8433:127.0.0.1:8433 server`, `http://localhost:8433/` shows orbit connected to that
   `orbit serve`.
2. Every behaviour in `docs/tui/keys.md` and the TUI's area of the docs bundle can be done in
   the browser, by mouse and by key, with the alternates in decision 14 for keys browsers
   reserve.
3. The same image runs alone, `podman run`, against any `orbit serve` given by URL, token file
   and CA; and `orbit web` runs it on a machine without containers.

## Shape

1. A native web UI in TypeScript that speaks orbit's protocol over a WebSocket (over serving the
   Textual TUI in the browser with textual-serve: parity would come free but it isn't a web app;
   over rendering `orbit.tui.view`'s models to HTML from Python: still rebuilds every widget,
   and ties the browser to a server-side session).
2. A relay, `orbit web`, in a new Python package `orbit.web`, serves the built app and relays
   each browser WebSocket to the control plane, showing it the token or client certificate and
   verifying its TLS exactly as `orbit chat --connect` does (over changing `orbit serve`'s
   authentication so browsers connect to it directly: browsers can't send `Authorization` on a
   WebSocket upgrade, and it would weaken the server's auth for every frontend).
3. The relay is transparent: it passes text frames both ways untouched, one upstream WebSocket
   per browser WebSocket, with no message limit of its own (the control plane enforces its own);
   the browser does the protocol, the handshake and reconnecting (over a relay that speaks the
   protocol itself: a second client to keep in step, for no gain).
4. `orbit web` never runs a control plane of its own: it joins the one `--connect` or `--remote`
   names, or else the `orbit serve` running here as `orbit chat` finds it, and exits with status
   2 when there's none (over running one in-process as `orbit chat` does: the web app's job is
   joining a server).
5. `orbit web` takes `orbit chat`'s joining flags (`--connect`, `--remote`, `--token-file`,
   `--ca`, `--cert`, `--key`, `--config-dir`, `--state-dir`), refusing their bad combinations
   with the same messages and status 2, plus `--listen HOST:PORT` (default `127.0.0.1:8433`),
   `--allow-host NAME` (repeatable) and `--assets DIR` (default: the package's built
   `orbit/web/assets`).

## Browser access and safety

6. No login in the browser (the first use is local, through an SSH tunnel).
7. The relay answers only requests whose `Host` names loopback (`localhost`, `127.0.0.1`,
   `[::1]`, any port) or a name given with `--allow-host`; any other gets HTTP 403. A WebSocket
   upgrade must also carry an `Origin` of the same host and port as its `Host`, else HTTP 403
   (over no checks: any web page the user opens could drive orbit through the relay, and DNS
   rebinding defeats a loopback-only listen).
8. `--listen` may name any address; `docs/serving/orbit-web.md` warns that the app has no login,
   so beyond loopback anyone who can reach the port and send a loopback `Host` drives orbit
   (over refusing non-loopback addresses: the container must listen on all its addresses).

## The relay's wire

9. Paths: `GET /ws` is the WebSocket; `GET /config.json` answers
   `{"url": "<control plane URL>", "version": "<orbit version>"}`; `GET /healthz` answers 200
   `{"status": "pass"}`; any other `GET` serves the file under the assets directory, `/` serving
   `index.html`, with a path escaping the directory or naming no file answered 404; other methods
   405. `index.html` is sent `Cache-Control: no-cache`, files under `assets/` (Vite's hashed
   names) `max-age=31536000, immutable`.
10. Upstream failures close the browser's WebSocket with the relay's own codes, written once in
    `orbit.web.closes` and mirrored in `web/src/link/closes.ts`, held equal by a test:
    `TOKEN_REFUSED_CLOSE = 4401` (the control plane turned the token away, or it can't be read;
    the reason is the message `orbit chat` shows, cut to fit a close frame), `HANDSHAKE_REFUSED_CLOSE
    = 4403` (the connection can't be made safely; the reason is the message from `orbit.client`,
    cut to fit a close frame), and
    `UNREACHABLE_CLOSE = 4502` (the control plane couldn't be reached, or the upstream closed with
    no close frame; reason `control plane unreachable`). An upstream close frame is passed to the
    browser with its code and reason as they were. A close frame's reason holds at most 123
    bytes, and most token and handshake messages are longer once their path or URL is filled in,
    so every reason is cut to fit, ending in `…`: the browser gets the opening sentence and often
    loses the fix (over the full message, which a close frame can't carry).
11. The browser says it has connected before with `/ws?linked=1`, which the relay passes to
    `orbit.client`'s `open_connection(linked=...)`, so a server closing before answering is taken
    as a TLS problem only before the first connection, as `orbit chat` takes it.
12. The relay reads the token file afresh for each upstream connection, so a rotated token is
    used on the next one; one that can't be read when `orbit web` starts exits with status 2.

## The web app

13. Stack: TypeScript (strict), React 19, Vite, Vitest with Testing Library and jsdom, and Biome
    for lint and format, in `web/` with its own `package.json` and `package-lock.json` (over a
    framework-free app: the TUI's many windows and modals want components; over ESLint and
    Prettier: two tools where Biome is one). Playwright (`@playwright/test`, exact-pinned) runs
    browser tests in headless Chromium only, in `web/e2e/`: user journeys written against what a
    user sees (roles, labels, text), against a scripted control plane that answers the page's
    `/config.json` and WebSocket as the protocol says (over driving a real `orbit web` and orbit
    in every journey: a script makes each journey's events, refusals and closes exact).
14. Keys: the TUI's keys, as `docs/tui/keys.md` lists them, but for the three browsers keep for
    themselves: `ctrl+t` is `alt+t`, `ctrl+w` is `alt+w`, `ctrl+n` is `alt+n`. Every action also
    has a button or menu item, and the footer shows the keys of the focused window as the TUI's
    does.
15. Layout follows the TUI's: the tab strip and conversation on the left, the sidebar (task
    list, agents, panels) on the right, the prompt at the bottom, modals over it all, in a dark
    theme.
16. The protocol's TypeScript types are generated from `schema/protocol.schema.json` with
    json-schema-to-typescript into `web/src/protocol/generated.ts`, committed; a check fails when
    it differs from what the schema generates (over hand-written types: they'd drift from the
    models).
17. The app sends `Hello` with `client` `orbit-web <version>` (the version from `/config.json`)
    and reconnects as `orbit chat --connect` does (`docs/serving/connecting.md`): backoff from half a
    second doubling to ten, jitter half; `Hello` again with `since` the last `seq`; the last
    `Attach` again (or the session the last `Snapshot` showed); the last `Watch` unless it
    watched nothing; "Reconnecting to <url>…" by the prompt; commands refused with "Not
    connected" meanwhile; after two minutes the modal "Lost the control plane at <url>" with "Keep
    trying" and "Disconnect"; on 1001 "The control plane stopped" at once, "Keep trying"
    preselected; on 4401, 4403, 1000 or 1009 no retry, a modal with the reason. Since the
    reason of 4401 and 4403 is cut (decision 10), the modal shows the app's own fixed advice
    beside it: for 4401, check the token file `orbit web` reads; for 4403, check the URL and the
    TLS options given to `orbit web`. "Disconnect"
    closes the link and shows a page with a "Reconnect" button, in place of the TUI's "Quit".
18. Each browser tab is a connection of its own, as each chat is.
19. Built assets go to `src/orbit/web/assets/` (git-ignored); `orbit web` with no built assets
    exits with status 2 saying to run `npm --prefix web ci` and `npm --prefix web run build`, or
    pass `--assets`.
20. The task list, when it lands, numbers rows by task id and indents fix tasks under the task
    they fix showing their own id, as `docs/plans/00061-bugfix-task-ids.md` decides.
21. Starting a batch reads the batch file and its repository list chosen in the browser,
    refusing relative and `~` entries, as the browser's files carry no server path (over asking
    for paths on the server's host: the files usually live with the user).

22. The web app differs from the TUI only where the browser forces it (the `alt` keys for
    `ctrl+t`, `ctrl+w` and `ctrl+n`, Disconnect and Reconnect in place of Quit, the browser's
    clipboard, batch files chosen in the browser, no path box in the workspace picker), by mouse
    affordances that do exactly what a TUI key does where it works, and by refusing locally with
    the backend's own words (over identical behaviour everywhere: a browser has a mouse and no
    terminal). Each concept in `docs/web/` lists its differences, each with its reason.

## Checks

23. `.orbit/config.toml`'s `[setup]` runs `sh tools/setup-worktree.sh` (`uv sync --frozen`, then
    `npm --prefix web ci`), watching `uv.lock` and `web/package-lock.json`; new task checks, each
    with `paths = ["web/**", "schema/**"]`: `Web lint (Biome)`, `Web types (tsc)`, `Web protocol
    types`, and `Web tests with 100% coverage` (Vitest, at most 4 workers); the Lizard step also
    covers `web/src` (Lizard 1.24 parses `.ts` and `.tsx`).
24. A `[[skills]]` entry maps `web` to `application`.
25. The browser tests, `Web browser tests (Playwright)` (`npm --prefix web run e2e`), are a task
    check for changes under `web/` or `schema/`, now that Chromium's libraries are on the checking
    machine (over keeping them in a set run every 5 commits: a broken journey would land and be
    found later).
    Each later task brings browser journeys for what it builds. A full-stack test, `npm --prefix
    web run e2e:stack` (`web/e2e-stack/`), runs the app against a real `orbit web` and `orbit
    serve` with `tests/fake_claude.py` as the agent, in a set `stack` of its own, run every 10
    landings and by hand, its failures reported to the `tests-reviewer`, and not holding merges.

## Container

26. `deploy/Containerfile` gains a `web-assets` stage (the existing `node` stage builds the app)
    and a `web` stage on `debian:bookworm-slim` holding `/opt/orbit` from `orbit-bundle` and the
    assets in `/opt/orbit-web/assets`, as the build's `UID`/`GID`, its entrypoint `orbit web
    --listen 0.0.0.0:8433 --assets /opt/orbit-web/assets`, so the joining flags are its command;
    both stages come before the final stage, which stays the default target.
27. `deploy/compose.yaml` gains `orbit-web` (target `web`) on the `control` network, joining
    `wss://orbit:7433/` with the CA and token from `deploy/orbit-config`, those two files alone
    mounted read-only (never the directory, which holds the CA's key), with a
    healthcheck on `/healthz`; nginx publishes it on `127.0.0.1:${ORBIT_WEB_PORT:-8433}`,
    proxying the WebSocket with the `Host` kept, and stays the only service publishing ports.
28. `deploy/setup.sh` issues the server certificate with the name `orbit` too, and reissues an
    existing one lacking it with `orbit certs server --keep orbit`, keeping its names and the CA,
    so the relay verifies the server by name inside the compose network (over turning hostname
    checks off: there's no way to, by design). It also makes the token, unless there is one,
    before the stack first starts, so podman-compose doesn't make orbit-web's missing bind
    source as a directory.

## Out of scope

- A login for the browser, and serving the app over HTTPS itself (the SSH tunnel carries it).
- Changes to `orbit serve`'s authentication or the protocol.

## Deferred

- The web app's telemetry (the TUI's `orbit.tui.action` spans and trace context); envelopes
  carry no `traceparent` until then.

## How it will be built

Phase 1, the foundation, built the relay `orbit.web` (`serve_web`, the `Host` and `Origin`
rules, asset lookup, `orbit.web.closes`), the `orbit web` command with `orbit chat`'s joining,
the toolchain in `web/` with `generated.ts` and its check, and the link (`web/src/link/`):
`Hello`, reconnecting and its modals. Its last item, the `orbit-web` image and compose service,
nginx's 8433 and the certificate's `orbit` name (decisions 26 to 28), landed late, after phase 4,
with `setup.sh` making the token first and only `ca.pem` and `token` mounted.

Phase 2 built the workspace and session pickers and attaching, the conversation (entries,
collapsing, the detail pane, tool calls, diffs), the tab strip and the prompt.

The browser tests followed: Playwright journeys against a scripted control plane, the `stack`
set against a real `orbit web` and orbit, and Chromium's libraries in the image, after which the
journeys became a task check (decision 25).

Phase 3 built the task list and task editor, the agents pane, the sidebar's panels, running,
stopping and resetting, the settings pickers and triggers.

Phase 4 built approvals, reports, read-only views and taking over, the storage halt, the
explorer and adding or removing workspaces, renaming and deleting sessions, and the batches.

Phase 5 audited the keys against `docs/tui/keys.md`, with a parity test holding the web app's
table to the TUI's, added the detail pane's highlighting and the explorer's `tab` completion,
and ended with a parity pass: every difference from the TUI the `docs/web/` concepts listed was
matched to the TUI or kept with its reason under decision 22.
