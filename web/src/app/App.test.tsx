/** The app linked to a fake control plane: opening, the status line, and the link's modals. */

import { act, fireEvent, render, screen } from "@testing-library/react";
import { event, fakeDeps } from "../testing/fakes";
import { App } from "./App";
import { startLink } from "./connect";

const URL = "wss://cp/";

/** The app over fake sockets and a fake clock. */
function opened() {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: URL, version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} />);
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
    protocol_version: 3,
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
  const { unmount } = render(<App startLink={start} clock={fakes.clock} />);

  unmount();

  expect(fakes.sockets.last.closed).toBe(true);
});
