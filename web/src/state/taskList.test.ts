import type { TaskState } from "../protocol";
import { attachTo, receive, reduceAll } from "../testing/state";
import { type TaskStatus, titleTaskList } from "../view/tasks";
import type { AppEvent, AppState } from "./app";
import { decideAccept, findHeldTaskRow, findMarkedTaskRow, INITIAL_STATE } from "./app";
import { NEW_TASK_ROW } from "./taskList";
import { buildShownTaskList, listShownTasks } from "./taskRows";

const AGENTS = [
  { name: "planner", label: "Planner", conversational: true, lane: "planner" },
  { name: "coder", label: "Coder", conversational: false, skills: ["code-style"] },
  { name: "reviewer", label: "Reviewer", conversational: false, lane: "review" },
];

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

function attachSession(tasks: readonly TaskState[] = TASKS, extra: object = {}): AppState {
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
  return reduceAll(
    INITIAL_STATE,
    ...attachTo(receive(snapshot), { catalog: receive(catalog, { session: null }) }),
  );
}

const DOWN: AppEvent = { kind: "taskMoved", by: 1 };
const UP: AppEvent = { kind: "taskMoved", by: -1 };

function click(id: string): AppEvent {
  return { kind: "taskClicked", id };
}

test("a session's tasks show as rows, kept current by TasksChanged and TaskChanged", () => {
  const state = attachSession();
  expect(buildShownTaskList(state).rows.map((row) => `${row.id} ${row.status}`)).toEqual([
    "7 completed",
    "12 running",
    "13 pending",
    "40 error",
  ]);
  const changed = reduceAll(
    state,
    receive({ type: "task_changed", task: task("12", "verifying") }),
  );
  expect(buildShownTaskList(changed).rows[1]?.status).toBe("verifying");
  const listed = reduceAll(state, receive({ type: "tasks_changed", tasks: [task("1")] }));
  expect(buildShownTaskList(listed).rows.map((row) => row.id)).toEqual(["1"]);
});

test("a task list change applies its changed tasks, removals and order to the list", () => {
  const state = attachSession();
  const change = {
    type: "task_list_changed",
    changed: [task("12", "completed"), task("41")],
    removed: ["40"],
    order: ["41", "7", "12", "13"],
  };
  const whole = [task("41"), TASKS[0], task("12", "completed"), TASKS[2]];

  const changed = reduceAll(state, receive(change));
  const listed = reduceAll(state, receive({ type: "tasks_changed", tasks: whole }));

  expect(buildShownTaskList(changed).rows.map((row) => `${row.id} ${row.status}`)).toEqual([
    "41 pending",
    "7 completed",
    "12 completed",
    "13 pending",
  ]);
  expect(changed.conversation.tasks).toEqual(listed.conversation.tasks);
});

test("a task list change with only an order moves the tasks, skipping ids it doesn't know", () => {
  const state = attachSession();

  const moved = reduceAll(state, receive({ type: "task_list_changed", order: ["13", "99", "7"] }));

  expect(buildShownTaskList(moved).rows.map((row) => row.id)).toEqual(["13", "7"]);
});

test("a row's details read the workspace's skills and the tasks waiting to merge", () => {
  const state = attachSession([task("7", "completed")], { waiting_to_merge: ["7"] });
  expect(buildShownTaskList(state).rows[0]?.details).toBe(
    "default · read + web · skills: code-style + layers · waiting to merge",
  );
  const lifted = reduceAll(
    state,
    receive({
      type: "session_state_changed",
      session: "s1",
      active: true,
      state: "idle",
      viewers: 1,
    }),
  );
  expect(lifted.waitingToMerge).toEqual([]);
  const elsewhere = reduceAll(
    state,
    receive({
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
  const state = reduceAll(
    attachSession([task("1")]),
    receive({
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
  expect(buildShownTaskList(state).rows[0]?.details).toMatch(/ · waiting: 2 coders busy · /);
});

test("a click holds the list on its row; j moves, a new running task doesn't, esc follows", () => {
  const clicked = reduceAll(attachSession(), click("12"));
  expect(clicked.taskList).toEqual({
    following: "picked",
    highlighted: "12",
    lane: null,
    note: null,
  });
  const moved = reduceAll(clicked, DOWN, DOWN, DOWN, DOWN, UP, UP);
  expect(moved.taskList.highlighted).toBe("13");
  const running = reduceAll(moved, receive({ type: "task_changed", task: task("13", "running") }));
  expect(running.taskList).toBe(moved.taskList);
  const following = reduceAll(moved, "taskListEscaped");
  expect(following.taskList).toMatchObject({ following: "following", highlighted: "13" });
  expect(reduceAll(following, "taskListEscaped").taskList).toBe(following.taskList);
});

test("a held list's highlighted row is the held row, and marks the list", () => {
  const clicked = reduceAll(attachSession(), click("40"));
  expect(findHeldTaskRow(clicked)).toBe("40");
  expect(findMarkedTaskRow(clicked)).toBe("40");
});

test.each<[string, AppState]>([
  ["following", reduceAll(attachSession(), click("40"), "taskListEscaped")],
  ["with the sidebar hidden", reduceAll(attachSession(), click("40"), "sidebarToggled")],
  [
    "on Checks, which shows no task list",
    reduceAll(attachSession(), click("40"), { kind: "panelViewShown", view: "checks" }),
  ],
])("a list %s holds no row the keys act on", (_, state) => {
  expect(findHeldTaskRow(state)).toBeNull();
});

test("a list following marks no row", () => {
  expect(findMarkedTaskRow(reduceAll(attachSession(), click("40"), "taskListEscaped"))).toBeNull();
});

test("moving with nothing highlighted highlights the first row", () => {
  expect(reduceAll(attachSession(), DOWN).taskList.highlighted).toBe("7");
});

test("the highlight moves past the last task onto the + new task row, and stops there", () => {
  const last = reduceAll(attachSession(), { kind: "taskClicked", id: "40" }, DOWN);
  expect(last.taskList.highlighted).toBe(NEW_TASK_ROW);
  expect(reduceAll(last, DOWN).taskList.highlighted).toBe(NEW_TASK_ROW);
  expect(reduceAll(last, UP).taskList.highlighted).toBe("40");
});

test("picking a row holds the list there; picking the row a held list highlights edits it", () => {
  const picked = reduceAll(attachSession(), { kind: "taskPicked", id: "40" });
  expect(picked.taskList).toMatchObject({ following: "picked", highlighted: "40" });
  expect(picked.editor).toBeNull();
  const other = reduceAll(picked, { kind: "taskPicked", id: "7" });
  expect(other.taskList.highlighted).toBe("7");
  expect(other.editor).toBeNull();
  expect(reduceAll(picked, { kind: "taskPicked", id: "40" }).editor).not.toBeNull();
  const following = reduceAll(picked, "taskListEscaped", { kind: "taskPicked", id: "40" });
  expect(following.editor).toBeNull();
});

test("picking the + new task row a held list highlights opens a new task", () => {
  const held = reduceAll(attachSession(), click(NEW_TASK_ROW), {
    kind: "taskPicked",
    id: NEW_TASK_ROW,
  });
  expect(held.editor).not.toBeNull();
});

test("scrolling the list holds it, once", () => {
  const held = reduceAll(attachSession(), "taskListHeld");
  expect(held.taskList.following).toBe("held");
  expect(reduceAll(held, "taskListHeld")).toBe(held);
});

test("scrolling the list holds it without giving its keys or its highlight a row", () => {
  const state = attachSession();
  const onActive = { ...state, taskList: { ...state.taskList, highlighted: "12" } };
  const held = reduceAll(onActive, "taskListHeld");
  expect(findHeldTaskRow(held)).toBeNull();
  expect(findMarkedTaskRow(held)).toBeNull();
  expect(buildShownTaskList(held).follows).toBeNull();
  expect(titleTaskList(held.taskList.following, held.taskList.lane)).toBe("Task list · held");
});

test("scrolling a list a click picked keeps its row", () => {
  const picked = reduceAll(attachSession(), click("40"), "taskListHeld");
  expect(picked.taskList.following).toBe("picked");
  expect(findHeldTaskRow(picked)).toBe("40");
});

test.each<[string, AppEvent]>([
  ["a marked entry", { kind: "entryMarked", id: 1 }],
  ["a clicked agent row", { kind: "agentClicked", id: "agent-1" }],
])("%s lets a list a scroll held follow the active task again", (_, event) => {
  const released = reduceAll(attachSession(), "taskListHeld", event);
  expect(released.taskList.following).toBe("following");
  expect(buildShownTaskList(released).follows).toBe("12");
});

test("picking the row a scrolled list left highlighted picks it without editing it", () => {
  const state = attachSession();
  const onActive = { ...state, taskList: { ...state.taskList, highlighted: "12" } };
  const picked = reduceAll(onActive, "taskListHeld", { kind: "taskPicked", id: "12" });
  expect(picked.editor).toBeNull();
  expect(picked.taskList).toMatchObject({ following: "picked", highlighted: "12", note: null });
});

test("esc on a list a click picked follows again", () => {
  const following = reduceAll(attachSession(), click("40"), "taskListEscaped");
  expect(following.taskList.following).toBe("following");
  expect(findHeldTaskRow(following)).toBeNull();
  expect(buildShownTaskList(following).follows).toBe("12");
});

test("L narrows the list to each lane its tasks run in, then shows them all again", () => {
  const work = reduceAll(attachSession(), "laneCycled");
  expect(work.taskList.lane).toBe("work");
  expect(listShownTasks(work).map((each) => each.id)).toEqual(["7", "12", "13"]);
  const review = reduceAll(work, "laneCycled");
  expect(review.taskList.lane).toBe("review");
  expect(listShownTasks(review).map((each) => each.id)).toEqual(["40"]);
  expect(reduceAll(review, "laneCycled").taskList.lane).toBeNull();
});

test("f shows why the highlighted task ended, as it was, and esc closes it", () => {
  const onFailed = reduceAll(attachSession(), { kind: "taskClicked", id: "40" }, "whyOpened");
  expect(onFailed.why?.id).toBe("40");
  const changed = reduceAll(onFailed, receive({ type: "tasks_changed", tasks: [] }));
  expect(changed.why?.reason).toBe("boom");
  expect(reduceAll(onFailed, "whyClosed").why).toBeNull();
  expect(reduceAll(attachSession(), { kind: "taskClicked", id: "7" }, "whyOpened").why).toBeNull();
});

test("a why? clicked highlights its row and shows why its task ended", () => {
  const clicked = reduceAll(attachSession(), { kind: "whyClicked", id: "40" });
  expect(clicked.taskList.highlighted).toBe("40");
  expect(clicked.taskList.following).toBe("picked");
  expect(clicked.why?.id).toBe("40");
});

test("ctrl+b hides the sidebar, keeping the list held, and shows it again", () => {
  const hidden = reduceAll(attachSession(), click("40"), "sidebarToggled");
  expect(hidden.sidebar).toBe("hidden");
  expect(hidden.taskList.following).toBe("picked");
  expect(reduceAll(hidden, "sidebarToggled").sidebar).toBe("shown");
});

test("a narrowed window hides the sidebar", () => {
  expect(reduceAll(attachSession(), "windowNarrowed").sidebar).toBe("hidden");
});

test("a narrowed window leaves a hidden sidebar as it is", () => {
  const hidden = reduceAll(attachSession(), "sidebarToggled");
  expect(reduceAll(hidden, "windowNarrowed")).toBe(hidden);
});

test("a new Snapshot follows again, all lanes shown, nothing held or explained", () => {
  const held = reduceAll(
    attachSession(),
    { kind: "taskClicked", id: "40" },
    "laneCycled",
    "whyOpened",
  );
  const again = reduceAll(held, receive({ type: "snapshot", session: { id: "s1", name: "s1" } }));
  expect(again.taskList).toEqual({
    following: "following",
    highlighted: null,
    lane: null,
    note: null,
  });
  expect([again.why, again.conversation.tasks, again.waitingToMerge]).toEqual([null, [], []]);
});

test("selecting in Flow a task the narrowed lane leaves out widens the list to show it", () => {
  const narrowed = reduceAll(attachSession(), "laneCycled", { kind: "centreShown", view: "flow" });
  const selected = reduceAll(narrowed, { kind: "flowSelected", id: "40" });
  expect(narrowed.taskList.lane).toBe("work");
  expect(selected.taskList).toMatchObject({ lane: null, highlighted: "40" });
  expect(listShownTasks(selected).map((each) => each.id)).toContain("40");
  const kept = reduceAll(narrowed, { kind: "flowSelected", id: "12" });
  expect(kept.taskList).toMatchObject({ lane: "work", highlighted: "12" });
});

test("enter on Flow's task the narrowed lane leaves out widens the list and holds it there", () => {
  const selected = reduceAll(
    attachSession(),
    { kind: "taskClicked", id: "40" },
    "laneCycled",
    { kind: "centreShown", view: "flow" },
    "flowEntered",
  );
  expect(selected.taskList).toMatchObject({ lane: null, highlighted: "40", following: "picked" });
  expect(listShownTasks(selected).map((each) => each.id)).toContain("40");
});

test("a new Snapshot keeps the highlight on a task it still lists, and drops any other", () => {
  const snapshot = { type: "snapshot", session: { id: "s1", name: "s1" }, tasks: TASKS };
  const kept = reduceAll(attachSession(), { kind: "taskClicked", id: "40" }, receive(snapshot));
  expect(kept.taskList).toMatchObject({ following: "following", highlighted: "40" });
  const newRow = reduceAll(
    attachSession(),
    { kind: "taskClicked", id: NEW_TASK_ROW },
    receive(snapshot),
  );
  expect(newRow.taskList.highlighted).toBeNull();
});

test.each<[string, AppState, string | null]>([
  ["no tasks", attachSession([]), null],
  ["no active task", attachSession([task("1", "completed"), task("2")]), null],
  ["one running task", attachSession([task("1", "completed"), task("2", "running")]), "2"],
  [
    "a verifying task below a running one",
    attachSession([task("1", "completed"), task("2", "running"), task("3", "verifying")]),
    "2",
  ],
  [
    "a verifying task above a running one",
    attachSession([task("1", "verifying"), task("2", "running")]),
    "1",
  ],
  [
    "a lane without the active task",
    reduceAll(
      attachSession([task("1", "running"), task("2", "completed", "reviewer")]),
      "laneCycled",
      "laneCycled",
    ),
    null,
  ],
  ["a held list", reduceAll(attachSession(), "taskListHeld"), null],
])("the list follows, with %s, the topmost active task shown", (_, state, followed) => {
  expect(buildShownTaskList(state).follows).toBe(followed);
});

test("off any workspace, the rows read no roles, waits or skills", () => {
  const tasks = [task("7", "completed")];
  const off = { ...INITIAL_STATE, conversation: { ...INITIAL_STATE.conversation, tasks } };
  expect(buildShownTaskList(off).rows[0]?.details).toBe("default · read + web");
});

test("accepting a listed draft is an accept_task command", () => {
  const state = attachSession([...TASKS, task("50", "draft")]);
  expect(decideAccept(state, "50")).toEqual({ type: "accept_task", task_id: "50" });
});

test("accepting a task that isn't a draft decides nothing", () => {
  expect(decideAccept(attachSession(), "12")).toBeNull();
});

test("accepting an unlisted task decides nothing", () => {
  expect(decideAccept(attachSession(), "99")).toBeNull();
});

const TABBED = [
  task("1", "completed", "coder", { queued_as: "task" }),
  task("2", "running", "reviewer", { queued_as: "review" }),
  task("3", "pending", "coder", { queued_as: "review", fixes: "2" }),
  task("4", "pending", "coder", { fixes: "2" }),
];
const REVIEWS: AppEvent = { kind: "panelViewShown", view: "reviews" };

test("Reviews shows the review tasks alone, a fix indented only under a task shown with it", () => {
  const work = attachSession(TABBED);
  const reviews = reduceAll(work, REVIEWS);

  expect(buildShownTaskList(work).rows.map((row) => [row.id, row.fix])).toEqual([
    ["1", false],
    ["4", false],
  ]);
  expect(buildShownTaskList(reviews).rows.map((row) => [row.id, row.fix])).toEqual([
    ["2", false],
    ["3", true],
  ]);
  expect(buildShownTaskList(reviews).follows).toBe("2");
  expect(buildShownTaskList(work).follows).toBeNull();
});

test("on Reviews the keys move among its rows, with no + new task row", () => {
  const entered = reduceAll(attachSession(TABBED), REVIEWS, click("2"));

  expect(entered.taskList.highlighted).toBe("2");
  expect(reduceAll(entered, DOWN, DOWN).taskList.highlighted).toBe("3");
});

const ORIGINS = [
  task("1", "running", "reviewer", { queued_as: "review", origin: "merge-pass" }),
  task("2", "pending", "reviewer", { queued_as: "review", origin: "fit-review" }),
  task("3", "pending", "coder", { queued_as: "review", origin: "fit-review", fixes: "1" }),
  task("4", "pending", "reviewer", { queued_as: "review", origin: "merge-pass" }),
  task("5", "pending", "reviewer", { queued_as: "review" }),
];

test("on Reviews the keys move through the drawn groups' rows, group by group", () => {
  const reviews = reduceAll(attachSession(ORIGINS), REVIEWS);
  const { rows, groups } = buildShownTaskList(reviews);
  const drawn = (groups ?? []).flatMap((group) => group.rows.map((row) => row.id));
  const entered = reduceAll(reviews, click("5"), UP, UP, UP, UP, UP);
  const walked = [0, 1, 2, 3, 4].map(
    (steps) => reduceAll(entered, ...Array<AppEvent>(steps).fill(DOWN)).taskList.highlighted,
  );

  expect(drawn).toEqual(["5", "1", "4", "2", "3"]);
  expect(rows.map((row) => row.id)).toEqual(drawn);
  expect(listShownTasks(reviews).map((each) => each.id)).toEqual(drawn);
  expect(walked).toEqual(drawn);
});

test("on Reviews the list follows the topmost active task in the drawn groups' order", () => {
  const reviews = reduceAll(
    attachSession([
      task("1", "running", "reviewer", { queued_as: "review", origin: "merge-pass" }),
      task("2", "pending", "reviewer", { queued_as: "review", origin: "fit-review" }),
      task("3", "running", "reviewer", { queued_as: "review" }),
    ]),
    REVIEWS,
  );

  expect(buildShownTaskList(reviews).rows.map((row) => row.id)).toEqual(["3", "2", "1"]);
  expect(buildShownTaskList(reviews).follows).toBe("3");
  expect(buildShownTaskList(reviews).follows).toBe("3");
});

test("Work draws its rows ungrouped, and Checks draws none", () => {
  const checks = reduceAll(attachSession(TABBED), { kind: "panelViewShown", view: "checks" });

  expect(buildShownTaskList(attachSession(TABBED)).groups).toBeNull();
  expect(buildShownTaskList(checks)).toEqual({ rows: [], groups: null, follows: null });
});

test("L narrows by the lanes of the tab's tasks alone", () => {
  const reviews = reduceAll(attachSession(TABBED), REVIEWS, "laneCycled");

  expect(reviews.taskList.lane).toBe("work");
  expect(reduceAll(reviews, "laneCycled").taskList.lane).toBe("review");
  expect(reduceAll(attachSession(TABBED), "laneCycled", "laneCycled").taskList.lane).toBeNull();
});

test("Checks shows no task list, so its keys find no row", () => {
  const checks = reduceAll(attachSession(TABBED), { kind: "panelViewShown", view: "checks" });

  expect(buildShownTaskList(checks).rows).toEqual([]);
  expect(reduceAll(checks, DOWN).taskList.highlighted).toBeNull();
});

test("L on Checks finds no lane to narrow to", () => {
  const checks = reduceAll(attachSession(TABBED), { kind: "panelViewShown", view: "checks" });

  expect(reduceAll(checks, "laneCycled").taskList.lane).toBeNull();
});

test("switching tabs puts the held list's highlight on a row of the new tab", () => {
  const onNew = reduceAll(attachSession(TABBED), click(NEW_TASK_ROW));
  const reviews = reduceAll(onNew, REVIEWS);

  expect(onNew.taskList.highlighted).toBe(NEW_TASK_ROW);
  expect(reviews.taskList).toMatchObject({ following: "picked", highlighted: "2" });
  expect(reduceAll(reviews, { kind: "panelViewShown", view: "work" }).taskList.highlighted).toBe(
    "1",
  );
});

test("switching tabs widens the list to every lane", () => {
  const narrowed = reduceAll(attachSession(TABBED), "laneCycled");
  const reviews = reduceAll(narrowed, REVIEWS);

  expect(narrowed.taskList.lane).toBe("work");
  expect(reviews.taskList.lane).toBeNull();
  expect(listShownTasks(reviews).map((each) => each.id)).toEqual(["2", "3"]);
});

test("switching tabs with the list left keeps it following", () => {
  expect(reduceAll(attachSession(TABBED), REVIEWS).taskList.following).toBe("following");
});

test("showing the tab shown again changes nothing", () => {
  const work = attachSession(TABBED);

  expect(reduceAll(work, { kind: "panelViewShown", view: "work" })).toBe(work);
});
