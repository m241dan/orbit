/** The sidebar's panels in the app: the verification steps, and the review line under the agents. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeClock, type FakeSocket, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { NO_STEPS_NOTE } from "../view/panels";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on w1, or of none for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/** The app over fake sockets and a fake clock, viewing s1 on w1, its Snapshot with `extra`. */
function viewing(extra: object = {}): { socket: Socket; clock: FakeClock } {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={() => "c1"} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  receive(
    socket,
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [
        {
          id: "w1",
          label: "mine",
          sessions: [{ id: "s1", name: "today", active: true }],
          agents: WORKSPACE_ROLES,
        },
      ],
    },
    null,
  );
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" }, ...extra });
  return { socket, clock: fakes.clock };
}

/** The panel titled `name`. */
function panel(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

/** The lines the panel titled `name` lists, each after the name of its status icon. */
function lines(name: string): string[] {
  return within(panel(name))
    .getAllByRole("listitem")
    .map(
      (item) => `${within(item).getByRole("img").getAttribute("aria-label")} ${item.textContent}`,
    );
}

const STEPS = [
  { name: "Lint", status: "passed" },
  { name: "Unit tests", status: "running" },
  { name: "Docs", status: "failed" },
];

test("the steps show with their status icons, the running one with how long it has run", () => {
  const { socket, clock } = viewing();

  receive(socket, { type: "verification_changed", steps: STEPS });

  expect(lines("Verification steps")).toEqual([
    "done Lint",
    "running Unit tests 0s",
    "failed Docs",
  ]);
  act(() => clock.advance(12_000));
  expect(lines("Verification steps")[1]).toBe("running Unit tests 12s");
});

/** How many of `clock`'s pending calls wait a second, the panel's tick among them. */
function countSecondWaits(clock: FakeClock): number {
  return clock.pendingDelays().filter((delay) => delay === 1000).length;
}

test("the steps stop ticking once none runs", () => {
  const { socket, clock } = viewing();
  const baseline = countSecondWaits(clock);

  receive(socket, { type: "verification_changed", steps: STEPS });
  const running = countSecondWaits(clock);
  receive(socket, { type: "verification_changed", steps: [{ name: "Lint", status: "passed" }] });
  act(() => clock.advance(5_000));

  expect(running).toBe(baseline + 1);
  expect(countSecondWaits(clock)).toBe(baseline);
  expect(lines("Verification steps")).toEqual(["done Lint"]);
});

test("a set's run shows its title and, failed, the last lines of its output", () => {
  const { socket } = viewing();
  const output = Array.from({ length: 12 }, (_, index) => `line ${index + 1}`).join("\n");

  receive(socket, {
    type: "verification_changed",
    steps: [{ name: "Mutation", status: "failed" }],
    title: "mutation",
    output,
  });

  const shown = panel("Verification steps");
  expect(within(shown).getByText("mutation")).toBeTruthy();
  expect(lines("Verification steps")).toEqual(["failed Mutation"]);
  expect(shown.querySelector("pre.output > code")?.textContent).toBe(
    Array.from({ length: 10 }, (_, index) => `line ${index + 3}`).join("\n"),
  );
});

/** The visible head of the panel titled `name`: its title, then its sub, if any. */
function findHead(name: string): string[] {
  const head = panel(name).querySelector(".card-head") as HTMLElement;
  return [...head.children].map((child) => child.textContent ?? "");
}

test("the verification card is headed Verification, with the task being verified beside it", () => {
  viewing({
    tasks: [{ id: "8", status: "verifying", task: { prompt: "Wire the limiter" } }],
    steps: [{ name: "Lint", status: "running" }],
  });

  expect(findHead("Verification steps")).toEqual(["Verification", "task 8"]);
  expect(screen.queryByText("Verification steps")).toBeNull();
});

test("the verification card's head has nothing beside it with no run to name", () => {
  viewing({ tasks: [{ id: "8", status: "running", task: { prompt: "Wire it" } }] });

  expect(findHead("Verification steps")).toEqual(["Verification"]);
});

test("the snapshot's steps show under their title", () => {
  viewing({ steps: [{ name: "Lint", status: "pending" }], steps_title: "Startup check" });

  expect(findHead("Verification steps")).toEqual(["Verification", "Startup check"]);
  expect(lines("Verification steps")).toEqual(["pending Lint"]);
});

test("with no steps configured, the verification panel says so", () => {
  viewing({ steps: [] });

  expect(within(panel("Verification steps")).getByText(NO_STEPS_NOTE)).toBeTruthy();
});

test("a ReviewStatus shows as the agents pane's subtitle, as the TUI's review line does", () => {
  const { socket } = viewing();
  const agents = panel("Agents");
  expect(agents.querySelector(".pane-subtitle")).toBeNull();
  expect(screen.queryByRole("region", { name: "Review" })).toBeNull();

  receive(socket, { type: "review_status", paused: false, open_batches: 2 });
  expect(agents.querySelector(".pane-subtitle")?.textContent).toBe("review: active · 2 open");
  receive(socket, { type: "review_status", paused: true, open_batches: 2 });
  expect(agents.querySelector(".pane-subtitle")?.textContent).toBe("review: paused");
});

const HOLDING = {
  type: "session_state_changed",
  session: "s1",
  active: true,
  state: "idle",
  merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
  waiting_to_merge: ["5", "3"],
};

const WAITING = [
  { id: "3", status: "completed", task: { prompt: "Add login" } },
  { id: "5", status: "completed", task: { prompt: "Fix the parser" } },
];

test("on Work merge holds have no card; the task list's title names them", () => {
  const { socket } = viewing();

  receive(socket, HOLDING);

  expect(screen.queryByRole("region", { name: "Merge holds" })).toBeNull();
  expect(
    screen.getByRole("region", { name: "Task list · merges held: stress failed" }),
  ).toBeTruthy();
  expect(findHead("Task list · merges held: stress failed")[0]).toBe("Work");
  expect(
    panel("Task list · merges held: stress failed").querySelector(".card-head")?.textContent,
  ).not.toContain("merges");
});

/** The names of the sidebar's regions, in order. */
function listRegions(): string[] {
  const sidebar = screen.getByRole("complementary", { name: "Sidebar" });
  return within(sidebar)
    .getAllByRole("region")
    .map(
      (region) =>
        region.getAttribute("aria-label") ?? region.querySelector("h2")?.textContent ?? "",
    );
}

/** Pick the panel header's tab whose name starts with `label`. */
function pickView(label: string): void {
  const tabs = screen.getByRole("tablist", { name: "Panel" });
  fireEvent.click(within(tabs).getByRole("tab", { name: new RegExp(`^${label}`) }));
}

/** Usage limits as the control plane reports them. */
const LIMITS = { type: "usage_changed", limits: [{ label: "Session", percent: 42 }] };

test("Work lists the pipeline, task list, verification, agents and usage; Reviews the task list; Checks the steps and holds", () => {
  const { socket } = viewing();
  receive(socket, LIMITS, null);
  expect(listRegions()).toEqual(["Pipeline", "Task list", "Verification steps", "Agents", "Usage"]);

  pickView("Reviews");
  expect(listRegions()).toEqual(["Task list"]);
  pickView("Checks");
  expect(listRegions()).toEqual(["Verification steps", "Merge holds"]);
  pickView("Work");
  expect(listRegions()[0]).toBe("Pipeline");
});

/** Each stage the pipeline row shows, as it reads, `1 Coding`, `*` after one accented. */
function listStages(): string[] {
  return within(panel("Pipeline"))
    .getAllByRole("listitem")
    .map((stage) => `${stage.textContent}${stage.classList.contains("active") ? " *" : ""}`);
}

test("Work's pipeline row counts its tasks by stage, a review task in none", () => {
  viewing({
    tasks: [
      { id: "1", status: "running", task: { prompt: "Wire it" } },
      { id: "2", status: "running", queued_as: "review", task: { prompt: "Review it" } },
    ],
  });

  expect(listStages()).toEqual([
    "0 Draft",
    "0 Queued",
    "1 Coding *",
    "0 Verifying",
    "0 Held",
    "0 Landed",
  ]);
});

test("a completed task waiting to merge stands as Held on the pipeline row", () => {
  viewing({
    tasks: [{ id: "1", status: "completed", task: { prompt: "Wire it" } }],
    waiting_to_merge: ["1"],
  });

  expect(listStages()).toContain("1 Held *");
  expect(listStages()).toContain("0 Landed");
});

test("Reviews heads the task list with the review line", () => {
  const { socket } = viewing();
  receive(socket, { type: "review_status", paused: false, open_batches: 2 });

  pickView("Reviews");

  expect(findHead("Task list")).toEqual(["Reviews", "review: active · 2 open"]);
});

test("Checks shows the steps, then the hold and the tasks waiting to merge in landing order", () => {
  const { socket } = viewing({ tasks: WAITING, steps: STEPS });
  receive(socket, HOLDING);

  pickView("Checks");

  expect(lines("Verification steps")).toEqual([
    "done Lint",
    "running Unit tests 0s",
    "failed Docs",
  ]);
  const holds = panel("Merge holds");
  expect(
    within(within(holds).getByRole("list", { name: "Holds" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["stress Stress tests failed 1a2b3c4"]);
  expect(
    within(within(holds).getByRole("list", { name: "Waiting to merge" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["5 Fix the parser", "3 Add login"]);
});

/** The text of each of the panel header's tabs, in order. */
function listTabs(): string[] {
  const tabs = screen.getByRole("tablist", { name: "Panel" });
  return within(tabs)
    .getAllByRole("tab")
    .map((tab) => tab.textContent ?? "");
}

test("the holds card shows only on Checks, and the tabs count their tasks on every tab", () => {
  const { socket } = viewing({
    tasks: [...WAITING, { id: "7", status: "running", queued_as: "review", task: { prompt: "x" } }],
  });
  receive(socket, HOLDING);
  const counts = listTabs();
  expect(counts).toEqual(["Work 2", "Reviews 1", "Checks"]);

  pickView("Reviews");
  expect(screen.queryByRole("region", { name: "Merge holds" })).toBeNull();
  expect(listTabs()).toEqual(counts);
  pickView("Checks");
  expect(panel("Merge holds")).toBeTruthy();
  expect(listTabs()).toEqual(counts);
  pickView("Work");
  expect(screen.queryByRole("region", { name: "Merge holds" })).toBeNull();
  expect(listTabs()).toEqual(counts);
});

test("the tabs and pipeline row follow tasks changed after the Snapshot, and no other event", () => {
  const wiring = { id: "1", status: "running", task: { prompt: "Wire it" } };
  const { socket } = viewing({ tasks: [wiring] });
  expect(listTabs()).toEqual(["Work 1", "Reviews 0", "Checks"]);
  expect(listStages()).toContain("1 Coding *");

  receive(socket, {
    type: "tasks_changed",
    tasks: [
      wiring,
      { id: "2", status: "running", queued_as: "review", task: { prompt: "Review it" } },
      { id: "3", status: "running", task: { prompt: "Add login" } },
    ],
  });
  receive(socket, {
    type: "task_changed",
    task: { ...wiring, status: "verifying" },
  });
  const tabs = listTabs();
  const stages = listStages();
  expect(tabs).toEqual(["Work 2", "Reviews 1", "Checks"]);
  expect(stages).toContain("1 Coding *");
  expect(stages).toContain("1 Verifying *");

  receive(socket, { type: "review_status", paused: false, open_batches: 2 });
  expect(listTabs()).toEqual(tabs);
  expect(listStages()).toEqual(stages);
});

test("a hold for a blocking finding shows the finding under it", () => {
  const { socket } = viewing();
  const finding = {
    set: "review",
    commit: "9f8e7d6c5b",
    reason: "Blocked",
    finding: "Leaks a token",
  };
  receive(socket, { ...HOLDING, merge_holds: [finding], waiting_to_merge: [] });

  pickView("Checks");

  expect(panel("Merge holds").querySelector(".hold-finding")?.textContent).toBe("Leaks a token");
  expect(within(panel("Merge holds")).queryByRole("list", { name: "Waiting to merge" })).toBeNull();
});

test("with no hold, Checks says no merges are held", () => {
  viewing();

  pickView("Checks");

  expect(within(panel("Merge holds")).getByText("No merges held.")).toBeTruthy();
});

test("the tab picked survives a new Snapshot", () => {
  const { socket } = viewing();
  pickView("Checks");

  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } });

  expect(listRegions()).toEqual(["Verification steps", "Merge holds"]);
});

test("on Checks, l from the conversation selects the verification steps", () => {
  viewing();
  pickView("Checks");

  fireEvent.keyDown(document.body, { key: "l" });

  expect(panel("Verification steps").classList).toContain("selected");
});

test("on Reviews, j from the task list skips to the prompt", () => {
  viewing();
  pickView("Reviews");

  fireEvent.keyDown(document.body, { key: "l" });
  fireEvent.keyDown(document.body, { key: "j" });

  expect(document.querySelector(".composer.selected")).not.toBeNull();
});

const REVIEWS = [
  {
    id: "1",
    status: "completed",
    queued_as: "review",
    origin: "merge-pass",
    task: { prompt: "Merge it" },
  },
  {
    id: "2",
    status: "running",
    queued_as: "review",
    origin: "fit-review",
    task: { prompt: "Fit it" },
  },
  {
    id: "3",
    status: "pending",
    queued_as: "review",
    origin: "merge-pass",
    task: { prompt: "More" },
  },
];

/** Each group of the task list, as its head reads, its disclosure, then its rows' ids, if shown. */
function listGroups(): string[][] {
  return within(panel("Task list"))
    .getAllByRole("group")
    .map((group) => [
      ...findGroupHead(group),
      findDisclosure(group).textContent ?? "",
      ...[...group.querySelectorAll("li")].map((row) => row.getAttribute("data-task") ?? ""),
    ]);
}

/** The disclosure of `group`'s rows. */
function findDisclosure(group: HTMLElement): HTMLElement {
  return group.querySelector(".group-disclosure") as HTMLElement;
}

/** The head of `group`: its icon's name, then each of its words. */
function findGroupHead(group: HTMLElement): string[] {
  const head = group.querySelector(".card-head") as HTMLElement;
  return [...head.children].map(
    (child) => child.getAttribute("aria-label") ?? child.textContent ?? "",
  );
}

test("Reviews groups its rows by origin, the group with the newest task first, each closed", () => {
  viewing({ tasks: REVIEWS });

  pickView("Reviews");

  expect(listGroups()).toEqual([
    ["pending", "Merge pass", "waiting", "2 review tasks"],
    ["running", "Fit review", "1 of 1 running", "1 review task"],
  ]);
});

test("on Reviews, a click on a group's disclosure shows its rows, and another on a running one too", () => {
  viewing({ tasks: REVIEWS });
  pickView("Reviews");
  const [waiting, running] = within(panel("Task list")).getAllByRole("group") as [
    HTMLElement,
    HTMLElement,
  ];
  expect(findDisclosure(waiting).getAttribute("aria-expanded")).toBe("false");

  fireEvent.click(findDisclosure(waiting));
  expect(findDisclosure(waiting).getAttribute("aria-expanded")).toBe("true");
  expect(listGroups()[0]).toEqual(["pending", "Merge pass", "waiting", "2 review tasks", "1", "3"]);
  fireEvent.click(findDisclosure(running));

  expect(listGroups()[1]).toEqual([
    "running",
    "Fit review",
    "1 of 1 running",
    "1 review task",
    "2",
  ]);
});

test("on Reviews, j from the last row of the first group highlights the first of the second", () => {
  viewing({ tasks: REVIEWS.map((review) => ({ ...review, status: "pending" })) });
  pickView("Reviews");
  fireEvent.keyDown(document.body, { key: "l" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  const highlighted = () =>
    document.querySelector('[aria-current="true"]')?.getAttribute("data-task");
  fireEvent.keyDown(document.body, { key: "j" });
  expect(highlighted()).toBe("3");

  fireEvent.keyDown(document.body, { key: "j" });

  expect(highlighted()).toBe("2");
});
