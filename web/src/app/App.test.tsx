/** The app linked to a fake control plane: opening, the status line, and the link's modals. */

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
function opened() {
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
  const { sockets } = opened();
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
  expect(screen.getByText("mine")).toBeTruthy();
  expect(screen.getByText("/src/theirs")).toBeTruthy();
  expect(screen.getByText("read-only")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toBe(`Connected to ${URL}`);
});

test("a lost link shows reconnecting, and after two minutes asks whether to keep trying", () => {
  const { sockets, clock } = opened();
  happen(() => sockets.last.open());

  happen(() => sockets.last.closeWith(1006));
  expect(screen.getByRole("status").textContent).toBe(`Reconnecting to ${URL}…`);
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
  const { sockets, clock } = opened();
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
  const { sockets, clock } = opened();
  happen(() => sockets.last.closeWith(1006));
  happen(() => clock.advance(120_000));

  fireEvent.keyDown(screen.getByRole("button", { name: "Disconnect" }), { key: "Escape" });

  expect(screen.queryByRole("alertdialog")).toBeNull();
  happen(() => sockets.last.closeWith(1006));
  happen(() => clock.advance(10_000));
  expect(sockets.opened).toHaveLength(3);
  expect(sockets.last.closed).toBe(false);
});

test("Disconnect shows the disconnected page, and Reconnect connects anew", () => {
  const { sockets, clock } = opened();
  happen(() => sockets.last.closeWith(1006));
  happen(() => clock.advance(120_000));
  const retrying = sockets.last;

  fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));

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
  expect(screen.getByRole("status").textContent).toBe(`Connected to ${URL}`);
});

test("a control plane going away shows the stopped modal at once, Keep trying focused", () => {
  const { sockets, clock } = opened();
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
  const { sockets, clock } = opened();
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
    const { sockets, clock } = opened();
    happen(() => sockets.last.open());

    happen(() => sockets.last.closeWith(code, reason));

    const dialog = screen.getByRole("alertdialog", { name: title });
    expect(dialog.textContent).toContain(text);
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual([
      "Reconnect",
    ]);
    expect(clock.pendingDelays()).toEqual([]);
    fireEvent.keyDown(screen.getByRole("button", { name: "Reconnect" }), { key: "Enter" });
    expect(sockets.opened).toHaveLength(2);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  },
);

test("a close with 4502 retries", () => {
  const { sockets, clock } = opened();
  happen(() => sockets.last.open());

  happen(() => sockets.last.closeWith(4502, "control plane unreachable"));

  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(clock.pendingDelays()).toContain(500);
});

test("a frame that isn't JSON ends the link with a Disconnected modal", () => {
  const { sockets } = opened();
  happen(() => sockets.last.open());

  happen(() => sockets.last.receive("{nope"));

  expect(screen.getByRole("alertdialog", { name: "Disconnected" }).textContent).toContain(
    "An event can't be read: Not JSON",
  );
});

test("a malformed catalog ends the link with a Disconnected modal", () => {
  const { sockets } = opened();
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
function served() {
  const fakes = opened();
  happen(() => fakes.sockets.last.open());
  happen(() => fakes.sockets.last.receive(WELCOME));
  happen(() => fakes.sockets.last.receive(SERVED));
  return fakes;
}

/** The text of the picker's rows. */
function rows(): string[] {
  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  return within(dialog)
    .getAllByRole("button")
    .map((row) => row.textContent ?? "");
}

/** Press the key `init` describes on `target`, by default the page. */
function press(init: object, target: Element = document.body): void {
  fireEvent.keyDown(target, init);
}

/** The payloads of the commands of `type` sent on the socket opened last. */
function sentOf(sockets: ReturnType<typeof fakeDeps>["sockets"], type: string) {
  return sockets.last
    .commands()
    .filter((command) => command.payload.type === type)
    .map((command) => command.payload);
}

test("the picker lists the workspaces with their active sessions, agents, waits and read-only", () => {
  const { sockets } = served();

  expect(rows()).toEqual([
    "mine · /src/mine · today, running",
    `theirs · /src/theirs · ${LONG_NAME}, idle · read-only`,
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

test("the picker watches the control-plane stream while it's open, and stops once closed", () => {
  const { sockets } = served();
  expect(sentOf(sockets, "watch")).toEqual([{ type: "watch", streams: ["control_plane"] }]);
  expect(sockets.last.commands().at(-1)).toMatchObject({ workspace: null, session: null });

  press({ key: "Enter" });
  happen(() =>
    sockets.last.receive(
      event(5, { type: "snapshot", session: { id: "s1", name: "today" } }, "w1"),
    ),
  );

  expect(sentOf(sockets, "watch")).toEqual([
    { type: "watch", streams: ["control_plane"] },
    { type: "watch", streams: [] },
  ]);
});

test("j then enter attaches to the second workspace's active session, its snapshot titling the window", () => {
  const { sockets } = served();

  press({ key: "j", code: "KeyJ" });
  press({ key: "Enter" });

  expect(sentOf(sockets, "attach")).toEqual([{ type: "attach", workspace: "w2", session: "s2" }]);
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  happen(() =>
    sockets.last.receive(
      event(5, { type: "snapshot", session: { id: "s2", name: LONG_NAME } }, "w2"),
    ),
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("list", { name: "Workspaces" })).toBeNull();
  expect(screen.getByRole("heading", { level: 2 }).textContent).toBe(
    `Conversation — ${LONG_NAME.slice(0, 29)}…`,
  );
});

test("a click on a row attaches to its workspace's active session", () => {
  const { sockets } = served();

  fireEvent.click(screen.getByRole("button", { name: "mine · /src/mine · today, running" }));

  expect(sentOf(sockets, "attach")).toEqual([{ type: "attach", workspace: "w1", session: "s1" }]);
});

test("a refused Attach shows why under the list and keeps the picker open", () => {
  const { sockets } = served();
  press({ key: "Enter" });
  const attach = sockets.last.commands().find((command) => command.payload.type === "attach");

  happen(() =>
    sockets.last.receive(
      event(5, {
        type: "command_refused",
        command_id: attach?.command_id,
        code: "unknown",
        message: "No such session",
      }),
    ),
  );

  expect(screen.getByRole("alert").textContent).toBe("No such session");
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
});

test("a refusal nothing awaits shows under the list too", () => {
  const { sockets } = served();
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
  happen(() => sockets.last.receive(event(4, { type: "command_accepted", command_id: "c9" })));

  expect(screen.getByRole("alert").textContent).toBe("No stream");
});

test("picking while the link is down is refused saying Not connected", () => {
  const { sockets } = served();
  happen(() => sockets.last.closeWith(1006));

  press({ key: "Enter" });

  expect(screen.getByRole("alert").textContent).toBe("Not connected");
});

test("esc does nothing before a workspace is picked, and closes the picker after", () => {
  const { sockets } = served();

  press({ key: "Escape" });
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  press({ key: "Enter" });
  happen(() =>
    sockets.last.receive(
      event(5, { type: "snapshot", session: { id: "s1", name: "today" } }, "w1"),
    ),
  );
  press({ key: "∑", code: "KeyW", altKey: true });
  expect(screen.getByText("j/k move · enter open · esc close")).toBeTruthy();
  press({ key: "Escape" });

  expect(screen.queryByRole("dialog")).toBeNull();
});

test("alt+w opens the picker again, but not while typing in an input", () => {
  const { sockets } = served();
  press({ key: "Enter" });
  happen(() =>
    sockets.last.receive(
      event(5, { type: "snapshot", session: { id: "s1", name: "today" } }, "w1"),
    ),
  );
  const input = document.body.appendChild(document.createElement("input"));

  press({ key: "∑", code: "KeyW", altKey: true }, input);
  expect(screen.queryByRole("dialog")).toBeNull();
  press({ key: "∑", code: "KeyW", altKey: true });

  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  input.remove();
});

test("a catalog without the workspace the app is on reopens the picker, where esc does nothing", () => {
  const { sockets } = served();
  press({ key: "Enter" });
  happen(() =>
    sockets.last.receive(
      event(5, { type: "snapshot", session: { id: "s1", name: "today" } }, "w1"),
    ),
  );

  happen(() =>
    sockets.last.receive(
      event(6, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces: [] }),
    ),
  );
  press({ key: "Escape" });

  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  expect(screen.getByText("No workspaces are served.")).toBeTruthy();
  press({ key: "Enter" });
  expect(sentOf(sockets, "attach")).toHaveLength(1);
});

test("picking a workspace with no active session says so", () => {
  const { sockets } = served();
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

  expect(screen.getByRole("alert").textContent).toBe("bare has no active session to open.");
  expect(sentOf(sockets, "attach")).toEqual([]);
});

test("the picker's keys do nothing while a modal asks about the link", () => {
  const { sockets } = served();
  happen(() => sockets.last.closeWith(1001, "shutting down"));

  press({ key: "j", code: "KeyJ" }, screen.getByRole("alertdialog"));

  expect(screen.getAllByRole("button", { current: true })[0]?.textContent).toContain("mine");
});
