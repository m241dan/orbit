---
type: concept
title: Connecting the web app
description: How the web app links to the control plane through orbit web, lists the served workspaces, reconnects when the link drops, and the modals it shows when the control plane is lost, stops or refuses it.
covers:
  - web/src/link/*.ts
  - web/src/state/*.ts
  - web/src/ui/*.tsx
  - web/src/app/*.ts
  - web/src/app/*.tsx
  - web/src/control/received.ts
  - web/src/main.tsx
  - web/src/state/config.ts
  - web/src/ui/DisconnectedPage.tsx
  - web/src/ui/WorkspaceList.tsx
---

# Connecting the web app

Open the address [`orbit web`](../serving/orbit-web.md) serves, such as
`http://localhost:8433/`. The page shows `Orbit` and `Connecting…`, reads `/config.json` for the
control plane's URL and orbit's version, and opens the relay's WebSocket at
`ws://<page host>/ws` (`wss://` for a page served over HTTPS). Its first command is `Hello`, with
`client` `orbit-web <version>` and the protocol version the app was built for. Command ids are random UUIDs made
from `crypto.getRandomValues`, not `crypto.randomUUID`, which browsers give only secure contexts,
so the app works over the plain HTTP `orbit web` serves to a name given with `--allow-host`. Once the control
plane's `Welcome` arrives, the served workspaces from the `Catalog` replace `Connecting…`, each
with its label, its path and a `read-only` mark if another orbit owns its repository, and the
[workspace picker](pickers.md) opens over them (`WorkspaceList`, in `web/src/ui/WorkspaceList.tsx`). A
`/config.json` that can't be read is shown in place of the app; `parseConfig` and `wsUrlFor` in
`web/src/state/config.ts` read it and name the WebSocket's address.

The app counts as connected only once the control plane speaks: on the first frame it receives
on a connection, such as the `Welcome`, not when the relay's WebSocket opens, since the relay
accepts the browser's socket before it reaches the control plane. Commands sent once the socket
is open, `Hello` first, wait at the relay until the control plane is reached. While the link is
up, the nav's pill says `connected` (see
[The web app's shell](shell.md#the-nav)): `connecting…` before then, `reconnecting…` while the
link is retried, and `disconnected` once it won't be.

## Reconnecting

When the connection drops, the app reconnects on its own: it waits half a second at first, doubling up to ten
seconds, each wait cut by up to half at random, and a connection that received anything starts
the waits over. Each new connection asks `/ws?linked=1` once the control plane has spoken on
an earlier one, so the relay judges it as one that connected before. It sends `Hello` again with `since` the last `seq` received, then the last
`Attach` again until a `Snapshot` answers it or it's refused, and after that one for the
workspace and session the last `Snapshot` showed, then the last `Watch`, unless it watched
nothing. Meanwhile an amber banner, a `status`, says `Reconnecting to <url>…`, `<url>` being the control
plane's, not the relay's: over the composer while a session is viewed, else at the foot of the
centre column (see [The banners](prompt.md#the-banners)). While no socket is open,
any other command is refused with "Not connected", and a page of earlier events loading when it
dropped is no longer awaited, so its paging may ask again (see
[Paging back through history](conversation.md#paging-back-through-history)). Once a retry's socket opens, an `Attach`
goes out on it to wait at the relay, sent again if the relay closes it, such as with `4502`, but
any other command is still refused with "Not connected" until the control plane speaks and
the banner goes and the pill says `connected`, as the relay closing the socket would
lose it with nothing reported. Only on the first connection, before the link was ever reported,
do commands go out on an open socket before the control plane speaks. The relay's `4502`, a control plane it can't reach, is retried the
same way, and as the control plane never spoke, the link stays reconnecting from when it first
went down.

## The modals

- **Lost the control plane at <url>**, after two minutes of reconnecting, offers `Keep trying`
  and `Disconnect`.
- **The control plane stopped** opens at once when the control plane says it's shutting down
  (close `1001`), with `Keep trying` preselected and reconnecting going on behind it.

Either closes on its own once the app is connected again; `Keep trying` closes it and goes on
retrying. A link that won't be retried shows a modal with only `Reconnect`, and the app doesn't
retry on its own:

- **Can't connect**, when the relay closes with `4401` (the control plane turned the token away,
  or the relay can't read the token file) or `4403` (the connection can't be made safely as
  asked). The relay's reason is cut to fit a close frame, so the app adds its own advice: check
  the token file `orbit web` reads, or the URL and the TLS options given to `orbit web`.
- **Disconnected**, giving the reason, when the connection closes in a way reconnecting would
  only repeat: the stream ended (`1000`, as for a `Hello` refused as incompatible), a message
  over the size limit (`1009`), or an event the app can't read, `An event can't be read: …`:
  one that isn't a JSON envelope with a type and a whole-number `seq`, or whose fields the app
  acts on are the wrong type, such as a `Catalog` whose workspaces aren't a list or lack a string
  label, or whose sessions lack a string id and name. Only `Welcome`, `Catalog`, `Snapshot`,
  `AgentsChanged`, `SessionStateChanged`, `CommandAccepted` and `CommandRefused` are checked
  beyond the envelope; the payloads of the others, such as `AgentStarted`, `AgentExited`,
  `AgentRequest`, `AgentReply`, `TurnFinished`, `ToolCallHeld`, the approval decisions and the
  batch events, which the app acts on too, pass through unchecked (`PAYLOAD_CHECKS` in
  `web/src/link/wire.ts`). An event of a type the app doesn't know is skipped instead.

Each modal shows as a dialog, its title and message at its head and its buttons at its foot, the
first focused and shown as the primary one. Its buttons work by mouse, by `enter` on the focused
one, and by `esc`, which picks the first: `Keep trying`, or `Reconnect`.

## Disconnecting

The web app offers `Disconnect`, on the lost modals and at the foot
of the nav: it closes the link and shows a page saying it's disconnected, alone, without the
nav or the sidebar (`web/src/ui/DisconnectedPage.tsx`), with a `Reconnect` button that starts a new link, as a reload does.
`Reconnect` on a modal does the same. Each browser tab is a connection of its own: closing a tab disconnects it and leaves the control plane running.

## The code

`web/src/link/` holds the link: `LinkSession` (`session.ts`) keeps connected over the `Socket`
port (`socket.ts`, with the adapter over the browser's `WebSocket`), as
`orbit.client.session.WebSocketSession` does, reporting a `LinkState` (`state.ts`). Its
reconnect rules are pure functions in `rules.ts` of one immutable `LinkSessionState` and what
happened (a command sent, a socket opened, a frame received, a close, a retry due, the user
closing), each returning the next state and the effects to carry out: commands to send, a retry
after a wait, a `LinkState` to report, events to pass on, a socket to open or close; the wording
`An event can't be read: …` is there too. `LinkSession` only owns the socket, the retry timer
and the watchers, and carries out what those functions return. `backoff.ts`
computes the waits, `ids.ts` makes command ids, `wire.ts` reads events and writes commands, `clock.ts` is the clock and timers
port, and `closes.ts` mirrors `orbit.web.closes`' codes, held equal by `tests/test_web_closes.py`;
`scenarios.ts` mirrors `orbit.protocol.scenarios`' `is_waiting_for_approval` as
`isWaitingForApproval`, and its `name_scenario` as `nameScenario`, held equal by both sides' table
tests over `scenarios.cases.json`; `commandReplies.ts` mirrors `orbit.protocol.command_replies`'
`word_exit_status` as `readExitStatus`, which reads the exit status a `run_command` reply opens
with, held equal by both sides' tests over `command_replies.cases.json`.
The app's state is a pure reducer of events in `web/src/state/`, and its wording too, with what
picking each modal choice does in `chooseEvent` (`web/src/state/link.ts`), which the nav's
Disconnect picks too, and the nav's pill in `describeLinkPill`: `Keep trying` keeps
trying, `Disconnect` disconnects, closing the link, and any other choice reconnects. Each event
received goes through `receiveEnvelope` (`web/src/control/received.ts`), which tells the
`CommandDesk` the outcome a `CommandAccepted` or `CommandRefused` carries before the reducer sees
the envelope. `web/src/app/App.tsx` wires the link to the React components in `web/src/ui/`, and
`web/src/main.tsx` builds the real adapters. Tests drive the link with the fakes in
`web/src/testing/`: sockets, a clock and timers moved by hand.
