/** Removing workspaces from the app's workspace picker: what's asked, what's sent, and refusals. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of the workspace `workspace`, or of none. */
function receive(socket: Socket, payload: object, workspace: string | null = null): void {
  seq += 1;
  act(() => socket().receive({ seq, session: null, workspace, payload }));
}

const MINE = { id: "w1", label: "mine", path: "/src/mine", sessions: [] };
const APP = { id: "w9", label: "app", path: "/srv/projects/app", sessions: [] };
const CLONED = { id: "w7", label: "y", path: "/var/clones/y", managed: true, sessions: [] };

/** A `Catalog` listing `workspaces`. */
function catalog(...workspaces: object[]): object {
  return { type: "catalog", agents: [], lanes: [], triggers: [], workspaces };
}

/** The app over fake sockets, welcomed and served `workspaces`, its workspace picker open. */
function serveApp(...workspaces: object[]): Socket {
  const fakes = fakeDeps();
  let made = 0;
  const newId = () => {
    made += 1;
    return `c${made}`;
  };
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={newId} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" });
  receive(socket, catalog(...workspaces));
  return socket;
}

/** Press the key `init` describes on `target`, by default the page. */
function press(init: object, target: Element = document.body): void {
  fireEvent.keyDown(target, init);
}

/** Press `x` on the picker's row `row`, moving the highlight there first. */
function removeRow(row: number): void {
  for (const _ of Array(row)) {
    press({ key: "j", code: "KeyJ" });
  }
  press({ key: "x", code: "KeyX" });
}

/** The modal asking whether to stop serving the workspace labelled `label`. */
function findQuestion(label: string): HTMLElement {
  return screen.getByRole("alertdialog", { name: `Stop serving ${label}` });
}

/** The choice `name` of the modal asking about `label`. */
function findChoice(label: string, name: string | RegExp): HTMLElement {
  return within(findQuestion(label)).getByRole("button", { name });
}

/** The payloads of the `RemoveWorkspace` commands sent on `socket`. */
function listRemovals(socket: Socket) {
  return socket()
    .commands()
    .filter((command) => command.payload.type === "remove_workspace")
    .map((command) => command.payload);
}

/** The labels the workspace picker's rows open with. */
function listRowLabels(): string[] {
  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  return within(dialog)
    .getAllByRole("listitem")
    .map((item) => within(item).getAllByRole("button")[0]?.textContent ?? "");
}

test("x on app, then enter on Keep its sessions, sends RemoveWorkspace of app", () => {
  const socket = serveApp(MINE, APP);

  removeRow(1);
  expect(findQuestion("app").textContent).toContain(
    "Its sessions can be kept, for when it's added again, or deleted with it.",
  );
  expect(document.activeElement).toBe(findChoice("app", "Keep its sessions"));
  press({ key: "Enter" }, findChoice("app", "Keep its sessions"));
  receive(socket, catalog(MINE));

  expect(listRemovals(socket)).toEqual([
    { type: "remove_workspace", workspace: "w9", purge: false },
  ]);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(listRowLabels()).toEqual([
    "mine · /src/mine",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
});

test("enter on Delete its sessions too sends RemoveWorkspace with purge", () => {
  const socket = serveApp(MINE, APP);

  removeRow(1);
  press({ key: "Enter" }, findChoice("app", "Delete its sessions too"));

  expect(listRemovals(socket)).toEqual([
    { type: "remove_workspace", workspace: "w9", purge: true },
  ]);
});

test("removing a clone orbit made names its directory, which deleting its sessions deletes", () => {
  const socket = serveApp(MINE, CLONED);

  removeRow(1);
  fireEvent.click(
    findChoice("y", "Delete its sessions too, and its clone directory /var/clones/y"),
  );

  expect(listRemovals(socket)).toEqual([
    { type: "remove_workspace", workspace: "w7", purge: true },
  ]);
});

test.each([
  ["esc on the modal", () => press({ key: "Escape" }, findChoice("app", "Keep its sessions"))],
  ["esc on the page", () => press({ key: "Escape" })],
  ["Cancel", () => fireEvent.click(findChoice("app", "Cancel"))],
])("%s removes nothing, back in the picker", (_, cancel) => {
  const socket = serveApp(MINE, APP);

  removeRow(1);
  cancel();

  expect(listRemovals(socket)).toEqual([]);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
});

test("a busy refusal shows under the list, with why", () => {
  const socket = serveApp(MINE, APP);

  removeRow(1);
  press({ key: "Enter" }, findChoice("app", "Keep its sessions"));
  const [removal] = socket()
    .commands()
    .filter((command) => command.payload.type === "remove_workspace");
  receive(socket, {
    type: "command_refused",
    command_id: removal?.command_id,
    code: "busy",
    message: "Can't remove /srv/projects/app: tasks are running.",
  });

  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  expect(within(dialog).getByRole("alert").textContent).toBe(
    "Can't remove /srv/projects/app: tasks are running.",
  );
  expect(listRowLabels()).toContain("app · /srv/projects/app");
});

test("removing the workspace the app is on leaves the picker open, where esc does nothing", () => {
  const socket = serveApp({ ...MINE, sessions: [{ id: "s1", name: "today", active: true }] }, APP);
  press({ key: "Enter" });
  press({ key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } }, "w1");
  press({ key: "∑", code: "KeyW", altKey: true });

  removeRow(0);
  press({ key: "Enter" }, findChoice("mine", "Keep its sessions"));
  receive(socket, catalog(APP));
  press({ key: "Escape" });

  expect(listRemovals(socket)).toEqual([
    { type: "remove_workspace", workspace: "w1", purge: false },
  ]);
  expect(listRowLabels()).toEqual([
    "app · /srv/projects/app",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
  expect(screen.getByText("j/k move · enter open · x remove")).toBeTruthy();
});

test("x on the Add a path or URL… row does nothing", () => {
  const socket = serveApp(MINE);

  removeRow(1);

  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(listRemovals(socket)).toEqual([]);
});

test("a workspace row's Remove button asks whether to stop serving it", () => {
  serveApp(MINE, APP);

  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  const [, appRemove] = within(dialog).getAllByRole("button", { name: "Remove" });
  fireEvent.click(appRemove as HTMLElement);

  expect(findQuestion("app")).toBeTruthy();
});
