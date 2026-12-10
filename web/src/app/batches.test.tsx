/** The batches in the app: their rows in the workspace picker, the batch view and its toasts. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeClock, type FakeSocket, fakeDeps } from "../testing/fakes";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of the workspace `workspace`, or of none. */
function receive(socket: Socket, payload: object, workspace: string | null = null): void {
  seq += 1;
  act(() => socket().receive({ seq, session: null, workspace, payload }));
}

const STAGES = [
  { title: "Analyse", goal: "Survey it." },
  { title: "Find bugs", goal: "Find them." },
];
const MINE = { id: "w0", label: "mine", path: "/src/mine", sessions: [] };
const ONE = {
  id: "W1",
  label: "one",
  path: "/src/one",
  sessions: [
    { id: "t1", name: "today", active: true },
    { id: "s1", name: "batch: bug-sweep" },
  ],
};
const TWO = { id: "W2", label: "two", path: "/src/two", sessions: [] };
const HUB = { id: "H", label: "hub", path: "/src/hub", sessions: [] };
const RUNNING_ONE = {
  repo: "/src/one",
  workspace_id: "W1",
  stage: 1,
  state: "running",
  reason: "",
  phase: 3,
};
const QUEUED_TWO = {
  ...RUNNING_ONE,
  repo: "/src/two",
  workspace_id: "W2",
  stage: 0,
  state: "queued",
  phase: 0,
};
const STUCK_THREE = {
  ...QUEUED_TWO,
  repo: "/code/three",
  workspace_id: null,
  state: "stuck",
  reason: "no tests",
};

/** The batch `bug-sweep` in `state`, over `repos`, its hub at `/src/hub`. */
function sweep(state = "running", repos: object[] = [RUNNING_ONE, QUEUED_TWO, STUCK_THREE]) {
  const spec = { name: "bug-sweep", repos: [], stages: STAGES, hub: "/src/hub" };
  return { name: "bug-sweep", state, repos, spec };
}

/** A `Catalog` listing `workspaces` and `batches`. */
function catalog(workspaces: object[], batches: object[] = []): object {
  return { type: "catalog", agents: [], lanes: [], triggers: [], workspaces, batches };
}

/** The app over fake sockets, welcomed and sent `served`, its workspace picker open. */
function serveApp(served: object): { socket: Socket; clock: FakeClock } {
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
  receive(socket, served);
  return { socket, clock: fakes.clock };
}

/** The app served the workspaces and the running batch `bug-sweep`. */
function serveSweep(state = "running"): Socket {
  return serveApp(catalog([MINE, ONE, TWO, HUB], [sweep(state)])).socket;
}

/** Press the key `init` describes on `target`, by default the page. */
function press(init: object, target: Element = document.body): void {
  fireEvent.keyDown(target, init);
}

/** Press the letter `key` on the page. */
function pressLetter(key: string): void {
  press({ key, code: `Key${key.toUpperCase()}`, shiftKey: key !== key.toLowerCase() });
}

/** The row labels of the dialog `name`. */
function listRows(name: string): string[] {
  const dialog = screen.getByRole("dialog", { name });
  return within(dialog)
    .getAllByRole("listitem")
    .map((item) => within(item).getAllByRole("button")[0]?.textContent ?? "");
}

/** The batch page's repository rows, each its cells' words joined as the TUI's line joins them. */
function listRepoRows(): string[] {
  const table = within(findBatchView()).getByRole("table", { name: "Batch" });
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent ?? "")
        .filter((text) => text !== "" && text !== "Open session")
        .join(" · "),
    );
}

/** The Open session button of the batch page's repository row `index`. */
function findOpenButton(index: number): HTMLElement {
  const buttons = within(findBatchView()).getAllByRole("button", { name: "Open session" });
  return buttons[index] as HTMLElement;
}

/** Open the batch view from the workspace picker, its batch's row being `row`. */
function openBatch(row = 1): void {
  for (const _ of Array(row)) {
    pressLetter("j");
  }
  press({ key: "Enter" });
}

/** The payloads of the commands of the type `type` sent on `socket`. */
function listSent(socket: Socket, type: string) {
  return socket()
    .commands()
    .filter((command) => command.payload.type === type)
    .map((command) => command.payload);
}

/** The id of the command of the type `type` sent last on `socket`. */
function lastId(socket: Socket, type: string): string {
  const sent = socket()
    .commands()
    .filter((command) => command.payload.type === type);
  return sent.at(-1)?.command_id ?? "";
}

/** The batch view's dialog. */
function findBatchView(): HTMLElement {
  return screen.getByRole("dialog", { name: "Batch" });
}

/** The batch page's head: its batch's name and the state its pill shows, `bug-sweep · running`. */
function readHead(): string {
  const page = findBatchView();
  const name = within(page).getByRole("heading").textContent;
  return `${name} · ${page.querySelector("header .pill")?.textContent}`;
}

test("a running batch's row counts its repositories, as the TUI words it", () => {
  const counts = { done: 37, running: 4, stuck: 2, queued: 57 };
  const repos = Object.entries(counts).flatMap(([state, count]) =>
    Array.from({ length: count }, (_, index) => ({
      ...QUEUED_TWO,
      repo: `/src/${state}${index}`,
      workspace_id: null,
      state,
    })),
  );
  serveApp(catalog([MINE], [sweep("running", repos)]));

  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    "Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
});

test("a batch hides its repositories' and its hub's workspaces until it's deleted", () => {
  const socket = serveSweep();

  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    "Batch bug-sweep · running · 0/3 done · 1 running · 1 stuck",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);

  receive(socket, { type: "batch_deleted", name: "bug-sweep" });

  expect(listRows("Workspaces")).toEqual([
    "mine · /src/mine",
    expect.stringMatching(/^one · \/src\/one/),
    "two · /src/two",
    "hub · /src/hub",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
});

test("the highlight stays on a batch's row as deleting the batch above brings back its workspaces", () => {
  const lint = { ...sweep("running", [STUCK_THREE]), name: "lint", spec: { name: "lint" } };
  const socket = serveApp(catalog([MINE, ONE, TWO, HUB], [sweep(), lint])).socket;

  pressLetter("j");
  pressLetter("j");
  receive(socket, { type: "batch_deleted", name: "bug-sweep" });
  press({ key: "Enter" });

  expect(readHead()).toBe("lint · running");
});

test("the highlight stays on a batch's row as BatchChanged hides a workspace above it", () => {
  const socket = serveApp(catalog([MINE, ONE, TWO, HUB], [sweep("running", [RUNNING_ONE])])).socket;

  pressLetter("j");
  pressLetter("j");
  receive(socket, { type: "batch_changed", batch: sweep("running", [RUNNING_ONE, QUEUED_TWO]) });
  press({ key: "Enter" });

  expect(readHead()).toBe("bug-sweep · running");
});

test("enter on a batch's row opens its view, listing its repositories", () => {
  serveSweep();

  openBatch();

  expect(readHead()).toBe("bug-sweep · running");
  expect(findBatchView().querySelector(".batch-meta")?.textContent).toBe(
    "3 repositories · 2 stages",
  );
  expect(listRepoRows()).toEqual([
    "one · 2/2 Find bugs · running phase 3",
    "two · 1/2 Analyse · queued · no session yet",
    "/code/three · 1/2 Analyse · stuck no tests · no session yet",
  ]);
});

test("a stuck repository's state shows as a pill in its tone, its reason muted after it", () => {
  serveSweep();

  openBatch();
  const stuck = within(findBatchView()).getAllByRole("row")[3] as HTMLElement;

  expect(stuck.querySelector(".pill.warn")?.textContent).toBe("stuck");
  expect(stuck.querySelector(".repo-detail")?.textContent).toBe("no tests");
});

test("a queued repository without its batch session shows no session yet, without a button", () => {
  serveSweep();

  openBatch();
  const queued = within(findBatchView()).getAllByRole("row")[2] as HTMLElement;

  expect(queued.querySelector(".pill.plain")?.textContent).toBe("queued");
  expect(queued.querySelector(".no-session")?.textContent).toBe("no session yet");
  expect(within(queued).queryByRole("button")).toBeNull();
});

test("the batch page has no line of key hints under its table", () => {
  serveSweep();

  openBatch();

  expect(findBatchView().querySelector(".hint")).toBeNull();
  expect(findBatchView().textContent).not.toContain("j/k move");
});

test("the batch view fills the centre column as a page, the nav beside it and no picker over it", () => {
  serveSweep();

  openBatch();

  const page = findBatchView();
  expect(page.className).toBe("page");
  expect(page.parentElement?.tagName).toBe("MAIN");
  expect(screen.getByRole("navigation")).toBeTruthy();
  expect(screen.queryByRole("dialog", { name: "Workspaces" })).toBeNull();
  expect(document.activeElement).toBe(page);
});

test("the batch page heads with its name and state, and counts its repositories by state", () => {
  serveSweep();

  openBatch();
  const page = findBatchView();

  expect(within(page).getByRole("heading", { name: "bug-sweep" })).toBeTruthy();
  expect(page.querySelector(".pill.running")?.textContent).toBe("running");
  expect([...page.querySelectorAll(".batch-count")].map((count) => count.textContent)).toEqual([
    "Done0 / 3",
    "Running1",
    "Waiting1",
    "Stuck1",
    "Failed0",
  ]);
  expect(
    [...page.querySelectorAll(".batch-progress > span")].map((part) => [
      part.className,
      (part as HTMLElement).style.width,
    ]),
  ).toEqual([
    ["part-running", "33.3333%"],
    ["part-warn", "33.3333%"],
  ]);
});

test("each repository's state shows with its status icon, named by the state", () => {
  serveSweep();

  openBatch();
  const table = within(findBatchView()).getByRole("table", { name: "Batch" });

  expect(
    within(table)
      .getAllByRole("img")
      .map((icon) => [icon.className, icon.getAttribute("aria-label")]),
  ).toEqual([
    ["status running", "running"],
    ["status pending", "queued"],
    ["status stopped", "stuck"],
  ]);
  expect(
    within(table)
      .getAllByRole("columnheader")
      .map((head) => head.textContent),
  ).toEqual(["Repository", "Stage", "State", ""]);
});

test("the batch page's buttons show their keys, a stopped batch's pill its state", () => {
  serveSweep("stopped");

  openBatch();
  const page = findBatchView();

  expect(
    within(page)
      .getAllByRole("button")
      .slice(0, 5)
      .map((button) => [button.textContent, button.title]),
  ).toEqual([
    ["Stops", "Stop (s)"],
    ["Stop nowS", "Stop now (S)"],
    ["Resumer", "Resume (r)"],
    ["Deletex", "Delete (x)"],
    ["Backesc", "Back (esc)"],
  ]);
  expect(page.querySelector(".pill.warn")?.textContent).toBe("stopped");
});

test("Open session on a started repository attaches to its batch session, as enter does", () => {
  const socket = serveSweep();

  openBatch();
  fireEvent.click(findOpenButton(0));

  expect(listSent(socket, "attach")).toEqual([{ type: "attach", workspace: "W1", session: "s1" }]);
  expect(screen.queryByRole("dialog", { name: "Batch" })).toBeNull();
});

test("a repository's row focused takes the highlight", () => {
  const socket = serveSweep();

  openBatch();
  pressLetter("j");
  fireEvent.focus(findOpenButton(0));
  press({ key: "Enter" });

  expect(listSent(socket, "attach")).toEqual([{ type: "attach", workspace: "W1", session: "s1" }]);
});

test("j on a focused repository row moves focus with the highlight, so enter and space agree", () => {
  const started = { ...TWO, sessions: [{ id: "s2", name: "batch: bug-sweep" }] };
  const socket = serveApp(catalog([MINE, ONE, started, HUB], [sweep()])).socket;
  openBatch();
  const first = findOpenButton(0);
  act(() => first.focus());

  press({ key: "j", code: "KeyJ" }, first);

  const second = findOpenButton(1);
  expect(document.activeElement).toBe(second);
  press({ key: "Enter" }, second);
  expect(listSent(socket, "attach")).toEqual([{ type: "attach", workspace: "W2", session: "s2" }]);
});

test("j from a focused row onto one without a session hands focus to the page", () => {
  const socket = serveSweep();
  openBatch();
  const first = findOpenButton(0);
  act(() => first.focus());

  press({ key: "j", code: "KeyJ" }, first);

  expect(document.activeElement).toBe(findBatchView());
  press({ key: "Enter" });
  expect(within(findBatchView()).getByRole("alert").textContent).toBe("Not started yet.");
  expect(listSent(socket, "attach")).toEqual([]);
});

test("x on a batch's row asks nothing", () => {
  serveSweep();

  pressLetter("j");
  pressLetter("x");

  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(screen.queryByRole("dialog", { name: "Batch" })).toBeNull();
});

test("s stops the running batch letting its phases finish", () => {
  const socket = serveSweep();

  openBatch();
  pressLetter("s");

  expect(listSent(socket, "stop_batch")).toEqual([
    { type: "stop_batch", name: "bug-sweep", mode: "finish" },
  ]);
});

test("S asks how much running work stopping now cancels, and y stops it now", () => {
  const socket = serveSweep();

  openBatch();
  pressLetter("S");
  const asking = screen.getByRole("alertdialog", { name: "Stop the batch now" });
  expect(asking.textContent).toContain("Cancel the running work in 1 repository?");
  pressLetter("y");

  expect(listSent(socket, "stop_batch")).toEqual([
    { type: "stop_batch", name: "bug-sweep", mode: "now" },
  ]);
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

test("n or esc answers no, sending nothing", () => {
  const socket = serveSweep();

  openBatch();
  pressLetter("S");
  pressLetter("n");
  pressLetter("x");
  press({ key: "Escape" });

  expect(listSent(socket, "stop_batch")).toEqual([]);
  expect(listSent(socket, "delete_batch")).toEqual([]);
  expect(findBatchView()).toBeTruthy();
});

test("the confirmation's buttons answer it too", () => {
  const socket = serveSweep();

  openBatch();
  pressLetter("x");
  fireEvent.click(screen.getByRole("button", { name: "delete" }));

  expect(listSent(socket, "delete_batch")).toEqual([{ type: "delete_batch", name: "bug-sweep" }]);
});

test("r resumes a stopped batch, once BatchChanged says it's stopped", () => {
  const socket = serveSweep();

  openBatch();
  pressLetter("r");
  expect(listSent(socket, "resume_batch")).toEqual([]);
  receive(socket, { type: "batch_changed", batch: sweep("stopped") });
  pressLetter("r");
  pressLetter("s");

  expect(listSent(socket, "resume_batch")).toEqual([{ type: "resume_batch", name: "bug-sweep" }]);
  expect(listSent(socket, "stop_batch")).toEqual([]);
  expect(readHead()).toBe("bug-sweep · stopped");
});

test("x then y deletes the batch, and BatchDeleted closes the view, bringing its workspaces back", () => {
  const socket = serveSweep("stopped");

  openBatch();
  pressLetter("x");
  expect(screen.getByRole("alertdialog", { name: "Delete the batch" }).textContent).toContain(
    "Delete batch bug-sweep? Its sessions are kept.",
  );
  pressLetter("y");
  receive(socket, { type: "batch_deleted", name: "bug-sweep" });

  expect(listSent(socket, "delete_batch")).toEqual([{ type: "delete_batch", name: "bug-sweep" }]);
  expect(screen.queryByRole("dialog", { name: "Batch" })).toBeNull();
  expect(listRows("Workspaces")).toHaveLength(6);
});

test("a refusal shows under the list until the next change is sent", () => {
  const socket = serveSweep();

  openBatch();
  pressLetter("x");
  pressLetter("y");
  receive(socket, {
    type: "command_refused",
    command_id: lastId(socket, "delete_batch"),
    code: "busy",
    message: "Stop the batch first.",
  });
  expect(within(findBatchView()).getByRole("alert").textContent).toBe("Stop the batch first.");
  pressLetter("s");

  expect(within(findBatchView()).queryByRole("alert")).toBeNull();
});

test("the buttons act as the keys do, each enabled only where it applies", () => {
  const socket = serveSweep();

  openBatch();
  const view = within(findBatchView());
  expect((view.getByRole("button", { name: "Resume" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(view.getByRole("button", { name: "Stop" }));
  fireEvent.click(view.getByRole("button", { name: "Stop now" }));
  fireEvent.click(screen.getByRole("button", { name: "stop now" }));
  fireEvent.click(view.getByRole("button", { name: "Back" }));

  expect(listSent(socket, "stop_batch")).toEqual([
    { type: "stop_batch", name: "bug-sweep", mode: "finish" },
    { type: "stop_batch", name: "bug-sweep", mode: "now" },
  ]);
  expect(screen.queryByRole("dialog", { name: "Batch" })).toBeNull();
});

test("the Resume and Delete buttons resume and ask to delete a finished batch", () => {
  const socket = serveSweep("finished");

  openBatch();
  const view = within(findBatchView());
  fireEvent.click(view.getByRole("button", { name: "Resume" }));
  fireEvent.click(view.getByRole("button", { name: "Delete" }));

  expect(listSent(socket, "resume_batch")).toHaveLength(1);
  expect(screen.getByRole("alertdialog", { name: "Delete the batch" })).toBeTruthy();
});

test("enter on a repository with its batch session attaches to it, closing the pickers", () => {
  const socket = serveSweep();

  openBatch();
  press({ key: "Enter" });

  expect(listSent(socket, "attach")).toEqual([{ type: "attach", workspace: "W1", session: "s1" }]);
  const attach = socket()
    .commands()
    .find((command) => command.payload.type === "attach");
  expect(attach?.workspace).toBe("W1");
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("a repository without its batch session says it's not started yet, sending nothing", () => {
  const socket = serveSweep();

  openBatch();
  pressLetter("j");
  press({ key: "Enter" });

  expect(listSent(socket, "attach")).toEqual([]);
  expect(within(findBatchView()).getByRole("alert").textContent).toBe("Not started yet.");
});

test("a refused attach opens the repository's session picker, saying why", () => {
  const socket = serveSweep();

  openBatch();
  fireEvent.click(findOpenButton(0));
  receive(socket, {
    type: "command_refused",
    command_id: lastId(socket, "attach"),
    code: "busy",
    message: "No.",
  });

  expect(screen.getByRole("dialog", { name: "Sessions" }).textContent).toContain("No.");
});

test("the highlight stays on its repository as BatchChanged moves it, and esc goes back", () => {
  const socket = serveSweep();

  openBatch();
  pressLetter("j");
  receive(socket, { type: "batch_changed", batch: sweep("running", [QUEUED_TWO, RUNNING_ONE]) });
  press({ key: "Enter" });
  expect(within(findBatchView()).getByRole("alert").textContent).toBe("Not started yet.");
  press({ key: "Escape" });

  expect(screen.queryByRole("dialog", { name: "Batch" })).toBeNull();
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
});

/** The batch page's chip whose words start with `label`. */
function findChip(label: string): HTMLElement {
  const chips = within(findBatchView()).getByRole("group", { name: "Repository states" });
  return within(chips).getByRole("button", { name: new RegExp(`^${label} `) });
}

/** The box filtering the batch page's repositories. */
function findFilterBox(): HTMLInputElement {
  return within(findBatchView()).getByRole("textbox", {
    name: "Filter repositories",
  }) as HTMLInputElement;
}

/** The chips' words, each with whether it's pressed, such as `All 3 pressed`. */
function readChips(): string[] {
  const chips = within(findBatchView()).getByRole("group", { name: "Repository states" });
  return within(chips)
    .getAllByRole("button")
    .map(
      (chip) =>
        `${chip.textContent}${chip.getAttribute("aria-pressed") === "true" ? " pressed" : ""}`,
    );
}

test("the batch page's chips count all its repositories, All pressed, the box empty", () => {
  serveSweep();

  openBatch();

  expect(readChips()).toEqual(["All 3 pressed", "Needs attention 1", "Running 1", "Done 0"]);
  expect(findFilterBox().value).toBe("");
  expect(findFilterBox().placeholder).toBe("Filter repositories…");
});

test("clicking Running presses it, unpressing All, and shows only those running", () => {
  serveSweep();
  openBatch();

  fireEvent.click(findChip("Running"));

  expect(readChips()).toEqual(["All 3", "Needs attention 1", "Running 1 pressed", "Done 0"]);
  expect(listRepoRows()).toEqual(["one · 2/2 Find bugs · running phase 3"]);
});

test("typing in the box filters by name with the chip, and nothing matching says so", () => {
  serveSweep();
  openBatch();

  fireEvent.change(findFilterBox(), { target: { value: "THREE" } });
  expect(listRepoRows()).toEqual(["/code/three · 1/2 Analyse · stuck no tests · no session yet"]);
  fireEvent.click(findChip("Done"));

  expect(listRepoRows()).toEqual(["No repositories match."]);
  expect(readChips()).toEqual(["All 3", "Needs attention 1", "Running 1", "Done 0 pressed"]);
});

test("keys typed in the box type, and esc there hands focus back to the page", () => {
  serveSweep();
  openBatch();
  const box = findFilterBox();
  act(() => box.focus());

  press({ key: "x", code: "KeyX" }, box);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  press({ key: "Escape" }, box);

  expect(document.activeElement).toBe(findBatchView());
  press({ key: "Escape" });
  expect(screen.queryByRole("dialog", { name: "Batch" })).toBeNull();
});

test("j from the first row shown moves to the next shown, skipping those hidden", () => {
  serveSweep();
  openBatch();
  fireEvent.change(findFilterBox(), { target: { value: "e" } });

  pressLetter("j");

  const highlighted = findBatchView().querySelector("tr.highlighted");
  expect(highlighted?.textContent).toContain("/code/three");
  expect(listRepoRows()).toHaveLength(2);
});

/** The app served the batch with `two` started too, its view open and filtered to `two`. */
function serveFilteredToTwo(): Socket {
  const started = { ...TWO, sessions: [{ id: "s2", name: "batch: bug-sweep" }] };
  const socket = serveApp(catalog([MINE, ONE, started, HUB], [sweep()])).socket;
  openBatch();
  fireEvent.change(findFilterBox(), { target: { value: "two" } });
  return socket;
}

test("enter on the first row shown attaches to that row's repository, not the batch's first", () => {
  const socket = serveFilteredToTwo();

  press({ key: "Enter" });

  expect(listSent(socket, "attach")).toEqual([{ type: "attach", workspace: "W2", session: "s2" }]);
});

test("Open session on the first row shown attaches to that row's repository", () => {
  const socket = serveFilteredToTwo();

  fireEvent.click(findOpenButton(0));

  expect(listSent(socket, "attach")).toEqual([{ type: "attach", workspace: "W2", session: "s2" }]);
});

test("viewing another batch shows every repository again, All pressed and the box empty", () => {
  const other = { ...sweep(), name: "docs", spec: { name: "docs", stages: STAGES } };
  serveApp(catalog([MINE, ONE, TWO, HUB], [sweep(), other]));
  openBatch();
  fireEvent.click(findChip("Running"));
  fireEvent.change(findFilterBox(), { target: { value: "one" } });

  press({ key: "Escape" });
  openBatch(1);

  expect(readHead()).toBe("docs · running");
  expect(readChips()[0]).toBe("All 3 pressed");
  expect(findFilterBox().value).toBe("");
  expect(listRepoRows()).toHaveLength(3);
});

test("a Catalog no longer listing the batch closes its view", () => {
  const socket = serveSweep();

  openBatch();
  receive(socket, catalog([MINE, ONE, TWO, HUB]));

  expect(screen.queryByRole("dialog", { name: "Batch" })).toBeNull();
});

test("BatchFinished shows a toast, which a click dismisses", () => {
  const { socket } = serveApp(catalog([MINE]));

  receive(socket, { type: "batch_finished", name: "bug-sweep", done: 4, stuck: 0, failed: 0 });
  const toast = screen.getByRole("button", {
    name: "Batch bug-sweep finished: 4 done, 0 stuck, 0 failed.",
  });
  expect(toast.className).toBe("toast information");
  expect(toast.querySelector(".status.done")).not.toBeNull();
  fireEvent.click(toast);

  expect(screen.queryByRole("region", { name: "Notifications" })).toBeNull();
});

test("a toast with some stuck or failed is a warning, and goes after five seconds", () => {
  const { socket, clock } = serveApp(catalog([MINE]));

  receive(socket, { type: "batch_finished", name: "bug-sweep", done: 90, stuck: 7, failed: 3 });
  const toast = screen.getByRole("button", { name: /^Batch bug-sweep finished: 90 done/ });
  expect(toast.className).toBe("toast warning");
  expect(toast.querySelector(".status.failed")).not.toBeNull();
  act(() => clock.advance(4_999));
  expect(screen.getByRole("region", { name: "Notifications" })).toBeTruthy();
  act(() => clock.advance(1));

  expect(screen.queryByRole("region", { name: "Notifications" })).toBeNull();
});

test("toasts stack oldest first, each going five seconds after it appeared, as events arrive", () => {
  const { socket, clock } = serveApp(catalog([MINE, ONE, TWO, HUB], [sweep()]));
  const toastNames = () =>
    within(screen.getByRole("region", { name: "Notifications" }))
      .getAllByRole("button")
      .map((toast) => toast.textContent);

  receive(socket, { type: "batch_finished", name: "bug-sweep", done: 4, stuck: 0, failed: 0 });
  act(() => clock.advance(3_000));
  receive(socket, { type: "batch_changed", batch: sweep("stopped") });
  receive(socket, { type: "batch_finished", name: "bug-sweep", done: 5, stuck: 1, failed: 0 });
  expect(toastNames()).toEqual([
    "Batch bug-sweep finished: 4 done, 0 stuck, 0 failed.",
    "Batch bug-sweep finished: 5 done, 1 stuck, 0 failed.",
  ]);
  act(() => clock.advance(2_000));
  expect(toastNames()).toEqual(["Batch bug-sweep finished: 5 done, 1 stuck, 0 failed."]);
  act(() => clock.advance(2_999));
  expect(toastNames()).toHaveLength(1);
  act(() => clock.advance(1));

  expect(screen.queryByRole("region", { name: "Notifications" })).toBeNull();
});

test("clicking one of two toasts leaves the other", () => {
  const { socket } = serveApp(catalog([MINE]));

  receive(socket, { type: "batch_finished", name: "bug-sweep", done: 4, stuck: 0, failed: 0 });
  receive(socket, { type: "batch_finished", name: "bug-sweep", done: 5, stuck: 1, failed: 0 });
  fireEvent.click(screen.getByRole("button", { name: /^Batch bug-sweep finished: 4 done/ }));
  const left = within(screen.getByRole("region", { name: "Notifications" })).getAllByRole("button");

  expect(left.map((toast) => toast.textContent)).toEqual([
    "Batch bug-sweep finished: 5 done, 1 stuck, 0 failed.",
  ]);
});

test("S does nothing to a finished batch, and a batch without stages counts none", () => {
  const bare = { ...sweep("finished", [STUCK_THREE]), spec: { name: "bug-sweep" } };
  serveApp(catalog([MINE], [bare]));

  openBatch();
  pressLetter("S");

  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(listRepoRows()).toEqual(["/code/three · 0/0 · stuck no tests · no session yet"]);
});

/** The right panel's sidebar, if it shows. */
function findSidebar(): HTMLElement | null {
  return screen.queryByRole("complementary", { name: "Sidebar" });
}

/** The app served the batch `bug-sweep`, viewing the session `today` of `mine`, the sidebar shown. */
function serveViewingMine(): Socket {
  const today = { id: "m1", name: "today", active: true };
  const { socket } = serveApp(catalog([{ ...MINE, sessions: [today] }, ONE, TWO, HUB], [sweep()]));
  press({ key: "Enter" });
  press({ key: "Enter" });
  seq += 1;
  act(() =>
    socket().receive({
      seq,
      session: "m1",
      workspace: "w0",
      payload: { type: "snapshot", session: { id: "m1", name: "today" } },
    }),
  );
  return socket;
}

/** Open the workspace picker from the session viewed, then the batch view from it. */
function openBatchFromSession(): void {
  press({ key: "∑", code: "KeyW", altKey: true });
  openBatch();
}

test("the batch page hides the sidebar, and esc back to the picker and closing it shows it again", () => {
  serveViewingMine();
  expect(findSidebar()).not.toBeNull();

  openBatchFromSession();
  expect(findBatchView()).toBeTruthy();
  expect(findSidebar()).toBeNull();
  expect(document.querySelector(".app")?.getAttribute("data-panel")).toBe("closed");

  press({ key: "Escape" });
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  press({ key: "Escape" });
  expect(screen.queryByRole("dialog", { name: "Workspaces" })).toBeNull();
  expect(findSidebar()).not.toBeNull();
});

/** The detail pane, if it's open. */
function findInspector(): HTMLElement | null {
  return screen.queryByRole("region", { name: /^Detail/ });
}

test("the batch page hides the open inspector and closing it shows the inspector again", () => {
  const socket = serveViewingMine();
  seq += 1;
  act(() =>
    socket().receive({
      seq,
      session: "m1",
      workspace: "w0",
      payload: {
        type: "tool_call_started",
        agent_id: "agent-3",
        turn_id: "u1",
        call_id: "k1",
        name: "Read",
        arguments: { file_path: "a.py" },
      },
    }),
  );
  press({ key: "Enter" });
  press({ key: "Enter" });
  expect(findInspector()).not.toBeNull();

  openBatchFromSession();
  expect(findBatchView()).toBeTruthy();
  expect(findInspector()).toBeNull();
  expect(document.querySelector(".app")?.getAttribute("data-panel")).toBe("closed");

  press({ key: "Escape" });
  press({ key: "Escape" });
  expect(screen.queryByRole("dialog", { name: "Workspaces" })).toBeNull();
  expect(findInspector()).not.toBeNull();
  expect(document.querySelector(".app")?.getAttribute("data-panel")).toBe("open");
});

test("a sidebar ctrl+b hid before the batch page opened stays hidden once it closes", () => {
  serveViewingMine();
  press({ key: "b", ctrlKey: true, code: "KeyB" });

  openBatchFromSession();
  press({ key: "Escape" });
  press({ key: "Escape" });

  expect(screen.queryByRole("dialog", { name: "Workspaces" })).toBeNull();
  expect(findSidebar()).toBeNull();
});
