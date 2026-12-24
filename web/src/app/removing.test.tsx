import { fireEvent, screen, within } from "@testing-library/react";
import { receive as receiveFrom, type Socket, serveApp, TODAY } from "../testing/app";

function receive(socket: Socket, payload: object, workspace: string | null = null): void {
  receiveFrom(socket, payload, null, workspace);
}

const MINE = { id: "w1", label: "mine", path: "/src/mine", sessions: [] };
const APP = { id: "w9", label: "app", path: "/srv/projects/app", sessions: [] };
const CLONED = { id: "w7", label: "y", path: "/var/clones/y", managed: true, sessions: [] };

function catalog(...workspaces: object[]): object {
  return { type: "catalog", agents: [], lanes: [], triggers: [], workspaces };
}

function press(init: object, target: Element = document.body): void {
  fireEvent.keyDown(target, init);
}

function removeRow(row: number): void {
  for (const _ of Array(row)) {
    press({ key: "j", code: "KeyJ" });
  }
  press({ key: "x", code: "KeyX" });
}

function findQuestion(label: string): HTMLElement {
  return screen.getByRole("alertdialog", { name: `Stop serving ${label}` });
}

function findChoice(label: string, name: string | RegExp): HTMLElement {
  return within(findQuestion(label)).getByRole("button", { name });
}

function listRemovals(socket: Socket) {
  return socket()
    .commands()
    .filter((command) => command.payload.type === "remove_workspace")
    .map((command) => command.payload);
}

function listRowLabels(): string[] {
  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  return within(dialog)
    .getAllByRole("listitem")
    .map((item) => within(item).getAllByRole("button")[0]?.textContent ?? "");
}

test("x on app, then enter on Keep its sessions, sends RemoveWorkspace of app", () => {
  const socket = serveApp(catalog(MINE, APP)).socket;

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
  const socket = serveApp(catalog(MINE, APP)).socket;

  removeRow(1);
  press({ key: "Enter" }, findChoice("app", "Delete its sessions too"));

  expect(listRemovals(socket)).toEqual([
    { type: "remove_workspace", workspace: "w9", purge: true },
  ]);
});

test("removing a clone orbit made names its directory, which deleting its sessions deletes", () => {
  const socket = serveApp(catalog(MINE, CLONED)).socket;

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
  const socket = serveApp(catalog(MINE, APP)).socket;

  removeRow(1);
  cancel();

  expect(listRemovals(socket)).toEqual([]);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
});

test("a busy refusal shows under the list, with why", () => {
  const socket = serveApp(catalog(MINE, APP)).socket;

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
  const socket = serveApp(catalog({ ...MINE, sessions: [TODAY] }, APP)).socket;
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
  const socket = serveApp(catalog(MINE)).socket;

  removeRow(1);

  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(listRemovals(socket)).toEqual([]);
});

test("a workspace row's Remove button asks whether to stop serving it", () => {
  serveApp(catalog(MINE, APP));

  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  const [, appRemove] = within(dialog).getAllByRole("button", { name: "Remove" });
  fireEvent.click(appRemove as HTMLElement);

  expect(findQuestion("app")).toBeTruthy();
});
