/** The app linked to a fake control plane: opening, the banners over the composer, and the link's modals. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { event, fakeDeps } from "../testing/fakes";
import { App } from "./App";
import { startLink } from "./connect";

const URL = "wss://cp/";

/** Makes the command ids `c1`, `c2` and on. */
function counter(): () => string {
  let count = 0;
  return () => {
    count += 1;
    return `c${count}`;
  };
}

/** The app over fake sockets and a fake clock. */
function openApp() {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: URL, version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={counter()} />);
  return fakes;
}

/** Do `step`, as the socket's callbacks do, outside React. */
function happen(step: () => void): void {
  act(step);
}

const WELCOME = event(1, { type: "welcome", command_id: "h1", server_version: "1.2" });
const CATALOG = event(2, {
  type: "catalog",
  agents: [],
  lanes: [],
  triggers: [],
  workspaces: [
    { id: "w1", label: "mine", path: "/src/mine", sessions: [] },
    { id: "w2", label: "theirs", path: "/src/theirs", read_only: true, sessions: [] },
  ],
});

test("opening sends Hello first, and Welcome then Catalog lists the workspaces", () => {
  const { sockets } = openApp();
  expect(screen.getByText("Connecting…")).toBeTruthy();

  happen(() => sockets.last.open());
  happen(() => sockets.last.receive(WELCOME));
  happen(() => sockets.last.receive(CATALOG));

  expect(sockets.last.commands()[0]?.payload).toEqual({
    type: "hello",
    client: "orbit-web 1.2",
    protocol_version: 4,
  });
  expect(screen.queryByText("Connecting…")).toBeNull();
  expect(within(screen.getByRole("main")).getByText("mine")).toBeTruthy();
  expect(screen.getByText("/src/theirs")).toBeTruthy();
  expect(screen.getByText("read-only")).toBeTruthy();
  expect(screen.queryByRole("status")).toBeNull();
});

test("a lost link shows reconnecting, and after two minutes asks whether to keep trying", () => {
  const { sockets, clock } = openApp();
  happen(() => sockets.last.open());

  happen(() => sockets.last.closeWith(1006));
  expect(screen.getByRole("status").textContent).toBe(`Reconnecting to ${URL}…`);
  expect(screen.getByRole("status").className).toBe("banner link warn");
  expect(screen.queryByRole("alertdialog")).toBeNull();
  happen(() => clock.advance(120_000));

  expect(
    screen.getByRole("alertdialog", { name: `Lost the control plane at ${URL}` }),
  ).toBeTruthy();
  happen(() => sockets.last.open());
  happen(() => sockets.last.receive(WELCOME));
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

test("an unreachable control plane asks whether to keep trying after two minutes", () => {
  const { sockets, clock } = openApp();
  const since = clock.time;

  while (clock.time - since < 120_000) {
    happen(() => sockets.last.open());
    expect(screen.queryByText(`Connected to ${URL}`)).toBeNull();
    happen(() => sockets.last.closeWith(4502, "control plane unreachable"));
    happen(() => clock.runNext());
  }

  expect(
    screen.getByRole("alertdialog", { name: `Lost the control plane at ${URL}` }),
  ).toBeTruthy();
});

test("Keep trying closes the lost modal and the link keeps retrying", () => {
  const { sockets, clock } = openApp();
  happen(() => sockets.last.closeWith(1006));
  happen(() => clock.advance(120_000));

  fireEvent.keyDown(
    within(screen.getByRole("alertdialog")).getByRole("button", { name: "Disconnect" }),
    {
      key: "Escape",
    },
  );

  expect(screen.queryByRole("alertdialog")).toBeNull();
  happen(() => sockets.last.closeWith(1006));
  happen(() => clock.advance(10_000));
  expect(sockets.opened).toHaveLength(3);
  expect(sockets.last.closed).toBe(false);
});

test("Disconnect shows the disconnected page, and Reconnect connects anew", () => {
  const { sockets, clock } = openApp();
  happen(() => sockets.last.closeWith(1006));
  happen(() => clock.advance(120_000));
  const retrying = sockets.last;

  fireEvent.click(
    within(screen.getByRole("alertdialog")).getByRole("button", { name: "Disconnect" }),
  );

  expect(retrying.closed).toBe(true);
  expect(screen.getByText("Disconnected from the control plane.")).toBeTruthy();
  const count = sockets.opened.length;
  happen(() => clock.advance(60_000));
  expect(sockets.opened).toHaveLength(count);
  fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));
  happen(() => sockets.last.open());
  happen(() => sockets.last.receive(WELCOME));

  expect(sockets.opened).toHaveLength(count + 1);
  expect(sockets.last.url).toBe("ws://localhost/ws");
  expect(sockets.last.commands()[0]?.payload.type).toBe("hello");
  expect(screen.queryByRole("status")).toBeNull();
});

test("a control plane going away shows the stopped modal at once, Keep trying focused", () => {
  const { sockets, clock } = openApp();
  happen(() => sockets.last.open());

  happen(() => sockets.last.closeWith(1001, "shutting down"));

  expect(screen.getByRole("alertdialog", { name: "The control plane stopped" })).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Keep trying" }));
  happen(() => clock.runNext());
  happen(() => sockets.last.open());
  happen(() => sockets.last.receive(WELCOME));
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

test("the stopped modal stays while the next attempt opens and can't reach the control plane", () => {
  const { sockets, clock } = openApp();
  happen(() => sockets.last.open());
  happen(() => sockets.last.receive(WELCOME));
  happen(() => sockets.last.closeWith(1001, "shutting down"));

  happen(() => clock.runNext());
  happen(() => sockets.last.open());
  expect(screen.getByRole("alertdialog", { name: "The control plane stopped" })).toBeTruthy();
  happen(() => sockets.last.closeWith(4502, "control plane unreachable"));

  expect(screen.getByRole("alertdialog", { name: "The control plane stopped" })).toBeTruthy();
  expect(screen.getByRole("status").textContent).toBe(`Reconnecting to ${URL}…`);
});

test.each([
  [1000, "x", "Disconnected", "ended: x."],
  [1009, "too big", "Disconnected", "ended: too big."],
  [4401, "Token refused …", "Can't connect", "Token refused …"],
  [4403, "TLS …", "Can't connect", "TLS …"],
])(
  "a close with %i shows a modal with its reason and only Reconnect",
  (code, reason, title, text) => {
    const { sockets, clock } = openApp();
    happen(() => sockets.last.open());

    happen(() => sockets.last.closeWith(code, reason));

    const dialog = screen.getByRole("alertdialog", { name: title });
    expect(dialog.textContent).toContain(text);
    expect(
      within(dialog)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Reconnect"]);
    expect(clock.pendingDelays()).toEqual([]);
    fireEvent.keyDown(screen.getByRole("button", { name: "Reconnect" }), { key: "Enter" });
    expect(sockets.opened).toHaveLength(2);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  },
);

test("a close with 4502 retries", () => {
  const { sockets, clock } = openApp();
  happen(() => sockets.last.open());

  happen(() => sockets.last.closeWith(4502, "control plane unreachable"));

  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(clock.pendingDelays()).toContain(500);
});

test("a frame that isn't JSON ends the link with a Disconnected modal", () => {
  const { sockets } = openApp();
  happen(() => sockets.last.open());

  happen(() => sockets.last.receive("{nope"));

  expect(screen.getByRole("alertdialog", { name: "Disconnected" }).textContent).toContain(
    "An event can't be read: Not JSON",
  );
});

test("a malformed catalog ends the link with a Disconnected modal", () => {
  const { sockets } = openApp();
  happen(() => sockets.last.open());
  happen(() => sockets.last.receive(WELCOME));

  happen(() =>
    sockets.last.receive(event(2, { type: "catalog", workspaces: [{ id: "w1", label: 7 }] })),
  );

  expect(screen.getByRole("alertdialog", { name: "Disconnected" }).textContent).toContain(
    "An event can't be read: The catalog workspace has no string label",
  );
});

test("the app going closes its link", () => {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: URL, version: "1" }, "ws://localhost/ws", fakes.deps, () => "h");
  const { unmount } = render(<App startLink={start} clock={fakes.clock} newId={counter()} />);

  unmount();

  expect(fakes.sockets.last.closed).toBe(true);
});

const LONG_NAME = "a session named at quite some length!!!";
const SERVED = event(2, {
  type: "catalog",
  agents: [],
  lanes: [],
  triggers: [],
  workspaces: [
    {
      id: "w1",
      label: "mine",
      path: "/src/mine",
      sessions: [{ id: "s1", name: "today", active: true, state: "running" }],
    },
    {
      id: "w2",
      label: "theirs",
      path: "/src/theirs",
      read_only: true,
      sessions: [
        { id: "s0", name: "old" },
        { id: "s2", name: LONG_NAME, active: true, state: "idle" },
      ],
    },
  ],
});

/** The app welcomed and served two workspaces, w1 running and w2 read-only and idle. */
function serveApp() {
  const fakes = openApp();
  happen(() => fakes.sockets.last.open());
  happen(() => fakes.sockets.last.receive(WELCOME));
  happen(() => fakes.sockets.last.receive(SERVED));
  return fakes;
}

/** The text of the rows of the picker titled `title`. */
function rows(title = "Workspaces"): string[] {
  const dialog = screen.getByRole("dialog", { name: title });
  return within(dialog)
    .getAllByRole("listitem")
    .map((item) => within(item).getAllByRole("button")[0]?.textContent ?? "");
}

/** Each task count of the session picker's row `index`, with its status icon's accessible name. */
function listCountIcons(index: number): string[] {
  const dialog = screen.getByRole("dialog", { name: "Sessions" });
  const item = within(dialog).getAllByRole("listitem")[index];
  if (item === undefined) {
    throw new Error(`No row ${index}.`);
  }
  return within(item)
    .getAllByRole("img")
    .map((icon) => `${icon.parentElement?.textContent} ${icon.getAttribute("aria-label")}`);
}

/** The names the session picker's rows open with, before what's known of each. */
function sessionNames(): string[] {
  return rows("Sessions").map((row) => row.split(" · ")[0] ?? "");
}

/** Press the key `init` describes on `target`, by default the page. */
function press(init: object, target: Element = document.body): void {
  fireEvent.keyDown(target, init);
}

type Sockets = ReturnType<typeof fakeDeps>["sockets"];

/** The payloads of the commands of `type` sent on the socket opened last. */
function listSent(sockets: Sockets, type: string) {
  return sockets.last
    .commands()
    .filter((command) => command.payload.type === type)
    .map((command) => command.payload);
}

/** The command of `type` sent last on the socket opened last. */
function readLast(sockets: Sockets, type: string) {
  return sockets.last
    .commands()
    .filter((command) => command.payload.type === type)
    .at(-1);
}

/** Have the socket opened last receive, at `seq`, the refusal of `commandId` saying `message`. */
function refuse(sockets: Sockets, seq: number, commandId: string | undefined, message: string) {
  happen(() =>
    sockets.last.receive(
      event(seq, { type: "command_refused", command_id: commandId, code: "busy", message }),
    ),
  );
}

/** Have the socket opened last receive the snapshot of `session`, named `name`, on `workspace`. */
function makeSnapshot(sockets: Sockets, session: string, name: string, workspace: string) {
  happen(() =>
    sockets.last.receive(event(5, { type: "snapshot", session: { id: session, name } }, workspace)),
  );
}

/** The app on w1's session s1, having opened w1's session picker and resumed it. */
function onToday() {
  const fakes = serveApp();
  press({ key: "Enter" });
  press({ key: "Enter" });
  makeSnapshot(fakes.sockets, "s1", "today", "w1");
  return fakes;
}

test("the picker lists the workspaces with their active sessions, agents, waits and read-only", () => {
  const { sockets } = serveApp();

  expect(rows()).toEqual([
    "mine · /src/mine · today, running",
    `theirs · /src/theirs · ${LONG_NAME}, idle · read-only`,
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
  const agent = (role: string) => ({
    agent_id: role,
    role,
    session: "s1",
    task_id: "t",
    workspace: "w1",
  });
  happen(() =>
    sockets.last.receive(
      event(3, {
        type: "agents_changed",
        agents: [agent("coder"), agent("reviewer"), agent("coder")],
      }),
    ),
  );
  happen(() =>
    sockets.last.receive(
      event(4, {
        type: "session_state_changed",
        session: "s1",
        active: true,
        state: "running",
        viewers: 0,
        activity: [{ kind: "waiting_for_coder", position: 2 }],
      }),
    ),
  );

  expect(rows()[0]).toBe(
    "mine · /src/mine · today, running · 2 coders · 1 reviewer · waiting: 2nd",
  );
});

test("the pickers watch the control-plane stream while one is open, and stop once closed", () => {
  const { sockets } = serveApp();
  expect(listSent(sockets, "watch")).toEqual([{ type: "watch", streams: ["control_plane"] }]);
  expect(sockets.last.commands().at(-1)).toMatchObject({ workspace: null, session: null });

  press({ key: "Enter" });
  expect(listSent(sockets, "watch")).toHaveLength(1);
  press({ key: "Enter" });
  makeSnapshot(sockets, "s1", "today", "w1");

  expect(listSent(sockets, "watch")).toEqual([
    { type: "watch", streams: ["control_plane"] },
    { type: "watch", streams: [] },
  ]);
});

test("enter on a workspace opens its session picker, Resume first and highlighted", () => {
  serveApp();

  press({ key: "j", code: "KeyJ" });
  press({ key: "Enter" });

  expect(screen.queryByRole("dialog", { name: "Workspaces" })).toBeNull();
  expect(sessionNames()).toEqual([`Resume ${LONG_NAME}`, "old", "New session"]);
  expect(screen.getByRole("button", { current: true }).textContent).toBe(
    `Resume ${LONG_NAME} · active`,
  );
  expect(screen.getByText("j/k move · enter open · r rename · x delete · esc back")).toBeTruthy();
});

test("enter on Resume attaches to the active session, its snapshot titling the window", () => {
  const { sockets } = serveApp();
  press({ key: "j", code: "KeyJ" });
  press({ key: "Enter" });

  press({ key: "Enter" });

  expect(listSent(sockets, "attach")).toEqual([{ type: "attach", workspace: "w2", session: "s2" }]);
  expect(listSent(sockets, "activate_session")).toEqual([]);
  makeSnapshot(sockets, "s2", LONG_NAME, "w2");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("list", { name: "Workspaces" })).toBeNull();
  expect(screen.getByRole("heading", { level: 2, name: /^Conversation/ }).textContent).toBe(
    `Conversation — ${LONG_NAME.slice(0, 29)}…`,
  );
});

test("ArrowDown moves the picker's highlight down, and k moves it back up", () => {
  serveApp();

  press({ key: "ArrowDown" });
  expect(screen.getAllByRole("button", { current: true })[0]?.textContent).toContain("theirs");
  press({ key: "k", code: "KeyK" });

  expect(screen.getAllByRole("button", { current: true })[0]?.textContent).toContain("mine");
});

test("ArrowUp moves the picker's highlight back up after ArrowDown", () => {
  serveApp();

  press({ key: "ArrowDown" });
  press({ key: "ArrowUp" });

  expect(screen.getAllByRole("button", { current: true })[0]?.textContent).toContain("mine");
});

test("enter on a workspace row focused by tab opens that workspace's session picker", () => {
  serveApp();
  const theirs = within(screen.getByRole("dialog", { name: "Workspaces" })).getByRole("button", {
    name: /^theirs/,
  });

  act(() => theirs.focus());
  expect(screen.getAllByRole("button", { current: true })[0]).toBe(theirs);
  press({ key: "Enter" }, theirs);

  expect(sessionNames()).toEqual([`Resume ${LONG_NAME}`, "old", "New session"]);
});

test("k on a focused workspace row moves focus with the highlight, so enter and space agree", () => {
  serveApp();
  const theirs = within(screen.getByRole("dialog", { name: "Workspaces" })).getByRole("button", {
    name: /^theirs/,
  });
  act(() => theirs.focus());

  press({ key: "k", code: "KeyK" }, theirs);

  const mine = screen.getByRole("button", { current: true });
  expect(mine.textContent).toContain("mine");
  expect(document.activeElement).toBe(mine);
  press({ key: "Enter" }, mine);
  expect(sessionNames()).toEqual(["Resume today", "New session"]);
});

test("k on a focused session row moves focus with the highlight, so enter and space agree", () => {
  const { sockets } = serveApp();
  press({ key: "j", code: "KeyJ" });
  press({ key: "Enter" });
  const old = screen.getByRole("button", { name: /^old/ });
  act(() => old.focus());

  press({ key: "k", code: "KeyK" }, old);

  const resume = screen.getByRole("button", { current: true });
  expect(resume.textContent).toContain(`Resume ${LONG_NAME}`);
  expect(document.activeElement).toBe(resume);
  press({ key: "Enter" }, resume);
  expect(listSent(sockets, "attach")).toEqual([{ type: "attach", workspace: "w2", session: "s2" }]);
});

test("a click on a session row it can't open leaves the highlight on that row", () => {
  picking(sessionsCatalog(2, {}, [{ id: "s4", name: "theirs", locked: true }]));
  const locked = screen.getByRole("button", { name: "theirs · open in another orbit" });

  fireEvent.click(locked);

  expect(screen.getAllByRole("button", { current: true })[0]).toBe(locked);
});

test("enter on the row clicked, focused after its Attach is refused, attaches to it again", () => {
  const { sockets } = serveApp();
  press({ key: "j", code: "KeyJ" });
  press({ key: "Enter" });
  fireEvent.click(screen.getByRole("button", { name: /^old/ }));
  refuse(sockets, 5, readLast(sockets, "attach")?.command_id, "No such session");

  const old = screen.getByRole("button", { name: /^old/ });
  act(() => old.focus());
  press({ key: "Enter" }, old);

  expect(listSent(sockets, "attach")).toEqual([
    { type: "attach", workspace: "w2", session: "s0" },
    { type: "attach", workspace: "w2", session: "s0" },
  ]);
});

test("a click on a workspace opens its session picker, and a click on a row picks it", () => {
  const { sockets } = serveApp();

  fireEvent.click(screen.getByRole("button", { name: "mine · /src/mine · today, running" }));
  fireEvent.click(screen.getByRole("button", { name: "Resume today · active · running" }));

  expect(listSent(sockets, "attach")).toEqual([{ type: "attach", workspace: "w1", session: "s1" }]);
});

test("a refused Attach opens the session picker again, saying why", () => {
  const { sockets } = serveApp();
  press({ key: "Enter" });
  press({ key: "Enter" });

  refuse(sockets, 5, readLast(sockets, "attach")?.command_id, "No such session");

  expect(screen.getByRole("alert").textContent).toBe("No such session");
  expect(sessionNames()[0]).toBe("Resume today");
  expect(screen.queryByRole("heading", { name: /Conversation/ })).toBeNull();
});

test("a refusal nothing awaits before a workspace is open shows under the list", () => {
  const { sockets } = serveApp();
  const watch = sockets.last.commands().find((command) => command.payload.type === "watch");

  happen(() =>
    sockets.last.receive(
      event(3, {
        type: "command_refused",
        command_id: watch?.command_id,
        code: "unknown",
        message: "No stream",
      }),
    ),
  );

  expect(screen.getByRole("alert").textContent).toBe("No stream");
});

test("picking while the link is down is refused saying Not connected", () => {
  const { sockets } = serveApp();
  happen(() => sockets.last.closeWith(1006));

  press({ key: "Enter" });
  press({ key: "Enter" });

  expect(screen.getByRole("alert").textContent).toBe("Not connected");
  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
});

test("esc does nothing in the workspace picker before a workspace is picked", () => {
  serveApp();

  press({ key: "Escape" });

  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
});

test("esc closes the workspace picker once the app views a session", () => {
  onToday();

  press({ key: "∑", code: "KeyW", altKey: true });
  expect(screen.getByText("j/k move · enter open · x remove · esc close")).toBeTruthy();
  press({ key: "Escape" });

  expect(screen.queryByRole("dialog")).toBeNull();
});

test("esc in the session picker at startup goes back to the workspace picker", () => {
  serveApp();
  press({ key: "Enter" });

  press({ key: "Escape" });

  expect(screen.queryByRole("dialog", { name: "Sessions" })).toBeNull();
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
});

test("alt+w opens the picker again, but not while typing in an input", () => {
  onToday();
  const input = document.body.appendChild(document.createElement("input"));

  press({ key: "∑", code: "KeyW", altKey: true }, input);
  expect(screen.queryByRole("dialog")).toBeNull();
  press({ key: "∑", code: "KeyW", altKey: true });

  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  input.remove();
});

test("a catalog without the workspace the app is on reopens the picker, where esc does nothing", () => {
  const { sockets } = onToday();

  happen(() =>
    sockets.last.receive(
      event(6, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces: [] }),
    ),
  );
  press({ key: "Escape" });

  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  expect(screen.getByText("No workspaces are served.")).toBeTruthy();
  press({ key: "Enter" });
  expect(screen.queryByRole("dialog", { name: "Sessions" })).toBeNull();
});

test("a workspace with no session offers only New session", () => {
  const { sockets } = serveApp();
  happen(() =>
    sockets.last.receive(
      event(3, {
        type: "catalog",
        agents: [],
        lanes: [],
        triggers: [],
        workspaces: [{ id: "w3", label: "bare", sessions: [] }],
      }),
    ),
  );

  press({ key: "Enter" });

  expect(sessionNames()).toEqual(["New session"]);
});

test("the picker's keys do nothing while a modal asks about the link", () => {
  const { sockets } = serveApp();
  happen(() => sockets.last.closeWith(1001, "shutting down"));

  press({ key: "j", code: "KeyJ" }, screen.getByRole("alertdialog"));

  expect(screen.getAllByRole("button", { current: true })[0]?.textContent).toContain("mine");
});

/** A catalog of w1, whose active session is `main`, as `extra` says, then `old` and `older`. */
function sessionsCatalog(seq: number, extra: object = {}, others: object[] = []) {
  return event(seq, {
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: [],
    workspaces: [
      {
        id: "w1",
        label: "mine",
        sessions: [
          { id: "s1", name: "main", active: true, state: "idle", ...extra },
          { id: "s2", name: "old" },
          { id: "s3", name: "older" },
          ...others,
        ],
      },
    ],
  });
}

/** The app welcomed, served `catalog`, with w1's session picker open. */
function picking(catalog: object = sessionsCatalog(2)) {
  const fakes = openApp();
  happen(() => fakes.sockets.last.open());
  happen(() => fakes.sockets.last.receive(WELCOME));
  happen(() => fakes.sockets.last.receive(catalog));
  press({ key: "Enter" });
  return fakes;
}

test("the session picker lists Resume main, the other sessions, then New session", () => {
  picking();

  expect(sessionNames()).toEqual(["Resume main", "old", "older", "New session"]);
  expect(screen.getByRole("button", { current: true }).textContent).toBe("Resume main · active");
});

test("each row says what's known of its session, live", () => {
  const { sockets } = picking(
    sessionsCatalog(2, { state: "running", viewers: 2, counts: { completed: 3, pending: 2 } }, [
      { id: "s4", name: "theirs", locked: true },
    ]),
  );
  expect(rows("Sessions")[0]).toBe("Resume main · active · running · viewed by 2 · 32");
  expect(listCountIcons(0)).toEqual(["3 done", "2 pending"]);
  expect(rows("Sessions")[0]).not.toMatch(/[✅⏳◜📝]/u);
  expect(rows("Sessions")[3]).toBe("theirs · open in another orbit");

  happen(() =>
    sockets.last.receive(
      event(3, {
        type: "session_state_changed",
        session: "s1",
        active: true,
        state: "running",
        viewers: 0,
        activity: [{ kind: "waiting_for_coder", position: 2 }],
      }),
    ),
  );

  expect(rows("Sessions")[0]).toBe("Resume main · active · waiting for a coder: 2nd in line · 32");
  expect(listCountIcons(0)).toEqual(["3 done", "2 pending"]);
});

test("a session open in another orbit is dimmed, and picking it sends nothing", () => {
  const { sockets } = picking(sessionsCatalog(2, {}, [{ id: "s4", name: "theirs", locked: true }]));
  const locked = screen.getByRole("button", { name: "theirs · open in another orbit" });

  expect(locked.getAttribute("aria-disabled")).toBe("true");
  press({ key: "j", code: "KeyJ" });
  press({ key: "j", code: "KeyJ" });
  press({ key: "j", code: "KeyJ" });
  press({ key: "Enter" });
  fireEvent.click(locked);

  expect(listSent(sockets, "attach")).toEqual([]);
  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
});

test("picking another session while the active one is idle and unviewed activates it", () => {
  const { sockets } = picking();

  press({ key: "down" });
  press({ key: "Enter" });

  expect(listSent(sockets, "attach")).toEqual([{ type: "attach", workspace: "w1", session: "s2" }]);
  expect(listSent(sockets, "activate_session")).toEqual([
    { type: "activate_session", session: "s2" },
  ]);
  expect(readLast(sockets, "activate_session")).toMatchObject({ workspace: "w1", session: "s1" });
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("enter after a catalog reorders the sessions picks the session highlighted", () => {
  const { sockets } = picking();

  press({ key: "j", code: "KeyJ" });
  happen(() =>
    sockets.last.receive(
      event(3, {
        type: "catalog",
        agents: [],
        lanes: [],
        triggers: [],
        workspaces: [
          {
            id: "w1",
            label: "mine",
            sessions: [
              { id: "s1", name: "main", active: true, state: "idle" },
              { id: "s3", name: "older" },
              { id: "s2", name: "old" },
            ],
          },
        ],
      }),
    ),
  );
  press({ key: "Enter" });

  expect(listSent(sockets, "attach")).toEqual([{ type: "attach", workspace: "w1", session: "s2" }]);
});

test("picking another session while the active one runs views it read-only", () => {
  const { sockets } = picking(sessionsCatalog(2, { state: "running" }));

  press({ key: "ArrowDown" });
  press({ key: "Enter" });
  makeSnapshot(sockets, "s2", "old", "w1");

  expect(listSent(sockets, "attach")).toEqual([{ type: "attach", workspace: "w1", session: "s2" }]);
  expect(listSent(sockets, "activate_session")).toEqual([]);
  expect(screen.getByRole("heading", { level: 2, name: /^Conversation/ }).textContent).toBe(
    "Conversation — old · read-only",
  );
});

test("once a pick viewing a session read-only is accepted, it offers to make it active", () => {
  const { sockets } = picking(sessionsCatalog(2, { state: "running" }));
  press({ key: "ArrowDown" });
  press({ key: "Enter" });
  makeSnapshot(sockets, "s2", "old", "w1");
  const attach = readLast(sockets, "attach");

  happen(() =>
    sockets.last.receive(event(6, { type: "command_accepted", command_id: attach?.command_id })),
  );

  expect(screen.getByRole("alertdialog").textContent).toContain("Not the active session");
});

test("a pick held back while the active session ran is offered again once it's idle", () => {
  const { sockets } = picking(sessionsCatalog(2, { state: "running" }));
  press({ key: "ArrowDown" });
  press({ key: "Enter" });
  makeSnapshot(sockets, "s2", "old", "w1");
  const attach = readLast(sockets, "attach");
  happen(() =>
    sockets.last.receive(event(6, { type: "command_accepted", command_id: attach?.command_id })),
  );
  fireEvent.click(screen.getByRole("button", { name: "Just look" }));
  const idle = { type: "session_state_changed", session: "s1", active: true, viewers: 0 };
  happen(() => sockets.last.receive(event(7, { ...idle, state: "running" })));
  const again = { type: "snapshot", session: { id: "s2", name: "old" } };
  happen(() => sockets.last.receive(event(8, again, "w1")));
  expect(screen.queryByRole("alertdialog")).toBeNull();

  happen(() => sockets.last.receive(event(9, { ...idle, state: "idle" })));

  const offer = screen.getByRole("alertdialog");
  expect(offer.textContent).toContain("main is idle now.");
  fireEvent.click(within(offer).getByRole("button", { name: "Make this the active session" }));
  expect(listSent(sockets, "activate_session")).toEqual([
    { type: "activate_session", session: "s2" },
  ]);
  happen(() => sockets.last.receive(event(10, { ...idle, state: "running" })));
  happen(() => sockets.last.receive(event(11, { ...idle, state: "idle" })));
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

test("a pick held back while the active session ran is offered again when a Catalog shows it idle", () => {
  const { sockets } = picking(sessionsCatalog(2, { state: "running" }));
  press({ key: "ArrowDown" });
  press({ key: "Enter" });
  makeSnapshot(sockets, "s2", "old", "w1");
  const attach = readLast(sockets, "attach");
  happen(() =>
    sockets.last.receive(event(6, { type: "command_accepted", command_id: attach?.command_id })),
  );
  fireEvent.click(screen.getByRole("button", { name: "Just look" }));

  happen(() => sockets.last.receive(sessionsCatalog(7)));

  const offer = screen.getByRole("alertdialog");
  expect(offer.textContent).toContain("main is idle now.");
  fireEvent.click(within(offer).getByRole("button", { name: "Make this the active session" }));
  expect(listSent(sockets, "activate_session")).toEqual([
    { type: "activate_session", session: "s2" },
  ]);
});

test("a Snapshot showing the pick held back live drops it", () => {
  const { sockets } = picking(sessionsCatalog(2, { state: "running" }));
  press({ key: "ArrowDown" });
  press({ key: "Enter" });
  makeSnapshot(sockets, "s2", "old", "w1");
  const attach = readLast(sockets, "attach");
  happen(() =>
    sockets.last.receive(event(6, { type: "command_accepted", command_id: attach?.command_id })),
  );
  const live = { type: "snapshot", session: { id: "s2", name: "old" }, active: true };
  happen(() => sockets.last.receive(event(7, live, "w1")));

  happen(() => sockets.last.receive(sessionsCatalog(8)));

  expect(screen.queryByRole("alertdialog")).toBeNull();
});

test("a pick viewed while the active session is idle isn't offered again", () => {
  const { sockets } = picking(sessionsCatalog(2, { state: "running" }));
  press({ key: "ArrowDown" });
  press({ key: "Enter" });
  makeSnapshot(sockets, "s2", "old", "w1");
  happen(() => sockets.last.receive(sessionsCatalog(6)));
  const attach = readLast(sockets, "attach");
  happen(() =>
    sockets.last.receive(event(7, { type: "command_accepted", command_id: attach?.command_id })),
  );
  fireEvent.click(screen.getByRole("button", { name: "Just look" }));
  const changed = { type: "session_state_changed", session: "s1", active: true, viewers: 0 };

  happen(() => sockets.last.receive(event(8, { ...changed, state: "running" })));
  happen(() => sockets.last.receive(event(9, { ...changed, state: "idle" })));

  expect(screen.queryByRole("alertdialog")).toBeNull();
});

test("a Snapshot of another session drops the pick held back", () => {
  const { sockets } = picking(sessionsCatalog(2, { state: "running" }));
  press({ key: "ArrowDown" });
  press({ key: "Enter" });
  makeSnapshot(sockets, "s2", "old", "w1");
  const attach = readLast(sockets, "attach");
  happen(() =>
    sockets.last.receive(event(6, { type: "command_accepted", command_id: attach?.command_id })),
  );
  const older = { type: "snapshot", session: { id: "s3", name: "older" } };
  happen(() => sockets.last.receive(event(7, older, "w1")));
  expect(screen.queryByRole("alertdialog")).toBeNull();

  happen(() => sockets.last.receive(sessionsCatalog(8)));

  expect(screen.queryByRole("alertdialog")).toBeNull();
});

test("once resuming the active session is accepted, nothing is offered", () => {
  const { sockets } = picking(sessionsCatalog(2));
  press({ key: "Enter" });
  makeSnapshot(sockets, "s1", "main", "w1");
  const attach = readLast(sockets, "attach");

  happen(() =>
    sockets.last.receive(event(6, { type: "command_accepted", command_id: attach?.command_id })),
  );

  expect(screen.queryByRole("alertdialog")).toBeNull();
});

test("a refused ActivateSession opens the picker again with the refusal under the list", () => {
  const { sockets } = picking();
  press({ key: "j", code: "KeyJ" });
  press({ key: "Enter" });
  makeSnapshot(sockets, "s2", "old", "w1");
  const why = "Can't switch: the architect is answering. Press ctrl+x to stop it.";

  refuse(sockets, 6, readLast(sockets, "activate_session")?.command_id, why);

  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toBe(why);
  expect(screen.getByText("j/k move · enter open · r rename · x delete · esc back")).toBeTruthy();
});

/** The name box of the session picker, once `New session` is picked. */
function nameBox(): HTMLInputElement {
  for (const _ of [1, 2, 3]) {
    press({ key: "j", code: "KeyJ" });
  }
  press({ key: "Enter" });
  return screen.getByRole("textbox", { name: "Session name" }) as HTMLInputElement;
}

test("New session asks for a name, focused, and enter starts a session so named", () => {
  const { sockets } = picking(sessionsCatalog(2, { active: false }));
  press({ key: "j", code: "KeyJ" });
  press({ key: "j", code: "KeyJ" });
  press({ key: "j", code: "KeyJ" });
  press({ key: "Enter" });
  const box = screen.getByRole("textbox", { name: "Session name" });
  expect(document.activeElement).toBe(box);
  expect(screen.getByText("enter start · esc back")).toBeTruthy();

  fireEvent.change(box, { target: { value: "  auth " } });
  press({ key: "j", code: "KeyJ" }, box);
  press({ key: "Enter" }, box);

  expect(listSent(sockets, "new_session")).toEqual([{ type: "new_session", name: "auth" }]);
  expect(listSent(sockets, "attach")).toEqual([]);
  expect(readLast(sockets, "new_session")).toMatchObject({ workspace: "w1" });
  expect(screen.queryByRole("dialog")).toBeNull();

  happen(() => sockets.last.receive(sessionsCatalog(4, { active: false })));
  expect(screen.queryByRole("dialog")).toBeNull();

  makeSnapshot(sockets, "s9", "auth", "w1");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByRole("heading", { level: 2, name: /^Conversation/ }).textContent).toContain(
    "auth",
  );
});

test("a refused NewSession opens the session picker again, saying why", () => {
  const { sockets } = picking(sessionsCatalog(2, { active: false }));
  const box = nameBox();
  fireEvent.change(box, { target: { value: "auth" } });
  press({ key: "Enter" }, box);

  refuse(sockets, 4, readLast(sockets, "new_session")?.command_id, "Can't start: busy");
  expect(screen.getByRole("alert").textContent).toBe("Can't start: busy");
  happen(() => sockets.last.receive(sessionsCatalog(5, { active: false })));

  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
  expect(screen.queryByRole("dialog", { name: "Workspaces" })).toBeNull();
});

test("New session on a socket the relay greeted while reconnecting is refused saying Not connected", () => {
  const { sockets, clock } = picking(sessionsCatalog(2, { active: false }));
  happen(() => sockets.last.closeWith(1006));
  happen(() => clock.advance(1_000));
  happen(() => sockets.last.open());
  const box = nameBox();
  fireEvent.change(box, { target: { value: "auth" } });

  press({ key: "Enter" }, box);
  expect(screen.getByRole("alert").textContent).toBe("Not connected");
  happen(() => sockets.last.closeWith(4502, "control plane unreachable"));
  happen(() => clock.advance(1_000));
  happen(() => sockets.last.open());
  happen(() => sockets.last.receive(sessionsCatalog(3, { active: false })));

  expect(listSent(sockets, "new_session")).toEqual([]);
  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
  expect(screen.queryByRole("status")).toBeNull();
});

test("an empty name leaves it to the control plane, after resuming the active session", () => {
  const { sockets } = picking();
  const box = nameBox();

  fireEvent.click(screen.getByRole("button", { name: "Start" }));

  expect(box.value).toBe("");
  expect(listSent(sockets, "attach")).toEqual([{ type: "attach", workspace: "w1", session: "s1" }]);
  expect(listSent(sockets, "new_session")).toEqual([{ type: "new_session", name: null }]);
});

test("esc in the name box goes back to the list", () => {
  const { sockets } = picking();
  const box = nameBox();

  press({ key: "Escape" }, box);

  expect(screen.queryByRole("textbox")).toBeNull();
  expect(sessionNames()).toEqual(["Resume main", "old", "older", "New session"]);
  expect(listSent(sockets, "new_session")).toEqual([]);
});

/** What the footer lists, each as `key description`. */
function footer(): string[] {
  return within(screen.getByRole("list", { name: "Keys" }))
    .queryAllByRole("listitem")
    .map((item) => item.textContent ?? "");
}

test("esc in the name box brings back the picker's keys that don't work while typing", () => {
  picking();
  const box = nameBox();
  const typing = footer();

  press({ key: "Escape" }, box);

  expect(typing).toEqual([]);
  expect(footer()).toEqual(["alt+w Workspaces", "ctrl+p Sessions", "ctrl+b Sidebar"]);
});

test("starting a session from the name box brings back the full list of keys", () => {
  const { sockets } = picking(sessionsCatalog(2, { active: false }));
  const box = nameBox();
  fireEvent.change(box, { target: { value: "auth" } });

  press({ key: "Enter" }, box);
  makeSnapshot(sockets, "s9", "auth", "w1");

  expect(footer()).toEqual([
    "enter Choose",
    "esc Leave",
    "i Type",
    "tab Next tab",
    "alt+t Conversations",
    "t Thinking",
    "ctrl+r Run tasks",
    "ctrl+s Stop run",
    "ctrl+x Stop turn",
    "alt+n Reset conversation",
    "ctrl+o Model",
    "ctrl+l Tools",
    "ctrl+y Effort",
    "ctrl+e Depth",
    "ctrl+k Reports",
    "alt+w Workspaces",
    "ctrl+p Sessions",
    "ctrl+b Sidebar",
  ]);
});

test("ctrl+p opens the session picker with the session viewed first, and esc closes it", () => {
  const { sockets } = picking();
  press({ key: "j", code: "KeyJ" });
  press({ key: "j", code: "KeyJ" });
  press({ key: "Enter" });
  makeSnapshot(sockets, "s3", "older", "w1");

  press({ key: "p", code: "KeyP", ctrlKey: true });

  expect(sessionNames()).toEqual(["● older", "main", "old", "New session"]);
  expect(screen.getByText("j/k move · enter open · r rename · x delete · esc close")).toBeTruthy();
  press({ key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByRole("heading", { level: 2, name: /^Conversation/ }).textContent).toBe(
    "Conversation — older · read-only",
  );
});

test("picking the session viewed closes the picker and sends nothing", () => {
  const { sockets } = onToday();
  const count = sockets.last.commands().length;

  press({ key: "p", code: "KeyP", ctrlKey: true });
  press({ key: "Enter" });

  expect(screen.queryByRole("dialog")).toBeNull();
  expect(listSent(sockets, "attach")).toHaveLength(1);
  expect(
    sockets.last
      .commands()
      .slice(count)
      .map((command) => command.payload.type),
  ).toEqual(["watch", "watch"]);
});

test("ctrl+p does nothing before the app views a session", () => {
  serveApp();

  press({ key: "p", code: "KeyP", ctrlKey: true });

  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  expect(screen.queryByRole("dialog", { name: "Sessions" })).toBeNull();
});

test("ctrl+p does nothing while typing in an input", () => {
  onToday();
  const input = document.body.appendChild(document.createElement("input"));

  press({ key: "p", code: "KeyP", ctrlKey: true }, input);

  expect(screen.queryByRole("dialog")).toBeNull();
  input.remove();
});

test("the title says nothing of read-only while the session viewed is the active one", () => {
  onToday();

  expect(screen.getByRole("heading", { level: 2, name: /^Conversation/ }).textContent).toBe(
    "Conversation — today",
  );
});
