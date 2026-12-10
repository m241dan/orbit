/** The task list, as the app's state holds, follows, moves through and narrows it. */

import type { TaskState } from "../protocol";
import type { TaskStatus } from "../view/tasks";
import type { AppEvent, AppState } from "./app";
import { decideAccept, INITIAL_STATE, reduce } from "./app";
import { NEW_TASK_ROW } from "./taskList";
import {
  buildShownTaskList,
  findFollowedTask,
  findRowContext,
  listShownTasks,
  listTaskRows,
} from "./taskRows";

const AGENTS = [
  { name: "planner", label: "Planner", conversational: true, lane: "planner" },
  { name: "coder", label: "Coder", conversational: false, skills: ["code-style"] },
  { name: "reviewer", label: "Reviewer", conversational: false, lane: "review" },
];

/** Task `id` standing at `status`, in `role`, as `extra` says beyond. */
function task(
  id: string,
  status: TaskStatus = "pending",
  role = "coder",
  extra: Partial<TaskState> = {},
): TaskState {
  return { id, status, task: { prompt: `task ${id}`, role }, ...extra };
}

const TASKS = [
  task("7", "completed"),
  task("12", "running"),
  task("13", "pending", "coder", { fixes: "12" }),
  task("40", "error", "reviewer", { reason: "boom", reason_detail: "trace" }),
];

/** The event of `payload` coming, of s1 on w1 unless `session` says otherwise. */
function received(payload: object, session: string | null = "s1"): AppEvent {
  const envelope = { seq: 1, workspace: "w1", session, payload };
  return { kind: "received", envelope, at: 0 } as AppEvent;
}

/** The app viewing session s1 on w1, whose Snapshot lists `tasks`, as `extra` says beyond. */
function viewing(tasks: readonly TaskState[] = TASKS, extra: object = {}): AppState {
  const catalog = {
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: [],
    workspaces: [
      {
        id: "w1",
        label: "w1",
        agents: AGENTS,
        mapped_skills: ["layers"],
        sessions: [{ id: "s1", name: "s1", active: true }],
      },
    ],
  };
  const snapshot = { type: "snapshot", session: { id: "s1", name: "s1" }, tasks, ...extra };
  return after(
    INITIAL_STATE,
    received(catalog, null),
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    received(snapshot),
  );
}

/** `state` once each of `events` happened, those without fields named by their kind. */
function after(state: AppState, ...events: (AppEvent | AppEvent["kind"])[]): AppState {
  return events.reduce<AppState>(
    (each, event) =>
      reduce(each, typeof event === "string" ? ({ kind: event } as AppEvent) : event),
    state,
  );
}

const SELECT_TASKS: AppEvent = { kind: "windowSelected", window: "tasks" };
const DOWN: AppEvent = { kind: "taskMoved", by: 1 };
const UP: AppEvent = { kind: "taskMoved", by: -1 };

test("a session's tasks show as rows, kept current by TasksChanged and TaskChanged", () => {
  const state = viewing();
  expect(listTaskRows(state).map((row) => `${row.id} ${row.status}`)).toEqual([
    "7 completed",
    "12 running",
    "13 pending",
    "40 error",
  ]);
  const changed = after(state, received({ type: "task_changed", task: task("12", "verifying") }));
  expect(listTaskRows(changed)[1]?.status).toBe("verifying");
  const listed = after(state, received({ type: "tasks_changed", tasks: [task("1")] }));
  expect(listTaskRows(listed).map((row) => row.id)).toEqual(["1"]);
});

test("a row's details read the workspace's skills and the tasks waiting to merge", () => {
  const state = viewing([task("7", "completed")], { waiting_to_merge: ["7"] });
  expect(listTaskRows(state)[0]?.details).toBe(
    "default · read + web · skills: code-style + layers · waiting to merge",
  );
  const lifted = after(
    state,
    received({
      type: "session_state_changed",
      session: "s1",
      active: true,
      state: "idle",
      viewers: 1,
    }),
  );
  expect(lifted.waitingToMerge).toEqual([]);
  const elsewhere = after(
    state,
    received({
      type: "session_state_changed",
      session: "s2",
      active: false,
      state: "idle",
      viewers: 0,
      waiting_to_merge: ["9"],
    }),
  );
  expect(elsewhere.waitingToMerge).toEqual(["7"]);
});

test("the task about to run says it waits for a coder, as its session's activity says", () => {
  const state = after(
    viewing([task("1")]),
    received({
      type: "session_state_changed",
      session: "s1",
      active: true,
      state: "running",
      viewers: 1,
      activity: [
        { kind: "task_run", task_id: "1" },
        { kind: "waiting_for_coder", busy: 2 },
      ],
    }),
  );
  expect(listTaskRows(state)[0]?.details).toMatch(/ · waiting: 2 coders busy · /);
});

test("enter activates and holds the list on the running task; j moves, esc leaves it held", () => {
  const entered = after(viewing(), SELECT_TASKS, "taskListEntered");
  expect(entered.taskList).toEqual({
    following: "held",
    focus: "active",
    highlighted: "12",
    lane: null,
    note: null,
  });
  const moved = after(entered, DOWN, DOWN, DOWN, DOWN, UP, UP);
  expect(moved.taskList.highlighted).toBe("13");
  const left = after(moved, "taskListEscaped");
  expect(left.taskList).toMatchObject({ following: "held", focus: "left", highlighted: "13" });
  const running = after(left, received({ type: "task_changed", task: task("13", "running") }));
  expect(running.taskList).toBe(left.taskList);
  expect(after(left, "taskListEscaped").taskList.following).toBe("following");
  const following = after(left, "taskListEscaped");
  expect(after(following, "taskListEscaped").taskList).toBe(following.taskList);
});

test("enter with nothing running keeps the highlight where it was, else takes the first row", () => {
  const idle = [task("1", "completed"), task("2", "completed")];
  const first = after(viewing(idle), SELECT_TASKS, "taskListEntered");
  expect(first.taskList.highlighted).toBe("1");
  const kept = after(first, DOWN, "taskListEscaped", "taskListEntered");
  expect(kept.taskList.highlighted).toBe("2");
  const empty = after(viewing([]), SELECT_TASKS, "taskListEntered");
  expect(empty.taskList.highlighted).toBe(NEW_TASK_ROW);
  expect(after(empty, DOWN).taskList.highlighted).toBe(NEW_TASK_ROW);
});

test("moving with nothing highlighted highlights the first row", () => {
  expect(after(viewing(), DOWN).taskList.highlighted).toBe("7");
});

test("the highlight moves past the last task onto the + new task row, and stops there", () => {
  const last = after(viewing(), { kind: "taskClicked", id: "40" }, DOWN);
  expect(last.taskList.highlighted).toBe(NEW_TASK_ROW);
  expect(after(last, DOWN).taskList.highlighted).toBe(NEW_TASK_ROW);
  expect(after(last, UP).taskList.highlighted).toBe("40");
  const kept = after(last, "taskListEscaped", "taskListEntered");
  expect(kept.taskList.highlighted).toBe("12");
});

test("a click on a row selects the list and holds it, highlighted there", () => {
  const clicked = after(viewing(), { kind: "taskClicked", id: "40" });
  expect(clicked.selected).toBe("tasks");
  expect(clicked.taskList).toMatchObject({ following: "held", focus: "active", highlighted: "40" });
  const elsewhere = after(clicked, { kind: "windowSelected", window: "prompt" });
  expect(elsewhere.taskList.focus).toBe("left");
});

test("scrolling the list holds it, once", () => {
  const held = after(viewing(), "taskListHeld");
  expect(held.taskList.following).toBe("held");
  expect(after(held, "taskListHeld")).toBe(held);
});

test("L narrows the list to each lane its tasks run in, then shows them all again", () => {
  const work = after(viewing(), "laneCycled");
  expect(work.taskList.lane).toBe("work");
  expect(listShownTasks(work).map((each) => each.id)).toEqual(["7", "12", "13"]);
  const review = after(work, "laneCycled");
  expect(review.taskList.lane).toBe("review");
  expect(listShownTasks(review).map((each) => each.id)).toEqual(["40"]);
  expect(after(review, "laneCycled").taskList.lane).toBeNull();
});

test("f shows why the highlighted task ended, as it was, and esc closes it", () => {
  const onFailed = after(viewing(), { kind: "taskClicked", id: "40" }, "whyOpened");
  expect(onFailed.why?.id).toBe("40");
  const changed = after(onFailed, received({ type: "tasks_changed", tasks: [] }));
  expect(changed.why?.reason).toBe("boom");
  expect(after(onFailed, "whyClosed").why).toBeNull();
  expect(after(viewing(), { kind: "taskClicked", id: "7" }, "whyOpened").why).toBeNull();
});

test("a why? clicked highlights its row and shows why its task ended", () => {
  const clicked = after(viewing(), { kind: "whyClicked", id: "40" });
  expect(clicked.taskList.highlighted).toBe("40");
  expect(clicked.selected).toBe("tasks");
  expect(clicked.why?.id).toBe("40");
});

test("ctrl+b hides the sidebar, selecting the conversation in the task list's place", () => {
  const hidden = after(viewing(), SELECT_TASKS, "taskListEntered", "sidebarToggled");
  expect(hidden).toMatchObject({ sidebar: "hidden", selected: "conversation" });
  expect(hidden.taskList.focus).toBe("left");
  expect(after(hidden, SELECT_TASKS)).toBe(hidden);
  const prompt = after(viewing(), { kind: "windowSelected", window: "prompt" }, "sidebarToggled");
  expect(prompt.selected).toBe("prompt");
  expect(after(hidden, "sidebarToggled").sidebar).toBe("shown");
});

test("a narrowed window hides the sidebar, selecting the conversation in the task list's place", () => {
  const hidden = after(viewing(), SELECT_TASKS, "taskListEntered", "windowNarrowed");
  expect(hidden).toMatchObject({ sidebar: "hidden", selected: "conversation" });
  expect(hidden.taskList.focus).toBe("left");
});

test("a narrowed window leaves a hidden sidebar as it is", () => {
  const hidden = after(viewing(), "sidebarToggled");
  expect(after(hidden, "windowNarrowed")).toBe(hidden);
  const once = after(viewing(), SELECT_TASKS, "windowNarrowed");
  expect(after(once, "windowNarrowed")).toEqual(once);
});

test("a new Snapshot follows again, all lanes shown, nothing held or explained", () => {
  const held = after(viewing(), { kind: "taskClicked", id: "40" }, "laneCycled", "whyOpened");
  const again = after(held, received({ type: "snapshot", session: { id: "s1", name: "s1" } }));
  expect(again.taskList).toEqual({
    following: "following",
    focus: "left",
    highlighted: null,
    lane: null,
    note: null,
  });
  expect([again.why, again.conversation.tasks, again.waitingToMerge]).toEqual([null, [], []]);
});

test("selecting in Flow a task the narrowed lane leaves out widens the list to show it", () => {
  const narrowed = after(viewing(), "laneCycled", { kind: "centreShown", view: "flow" });
  const selected = after(narrowed, { kind: "flowSelected", id: "40" });
  expect(narrowed.taskList.lane).toBe("work");
  expect(selected.taskList).toMatchObject({ lane: null, highlighted: "40" });
  expect(listShownTasks(selected).map((each) => each.id)).toContain("40");
  const kept = after(narrowed, { kind: "flowSelected", id: "12" });
  expect(kept.taskList).toMatchObject({ lane: "work", highlighted: "12" });
});

test("enter on Flow's task the narrowed lane leaves out widens the list and holds it there", () => {
  const selected = after(
    viewing(),
    { kind: "taskClicked", id: "40" },
    "laneCycled",
    { kind: "centreShown", view: "flow" },
    "flowEntered",
  );
  expect(selected.taskList).toMatchObject({ lane: null, highlighted: "40", following: "held" });
  expect(listShownTasks(selected).map((each) => each.id)).toContain("40");
});

test("a new Snapshot keeps the highlight on a task it still lists, and drops any other", () => {
  const snapshot = { type: "snapshot", session: { id: "s1", name: "s1" }, tasks: TASKS };
  const kept = after(viewing(), { kind: "taskClicked", id: "40" }, received(snapshot));
  expect(kept.taskList).toMatchObject({ following: "following", focus: "left", highlighted: "40" });
  const newRow = after(viewing(), { kind: "taskClicked", id: NEW_TASK_ROW }, received(snapshot));
  expect(newRow.taskList.highlighted).toBeNull();
});

test.each<[string, AppState, string | null]>([
  ["no tasks", viewing([]), null],
  ["no active task", viewing([task("1", "completed"), task("2")]), null],
  ["one running task", viewing([task("1", "completed"), task("2", "running")]), "2"],
  [
    "a verifying task below a running one",
    viewing([task("1", "completed"), task("2", "running"), task("3", "verifying")]),
    "2",
  ],
  [
    "a verifying task above a running one",
    viewing([task("1", "verifying"), task("2", "running")]),
    "1",
  ],
  [
    "a lane without the active task",
    after(
      viewing([task("1", "running"), task("2", "completed", "reviewer")]),
      "laneCycled",
      "laneCycled",
    ),
    null,
  ],
  ["a held list", after(viewing(), "taskListHeld"), null],
])("the list follows, with %s, the topmost active task shown", (_, state, followed) => {
  expect(findFollowedTask(state)).toBe(followed);
});

test("off any workspace, the rows read no roles, waits or skills", () => {
  expect(findRowContext(INITIAL_STATE)).toEqual({
    agents: [],
    waits: [],
    waitingToMerge: [],
    mappedSkills: [],
    tasks: [],
  });
});

test("accepting a listed draft is an accept_task command", () => {
  const state = viewing([...TASKS, task("50", "draft")]);
  expect(decideAccept(state, "50")).toEqual({ type: "accept_task", task_id: "50" });
});

test("accepting a task that isn't a draft decides nothing", () => {
  expect(decideAccept(viewing(), "12")).toBeNull();
});

test("accepting an unlisted task decides nothing", () => {
  expect(decideAccept(viewing(), "99")).toBeNull();
});

const TABBED = [
  task("1", "completed", "coder", { queued_as: "task" }),
  task("2", "running", "reviewer", { queued_as: "review" }),
  task("3", "pending", "coder", { queued_as: "review", fixes: "2" }),
  task("4", "pending", "coder", { fixes: "2" }),
];
const REVIEWS: AppEvent = { kind: "panelViewShown", view: "reviews" };

test("Reviews shows the review tasks alone, a fix indented only under a task shown with it", () => {
  const work = viewing(TABBED);
  const reviews = after(work, REVIEWS);

  expect(listTaskRows(work).map((row) => [row.id, row.fix])).toEqual([
    ["1", false],
    ["4", false],
  ]);
  expect(listTaskRows(reviews).map((row) => [row.id, row.fix])).toEqual([
    ["2", false],
    ["3", true],
  ]);
  expect(findFollowedTask(reviews)).toBe("2");
  expect(findFollowedTask(work)).toBeNull();
});

test("on Reviews the keys move among its rows, with no + new task row", () => {
  const entered = after(viewing(TABBED), REVIEWS, SELECT_TASKS, "taskListEntered");

  expect(entered.taskList.highlighted).toBe("2");
  expect(after(entered, DOWN, DOWN).taskList.highlighted).toBe("3");
});

const ORIGINS = [
  task("1", "running", "reviewer", { queued_as: "review", origin: "merge-pass" }),
  task("2", "pending", "reviewer", { queued_as: "review", origin: "fit-review" }),
  task("3", "pending", "coder", { queued_as: "review", origin: "fit-review", fixes: "1" }),
  task("4", "pending", "reviewer", { queued_as: "review", origin: "merge-pass" }),
  task("5", "pending", "reviewer", { queued_as: "review" }),
];

test("on Reviews the keys move through the drawn groups' rows, group by group", () => {
  const reviews = after(viewing(ORIGINS), REVIEWS);
  const { rows, groups } = buildShownTaskList(reviews);
  const drawn = (groups ?? []).flatMap((group) => group.rows.map((row) => row.id));
  const entered = after(reviews, SELECT_TASKS, "taskListEntered", UP, UP, UP, UP, UP);
  const walked = [0, 1, 2, 3, 4].map(
    (steps) => after(entered, ...Array<AppEvent>(steps).fill(DOWN)).taskList.highlighted,
  );

  expect(drawn).toEqual(["5", "1", "4", "2", "3"]);
  expect(rows.map((row) => row.id)).toEqual(drawn);
  expect(listShownTasks(reviews).map((each) => each.id)).toEqual(drawn);
  expect(walked).toEqual(drawn);
});

test("on Reviews the list follows the topmost active task in the drawn groups' order", () => {
  const reviews = after(
    viewing([
      task("1", "running", "reviewer", { queued_as: "review", origin: "merge-pass" }),
      task("2", "pending", "reviewer", { queued_as: "review", origin: "fit-review" }),
      task("3", "running", "reviewer", { queued_as: "review" }),
    ]),
    REVIEWS,
  );

  expect(listTaskRows(reviews).map((row) => row.id)).toEqual(["3", "2", "1"]);
  expect(findFollowedTask(reviews)).toBe("3");
  expect(buildShownTaskList(reviews).follows).toBe("3");
});

test("Work draws its rows ungrouped, and Checks draws none", () => {
  const checks = after(viewing(TABBED), { kind: "panelViewShown", view: "checks" });

  expect(buildShownTaskList(viewing(TABBED)).groups).toBeNull();
  expect(buildShownTaskList(checks)).toEqual({ rows: [], groups: null, follows: null });
});

test("L narrows by the lanes of the tab's tasks alone", () => {
  const reviews = after(viewing(TABBED), REVIEWS, "laneCycled");

  expect(reviews.taskList.lane).toBe("work");
  expect(after(reviews, "laneCycled").taskList.lane).toBe("review");
  expect(after(viewing(TABBED), "laneCycled", "laneCycled").taskList.lane).toBeNull();
});

test("Checks shows no task list, so its keys find no row", () => {
  const checks = after(viewing(TABBED), { kind: "panelViewShown", view: "checks" });

  expect(listTaskRows(checks)).toEqual([]);
  expect(after(checks, "taskListEntered", DOWN).taskList.highlighted).toBeNull();
});

test("L on Checks finds no lane to narrow to", () => {
  const checks = after(viewing(TABBED), { kind: "panelViewShown", view: "checks" });

  expect(after(checks, "laneCycled").taskList.lane).toBeNull();
});

test("switching tabs puts the active list's highlight on a row of the new tab", () => {
  const onNew = after(viewing(TABBED), SELECT_TASKS, "taskListEntered", DOWN, DOWN, DOWN);
  const reviews = after(onNew, REVIEWS);

  expect(onNew.taskList.highlighted).toBe(NEW_TASK_ROW);
  expect(reviews.taskList).toMatchObject({ focus: "active", highlighted: "2" });
  expect(after(reviews, { kind: "panelViewShown", view: "work" }).taskList.highlighted).toBe("1");
});

test("switching tabs widens the list to every lane", () => {
  const narrowed = after(viewing(TABBED), "laneCycled");
  const reviews = after(narrowed, REVIEWS);

  expect(narrowed.taskList.lane).toBe("work");
  expect(reviews.taskList.lane).toBeNull();
  expect(listShownTasks(reviews).map((each) => each.id)).toEqual(["2", "3"]);
});

test("switching tabs with the list left keeps it following", () => {
  expect(after(viewing(TABBED), REVIEWS).taskList.following).toBe("following");
});

test("showing the tab shown again changes nothing", () => {
  const work = viewing(TABBED);

  expect(after(work, { kind: "panelViewShown", view: "work" })).toBe(work);
});

test("switching to Checks leaves the active list, selecting the conversation", () => {
  const checks = after(viewing(), SELECT_TASKS, "taskListEntered", {
    kind: "panelViewShown",
    view: "checks",
  });

  expect(checks.selected).toBe("conversation");
  expect(checks.taskList.focus).toBe("left");
});
