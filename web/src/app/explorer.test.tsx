/** Adding workspaces in the app: the explorer, adding by path or URL, and the clones' rows. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { CommandEnvelope, DirectoryListing } from "../protocol";
import { type FakeClock, type FakeSocket, fakeDeps } from "../testing/fakes";
import { FIELD_HINT } from "../view/explorer";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of no workspace or session. */
function receive(socket: Socket, payload: object): void {
  seq += 1;
  act(() => socket().receive({ seq, session: null, workspace: null, payload }));
}

const MINE = { id: "w1", label: "mine", path: "/src/mine", sessions: [] };
const APP = { id: "w9", label: "app", path: "/srv/projects/app", sessions: [] };
const CLONED = { id: "w7", label: "y", path: "/var/clones/y", sessions: [] };

/** A `Catalog` listing `workspaces`. */
function catalog(...workspaces: object[]): object {
  return { type: "catalog", agents: [], lanes: [], triggers: [], workspaces };
}

/** The app over fake sockets, welcomed and served `mine`, its workspace picker open. */
function serveApp(): { socket: Socket; clock: FakeClock } {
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
  greet(socket);
  return { socket, clock: fakes.clock };
}

/** Open `socket`, then welcome it and serve `mine`. */
function greet(socket: Socket): void {
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" });
  receive(socket, catalog(MINE));
}

const PROJECTS: DirectoryListing = {
  type: "directory_listing",
  path: "/srv/projects",
  parent: "/srv",
  entries: [
    { name: "app", is_repository: true, hidden: false },
    { name: "served", is_repository: true, hidden: false, workspace: "w1" },
    { name: "docs", is_repository: false, hidden: false },
    { name: ".cache", is_repository: false, hidden: true },
  ],
  total: 4,
};

const APP_DIR: DirectoryListing = {
  type: "directory_listing",
  path: "/srv/projects/app",
  parent: "/srv/projects",
  entries: [{ name: "src", is_repository: false, hidden: false }],
  total: 1,
};

/** Press `key` on what has focus. */
function press(key: string): void {
  fireEvent.keyDown(document.activeElement ?? document.body, { key });
}

/** The commands sent on `socket` of the types `types`. */
function listSent(socket: Socket, ...types: string[]): CommandEnvelope["payload"][] {
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((payload) => types.includes(payload.type));
}

/** The id of the command sent last on `socket`. */
function findLastCommandId(socket: Socket): string {
  return socket().commands().at(-1)?.command_id ?? "";
}

/** Accept the command sent last on `socket`. */
function acceptLast(socket: Socket): void {
  receive(socket, { type: "command_accepted", command_id: findLastCommandId(socket) });
}

/** Refuse the command sent last on `socket`, saying `message`. */
function refuseLast(socket: Socket, message: string, code = "invalid"): void {
  receive(socket, {
    type: "command_refused",
    command_id: findLastCommandId(socket),
    code,
    message,
  });
}

/** The rows of the dialog `name`. */
function listRows(name: string): string[] {
  const dialog = screen.queryByRole("dialog", { name });
  return dialog === null
    ? []
    : within(dialog)
        .queryAllByRole("listitem")
        .map((item) => within(item).getAllByRole("button")[0]?.textContent ?? "");
}

/** The explorer, if it shows. */
function findExplorer(): HTMLElement | null {
  return screen.queryByRole("dialog", { name: "Explorer" });
}

/** The row highlighted in the explorer. */
function findHighlighted(): string | null {
  return findExplorer()?.querySelector("[aria-current='true']")?.textContent ?? null;
}

/** The app serving `mine`, its explorer opened from the picker's last row by `enter`. */
function opened(): { socket: Socket; clock: FakeClock } {
  const served = serveApp();
  press("j");
  press("j");
  press("Enter");
  return served;
}

/** The app with its explorer listing `/srv/projects`, the answer to the first listing. */
function browseProjects(): Socket {
  const { socket } = opened();
  receive(socket, PROJECTS);
  acceptLast(socket);
  return socket;
}

/** The explorer's path or URL field. */
function findField(): HTMLInputElement {
  return screen.getByRole("textbox", { name: "Path or URL" }) as HTMLInputElement;
}

/** Type `text` in the explorer's field, then press `enter` in it. */
function submitTyped(text: string): void {
  const field = findField();
  act(() => field.focus());
  fireEvent.change(field, { target: { value: text } });
  fireEvent.keyDown(field, { key: "Enter" });
}

test("the workspace picker lists Add a path or URL… last", () => {
  serveApp();

  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
});

test("Add a path or URL… opens the explorer, which lists where the server starts", () => {
  const { socket } = opened();

  expect(findExplorer()).not.toBeNull();
  expect(listSent(socket, "list_directory")).toEqual([{ type: "list_directory", path: null }]);
  receive(socket, PROJECTS);

  expect(screen.getByRole("heading", { name: "/srv/projects" })).toBeTruthy();
  expect(listRows("Explorer")).toEqual(["⎇ app", "⎇ served (served)", "docs"]);
  expect(findHighlighted()).toBe("⎇ app");
});

test("a click on Add a path or URL… opens the explorer too", () => {
  const { socket } = serveApp();

  const picker = screen.getByRole("dialog", { name: "Workspaces" });
  fireEvent.click(within(picker).getByRole("button", { name: "Add a path or URL…" }));

  expect(findExplorer()).not.toBeNull();
  expect(listSent(socket, "list_directory")).toHaveLength(1);
});

test("entering a directory sends ListDirectory for it and lists it once it comes", () => {
  const socket = browseProjects();

  press("Enter");

  expect(listSent(socket, "list_directory").at(-1)).toEqual({
    type: "list_directory",
    path: "/srv/projects/app",
  });
  receive(socket, APP_DIR);
  expect(screen.getByRole("heading", { name: "/srv/projects/app" })).toBeTruthy();
  expect(listRows("Explorer")).toEqual(["src"]);
});

test("l lists the highlighted directory, h the one above, and a click another", () => {
  const socket = browseProjects();

  press("j");
  press("j");
  press("l");
  expect(listSent(socket, "list_directory").at(-1)).toMatchObject({ path: "/srv/projects/docs" });
  press("h");
  expect(listSent(socket, "list_directory").at(-1)).toMatchObject({ path: "/srv" });
  fireEvent.click(screen.getByRole("button", { name: "⎇ app" }));
  expect(listSent(socket, "list_directory").at(-1)).toMatchObject({ path: "/srv/projects/app" });
  fireEvent.click(screen.getByRole("button", { name: "Up" }));
  expect(listSent(socket, "list_directory").at(-1)).toMatchObject({ path: "/srv" });
});

test("a listing for another path waits for the one asked for to be accepted", () => {
  const socket = browseProjects();
  press("Enter");

  receive(socket, { ...APP_DIR, path: "/data/app" });
  expect(screen.getByRole("heading", { name: "/srv/projects" })).toBeTruthy();
  acceptLast(socket);

  expect(screen.getByRole("heading", { name: "/data/app" })).toBeTruthy();
});

test("a refused listing says why under the listing, which stays", () => {
  const socket = browseProjects();
  press("Enter");

  refuseLast(socket, "Permission denied: /srv/projects/app");

  expect(within(findExplorer() as HTMLElement).getByRole("alert").textContent).toBe(
    "Permission denied: /srv/projects/app",
  );
  expect(listRows("Explorer")).toEqual(["⎇ app", "⎇ served (served)", "docs"]);
});

/** Enter `app` from `/srv/projects` on `socket`, then ask for `/srv`: the id of the first ask. */
function askTwice(socket: Socket): string {
  press("Enter");
  const entered = findLastCommandId(socket);
  press("h");
  return entered;
}

/** Send the `/srv` listing on `socket` and accept the listing asked for last. */
function answerSrv(socket: Socket): void {
  receive(socket, { ...PROJECTS, path: "/srv", parent: "/" });
  acceptLast(socket);
}

test("a late accept of an earlier listing is left out, and the latest shows once accepted", () => {
  const socket = browseProjects();
  const entered = askTwice(socket);

  receive(socket, { type: "command_accepted", command_id: entered });
  expect(screen.getByRole("heading", { name: "/srv/projects" })).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  answerSrv(socket);

  expect(screen.getByRole("heading", { name: "/srv" })).toBeTruthy();
  press("Escape");
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a late refusal of an earlier listing says nothing, and the latest shows once accepted", () => {
  const socket = browseProjects();
  const entered = askTwice(socket);

  receive(socket, {
    type: "command_refused",
    command_id: entered,
    code: "invalid",
    message: "Permission denied: /srv/projects/app",
  });
  expect(screen.getByRole("heading", { name: "/srv/projects" })).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  answerSrv(socket);

  expect(screen.getByRole("heading", { name: "/srv" })).toBeTruthy();
  press("Escape");
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("enter on a workspace served opens its session picker", () => {
  browseProjects();

  press("j");
  press("Enter");

  expect(findExplorer()).toBeNull();
  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
});

test("focusing a row highlights it", () => {
  browseProjects();

  fireEvent.focus(screen.getByRole("button", { name: "docs" }));

  expect(findHighlighted()).toBe("docs");
});

test(". shows hidden directories, and again hides them", () => {
  browseProjects();

  press(".");
  expect(listRows("Explorer")).toContain(".cache");
  fireEvent.click(screen.getByRole("button", { name: "Hide hidden" }));
  expect(listRows("Explorer")).not.toContain(".cache");
});

test("adding /srv/projects/app sends AddWorkspace by its path, then opens its session picker", () => {
  const socket = browseProjects();

  press("a");

  expect(listSent(socket, "add_workspace")).toEqual([
    { type: "add_workspace", path: "/srv/projects/app", url: null },
  ]);
  acceptLast(socket);
  expect(findExplorer()).toBeNull();
  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
  receive(socket, catalog(MINE, APP));

  expect(screen.queryByRole("dialog", { name: "Workspaces" })).toBeNull();
  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
});

test("a repository's Add button adds it, and other directories have none", () => {
  const socket = browseProjects();

  expect(screen.queryByRole("button", { name: "Add docs" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Add app" }));

  expect(listSent(socket, "add_workspace")).toEqual([
    { type: "add_workspace", path: "/srv/projects/app", url: null },
  ]);
});

test("a refused add says why under the listing", () => {
  const socket = browseProjects();
  press("a");

  refuseLast(socket, "/srv/projects/app is outside the browsable root /srv/repos.");

  expect(within(findExplorer() as HTMLElement).getByRole("alert").textContent).toBe(
    "/srv/projects/app is outside the browsable root /srv/repos.",
  );
});

test("/ types in the field, where enter adds the path typed, and esc goes back", () => {
  const socket = browseProjects();

  press("/");
  expect(document.activeElement).toBe(findField());
  fireEvent.change(findField(), { target: { value: " /srv/projects/app " } });
  fireEvent.keyDown(findField(), { key: "Enter" });
  expect(listSent(socket, "add_workspace")).toEqual([
    { type: "add_workspace", path: "/srv/projects/app", url: null },
  ]);
  fireEvent.keyDown(findField(), { key: "Escape" });

  expect(document.activeElement).not.toBe(findField());
  expect(findExplorer()).not.toBeNull();
});

test("typing a URL sends AddWorkspace by its URL, back in the picker, its clone's row showing", () => {
  const socket = browseProjects();

  submitTyped("https://github.com/x/y");

  expect(listSent(socket, "add_workspace")).toEqual([
    { type: "add_workspace", url: "https://github.com/x/y", path: null },
  ]);
  acceptLast(socket);
  expect(findExplorer()).toBeNull();
  receive(socket, {
    type: "workspace_cloning",
    url: "https://github.com/x/y",
    name: "y",
    phase: "Receiving objects",
    percent: 42,
  });
  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    "Cloning y… 42%",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
});

test("a refused path typed says why in the field's hint", () => {
  const socket = browseProjects();
  submitTyped("relative");

  refuseLast(socket, "relative isn't an absolute path.");

  expect(within(findExplorer() as HTMLElement).getByRole("alert").textContent).toBe(
    "relative isn't an absolute path.",
  );
});

test("the field's Add button adds what's typed, and nothing typed sends nothing", () => {
  const socket = browseProjects();
  const add = within(findExplorer() as HTMLElement)
    .getAllByRole("button", { name: "Add" })
    .at(0);

  fireEvent.click(add as HTMLElement);
  expect(listSent(socket, "add_workspace")).toEqual([]);
  fireEvent.change(findField(), { target: { value: "/srv/x" } });
  fireEvent.click(add as HTMLElement);

  expect(listSent(socket, "add_workspace")).toEqual([
    { type: "add_workspace", path: "/srv/x", url: null },
  ]);
});

test("esc and the Back button go back to the workspace picker", () => {
  browseProjects();

  press("Escape");
  expect(findExplorer()).toBeNull();
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  press("Enter");
  fireEvent.click(screen.getByRole("button", { name: "Back" }));

  expect(findExplorer()).toBeNull();
});

/** The app with the clone of https://github.com/x/y added from its explorer, at 42%. */
function startCloning(): { socket: Socket; clock: FakeClock } {
  const served = opened();
  const { socket } = served;
  submitTyped("https://github.com/x/y");
  acceptLast(socket);
  receive(socket, {
    type: "workspace_cloning",
    url: "https://github.com/x/y",
    name: "y",
    phase: "Receiving objects",
    percent: 42,
  });
  return served;
}

test("a clone's row shows git's phase while it gives no percentage", () => {
  const { socket } = startCloning();

  receive(socket, {
    type: "workspace_cloning",
    url: "https://github.com/x/y",
    name: "y",
    phase: "Resolving deltas",
    percent: null,
  });

  expect(listRows("Workspaces")).toContain("Cloning y… Resolving deltas");
});

test("the clone's row is replaced by the workspace once it's served and listed", () => {
  const { socket } = startCloning();

  receive(socket, catalog(MINE, CLONED));
  receive(socket, {
    type: "workspace_cloning",
    url: "https://github.com/x/y",
    name: "y",
    phase: "Done",
    percent: 100,
    workspace: "w7",
  });

  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    "y · /var/clones/y",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
});

test("a git_failed error removes the clone's row and shows git's message", () => {
  const { socket } = startCloning();

  receive(socket, {
    type: "error_occurred",
    code: "git_failed",
    message: "Couldn't clone https://github.com/x/y: ERROR: Repository not found.",
    url: "https://github.com/x/y",
  });

  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
  expect(
    within(screen.getByRole("dialog", { name: "Workspaces" })).getByRole("alert").textContent,
  ).toBe("Couldn't clone https://github.com/x/y: ERROR: Repository not found.");
});

test("another frontend's clone failing removes its row and says nothing", () => {
  const { socket } = serveApp();
  receive(socket, {
    type: "workspace_cloning",
    url: "git@h:o/z.git",
    name: "z",
    phase: "Counting",
    percent: 3,
  });

  receive(socket, {
    type: "error_occurred",
    code: "git_failed",
    message: "No.",
    url: "git@h:o/z.git",
  });

  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
  expect(
    within(screen.getByRole("dialog", { name: "Workspaces" })).queryByRole("alert"),
  ).toBeNull();
});

test("reconnecting clears the clones' rows", () => {
  const { socket, clock } = startCloning();

  act(() => socket().closeWith(1006));
  act(() => clock.runNext());
  greet(socket);

  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
});

test("the highlight stays on Add a path or URL… as a clone's row comes", () => {
  const { socket } = serveApp();
  press("j");
  press("j");

  receive(socket, {
    type: "workspace_cloning",
    url: "git@h:o/z.git",
    name: "z",
    phase: "Counting",
    percent: 3,
  });

  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  expect(dialog.querySelector("[aria-current='true']")?.textContent).toBe("Add a path or URL…");
});

test("a listing truncated says how many more there are", () => {
  const { socket } = opened();

  receive(socket, { ...PROJECTS, truncated: true, total: 2004 });

  expect(screen.getByText("… 2000 more not shown: type the path in the field")).toBeTruthy();
});

const SRV: DirectoryListing = {
  type: "directory_listing",
  path: "/srv",
  parent: "/",
  entries: [
    { name: "projects", is_repository: false, hidden: false },
    { name: "public", is_repository: false, hidden: false },
  ],
  total: 2,
};

/** Type `text` in the explorer's field, then press `tab` in it; whether the browser may act on it. */
function completeTyped(text: string): boolean {
  const field = findField();
  act(() => field.focus());
  fireEvent.change(field, { target: { value: text } });
  return fireEvent.keyDown(field, { key: "Tab" });
}

/** The candidates listed under the explorer's field, if any. */
function findCandidates(): string | null {
  return findExplorer()?.querySelector(".candidates")?.textContent ?? null;
}

test("tab completes a path in the directory shown from its listing, focus kept in the field", () => {
  const { socket } = opened();
  receive(socket, SRV);
  acceptLast(socket);

  expect(completeTyped("/srv/pro")).toBe(false);

  expect(findField().value).toBe("/srv/projects/");
  expect(document.activeElement).toBe(findField());
  expect(listSent(socket, "list_directory")).toHaveLength(1);
});

test("tab completes as far as several agree, listing them under the field", () => {
  const { socket } = opened();
  receive(socket, SRV);
  acceptLast(socket);

  completeTyped("/srv/p");

  expect(findField().value).toBe("/srv/p");
  expect(findCandidates()).toBe("projects  public");
});

test("tab on a path outside the listing shown asks for its directory's and completes from it", () => {
  const socket = browseProjects();

  completeTyped("/srv/pro");
  expect(listSent(socket, "list_directory").at(-1)).toEqual({
    type: "list_directory",
    path: "/srv",
  });
  receive(socket, SRV);
  acceptLast(socket);

  expect(findField().value).toBe("/srv/projects/");
  expect(screen.getByRole("heading", { name: "/srv/projects" })).toBeTruthy();
  expect(listRows("Explorer")).toEqual(["⎇ app", "⎇ served (served)", "docs"]);
});

test("a listing to complete from refused says why in the field's hint", () => {
  const socket = browseProjects();

  completeTyped("/root/x");
  refuseLast(socket, "Permission denied: /root");

  expect(within(findExplorer() as HTMLElement).getByRole("alert").textContent).toBe(
    "Permission denied: /root",
  );
  expect(findField().value).toBe("/root/x");
});

test("a later tab clears a refusal from the field's hint", () => {
  const socket = browseProjects();
  completeTyped("/root/x");
  refuseLast(socket, "Permission denied: /root");

  completeTyped("/srv/pro");
  receive(socket, SRV);
  acceptLast(socket);

  const explorer = findExplorer() as HTMLElement;
  expect(within(explorer).queryByRole("alert")).toBeNull();
  expect(within(explorer).getByText(FIELD_HINT)).toBeTruthy();
  expect(findField().value).toBe("/srv/projects/");
});

test("shift+tab in the field is left to the browser", () => {
  const { socket } = opened();
  receive(socket, SRV);
  acceptLast(socket);
  const field = findField();
  act(() => field.focus());
  fireEvent.change(field, { target: { value: "/srv/pro" } });

  expect(fireEvent.keyDown(field, { key: "Tab", shiftKey: true })).toBe(true);

  expect(findField().value).toBe("/srv/pro");
  expect(findCandidates()).toBeNull();
  expect(listSent(socket, "list_directory")).toHaveLength(1);
});

test("tab on a URL does nothing", () => {
  const socket = browseProjects();
  const sent = socket().commands().length;

  completeTyped("https://github.com/x/y");

  expect(findField().value).toBe("https://github.com/x/y");
  expect(socket().commands()).toHaveLength(sent);
  expect(findCandidates()).toBeNull();
});

test("tab in the listing is left to the browser", () => {
  browseProjects();

  expect(fireEvent.keyDown(document.activeElement ?? document.body, { key: "Tab" })).toBe(true);
});
