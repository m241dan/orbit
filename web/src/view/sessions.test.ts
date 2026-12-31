import type { Activity, SessionSummary } from "../protocol";
import { clockTime, localTime } from "./clock";
import { confirmDeleteSession, noticeConfirm } from "./confirm";
import { keptHighlight } from "./keptHighlight";
import {
  ACTIVATE_CHOICE,
  canOpen,
  describeListedRow,
  describeWait,
  findDeleteRefusal,
  findRenameRefusal,
  findTurnedIdle,
  findViewing,
  isReadOnly,
  isViewedOnly,
  JUST_LOOK_CHOICE,
  labelNameBox,
  offerActivation,
  offerIdleNow,
  type PickerRow,
  pausedWords,
  pickedCommands,
  pickerRows,
  runningWords,
  type SessionRow,
  sessionsHint,
  splitSessionLabel,
  startingCommands,
  viewingMark,
  wordAge,
  wordRunPill,
} from "./sessions";

const UTC = "UTC";
const MAIN: SessionSummary = { id: "s1", name: "main", active: true, state: "idle" };
const OLD: SessionSummary = { id: "s2", name: "old" };
const OLDER: SessionSummary = { id: "s3", name: "older" };
const SESSIONS = [OLD, MAIN, OLDER];
const CODER_WAIT = { kind: "waiting_for_coder" as const, position: 2 };
const NO_WORK = { counts: [], cost: "" };
const NEW_SESSION_ROW = { kind: "new" } as const;
const ACTIVATION_TITLE = "Not the active session";

function row(summary: SessionSummary, extra: Partial<SessionRow> = {}): SessionRow {
  return { kind: "session", summary, attached: false, resume: false, ...extra };
}

function labels(rows: readonly PickerRow[]): string[] {
  return rows.map((each) => describeListedRow(each).label);
}

function label(summary: SessionSummary, extra: Partial<SessionRow> = {}): string {
  return describeListedRow(row(summary, extra)).label;
}

function describeWork(summary: SessionSummary) {
  return describeListedRow(row(summary)).work;
}

function wordState(activity: Activity[]): string | null {
  return runningWords([{ ...MAIN, state: "running", activity }]);
}

test("a workspace the app isn't on is viewed unjoined, its active session to resume", () => {
  const place = { workspace: "w9", session: "s9" };

  expect(findViewing("w1", SESSIONS, place)).toEqual({
    workspace: "w1",
    attached: "s1",
    joined: false,
  });
  expect(findViewing("w1", [OLD], { workspace: null, session: null }).attached).toBeNull();
});

test("the workspace the app is on is viewed joined, at the session it views", () => {
  expect(findViewing("w1", SESSIONS, { workspace: "w1", session: "s2" })).toEqual({
    workspace: "w1",
    attached: "s2",
    joined: true,
  });
});

test("unjoined, the active session comes first to resume, then the others in order", () => {
  const rows = pickerRows(
    SESSIONS,
    findViewing("w1", SESSIONS, { workspace: null, session: null }),
    true,
  );

  expect(labels(rows)).toEqual(["Resume main · active", "old", "older", "New session"]);
});

test("with no sessions, New session is the only row", () => {
  const viewing = { workspace: "w1", attached: null, joined: false };

  expect(pickerRows([], viewing, true)).toEqual([NEW_SESSION_ROW]);
});

test("joined, the session viewed comes first, marked, not to resume", () => {
  const viewing = { workspace: "w1", attached: "s3", joined: true };

  const rows = pickerRows(SESSIONS, viewing, false);

  expect(labels(rows)).toEqual(["● older", "old", "main · active", "New session"]);
});

test.each([
  ["moved, on its session", ["s1", "s2", "s3"], 1, ["s1", "s3", "s2"], 2],
  ["kept, on its session", ["s1", "s2", "s3"], 2, ["s1", "s2", "s3"], 2],
  ["its session gone, where it was", ["s1", "s2", "s3"], 1, ["s1", "s3"], 1],
  ["its session gone, within the sessions", ["s1", "s2", "s3"], 2, ["s1", "s2"], 1],
  ["on New session, a session added", ["s1", "s2"], 2, ["s1", "s2", "s4"], 3],
  ["on New session, a session gone", ["s1", "s2"], 2, ["s1"], 1],
  ["no session left, on New session", ["s1"], 0, [], 0],
])("the highlight relisted, %s", (_case, shown, highlighted, keys, index) => {
  expect(keptHighlight(shown, highlighted, keys)).toBe(index);
});

test("a row says when it was last active and its state, its tasks and cost apart", () => {
  const summary: SessionSummary = {
    ...MAIN,
    last_active: "2026-10-16T18:02:00Z",
    state: "running",
    viewers: 2,
    counts: { pending: 2, completed: 3, draft: 1, running: 1 },
    usage: { input_tokens: 1_200_000, cost_usd: 0.84 },
  };

  expect(label(summary)).toBe(
    `main · ${localTime("2026-10-16T18:02:00Z")} · active · running · viewed by 2`,
  );
  expect(describeWork(summary)).toEqual({
    counts: [
      { status: "completed", count: 3 },
      { status: "running", count: 1 },
      { status: "pending", count: 2 },
      { status: "draft", count: 1 },
    ],
    cost: "1.2M tok · $0.84",
  });
});

test("a row costs without tasks, and has neither while nothing's spent", () => {
  const spent = { ...OLD, usage: { input_tokens: 1_200_000, cost_usd: 0.84 } };

  expect(describeWork(spent)).toEqual({ counts: [], cost: "1.2M tok · $0.84" });
  expect(describeWork(OLD)).toEqual(NO_WORK);
});

test.each([
  ["locked", { ...OLD, locked: true }],
  ["unreadable", { ...OLD, unreadable: "bad JSON" }],
])("a %s session shows no tasks or cost", (_case, summary) => {
  const counted = { ...summary, counts: { completed: 3 }, usage: { cost_usd: 0.84 } };

  expect(describeWork(counted)).toEqual(NO_WORK);
});

test("a session running and waiting for a coder says where it waits", () => {
  const waiting = (position: number) => ({
    ...OLD,
    state: "running" as const,
    activity: [{ kind: "waiting_for_coder" as const, position }],
  });

  expect(label(waiting(2))).toBe("old · waiting for a coder: 2nd in line");
  expect(label(waiting(1))).toBe("old · waiting for a coder: next in line");
});

test("the app viewing a session doesn't count itself among its viewers", () => {
  expect(label({ ...OLD, viewers: 1 }, { attached: true })).toBe("● old");
  expect(label({ ...OLD, viewers: 3 }, { attached: true })).toBe("● old · viewed by 2");
});

test("a locked session says it's open in another orbit, and can't be opened", () => {
  const locked = { ...OLD, locked: true, last_active: "2026-10-16T18:02:00Z", active: true };

  expect(label(locked)).toBe(`old · ${localTime(locked.last_active)} · open in another orbit`);
  expect(canOpen(locked)).toBe(false);
});

test("an unreadable session says why, and can't be opened", () => {
  const unreadable = { ...OLD, unreadable: "bad JSON" };

  expect(label(unreadable)).toBe("old · unreadable: bad JSON");
  expect(canOpen(unreadable)).toBe(false);
  expect(canOpen(OLD)).toBe(true);
});

test("a paused run says why and when it starts again", () => {
  const until = "2026-10-16T18:01:00Z";

  expect(pausedWords({ ...OLD, paused_until: until, paused_for: "usage_limit" }, UTC)).toBe(
    "run paused: usage limit on claude; starts again at 18:01",
  );
  expect(
    pausedWords(
      { ...OLD, paused_until: until, paused_for: "api_unavailable", paused_runtime: "kiro" },
      UTC,
    ),
  ).toBe("run paused: kiro's API isn't answering; trying again at 18:01");
  expect(pausedWords({ ...OLD, paused_until: until }, UTC)).toBe(
    "run paused; starts again at 18:01",
  );
  expect(pausedWords(OLD)).toBeNull();
  expect(label({ ...OLD, paused_until: until })).toBe(
    `old · run paused; starts again at ${clockTime(until)}`,
  );
});

test("times in different zones each give their zone's time, and agree when repeated", () => {
  const when = "2026-10-16T18:02:00Z";
  expect(localTime(when, UTC)).toBe("Oct 16 18:02");
  expect(localTime(when, "Asia/Tokyo")).toBe("Oct 17 03:02");
  expect(clockTime(when, "America/New_York")).toBe("14:02");
  expect(localTime(when, UTC)).toBe("Oct 16 18:02");
  expect(clockTime(when, "Asia/Tokyo")).toBe("03:02");
});

test("times are local by default", () => {
  expect(localTime("2026-10-16T18:02:00Z")).toMatch(/^[A-Z][a-z]{2} \d{1,2} \d\d:\d\d$/);
});

test.each([
  [{ kind: "waiting_for_checks" as const, position: 3 }, "waiting for checks: 3rd in line"],
  [{ kind: "waiting_for_checks" as const }, "waiting for checks"],
  [{ kind: "waiting_for_memory" as const }, "waiting for memory"],
  [
    { kind: "waiting_for_memory" as const, free_bytes: 1_200_000_000, needed_bytes: 2e9 },
    "waiting for memory: 1.2 GB free, needs 2 GB",
  ],
  [
    { kind: "waiting_for_memory" as const, free_bytes: 0, needed_bytes: 2e9, work: "command" },
    "command waiting for memory: 0 GB free, needs 2 GB",
  ],
  [{ kind: "waiting_for_memory" as const, work: "command" }, "command waiting for memory"],
  [{ kind: "waiting_for_memory" as const, work: "newer" }, "waiting for memory"],
  [
    { kind: "waiting_for_memory" as const, free_bytes: 11.7e9, needed_bytes: 4.3e9, pod_places: 1 },
    "waiting for a Forge pod place (local_pods 1)",
  ],
  [
    { kind: "waiting_for_memory" as const, needed_bytes: 0, pod_places: 2, work: "command" },
    "command waiting for a Forge pod place (local_pods 2)",
  ],
])("the wait %j reads %s", (wait, text) => {
  expect(describeWait(wait)).toBe(text);
});

test("gigabytes keep one decimal unless it's 0", () => {
  const wait = {
    kind: "waiting_for_memory" as const,
    free_bytes: 1_249_999_999,
    needed_bytes: 2e9,
  };

  expect(describeWait(wait)).toBe("waiting for memory: 1.2 GB free, needs 2 GB");
});

test("task counts list finished work first, leaving out none", () => {
  const counted = { ...OLD, counts: { draft: 1, pending: 0, completed: 3, error: 1 } };

  expect(describeWork(counted).counts).toEqual([
    { status: "completed", count: 3 },
    { status: "error", count: 1 },
    { status: "draft", count: 1 },
  ]);
  expect(describeWork({ ...OLD, counts: {} }).counts).toEqual([]);
});

test("picking the session viewed sends nothing", () => {
  expect(pickedCommands(OLD, SESSIONS, "s2", "w1")).toEqual([]);
});

test("picking a session while the active one is idle and unviewed activates it", () => {
  expect(pickedCommands(OLD, SESSIONS, null, "w1")).toEqual([
    { type: "attach", workspace: "w1", session: "s2" },
    { type: "activate_session", session: "s2" },
  ]);
  expect(pickedCommands(OLD, [OLD], null, "w1")).toHaveLength(2);
});

test("viewing the active session alone doesn't keep a pick from activating", () => {
  const viewed = [{ ...MAIN, viewers: 1 }, OLD];

  expect(pickedCommands(OLD, viewed, "s1", "w1")).toHaveLength(2);
  expect(pickedCommands(OLD, viewed, null, "w1")).toHaveLength(1);
});

test("picking the active session, or any while it runs, only views it", () => {
  const running = [{ ...MAIN, state: "running" as const }, OLD];
  const attach = { type: "attach", workspace: "w1", session: "s2" } as const;

  expect(pickedCommands(OLD, running, null, "w1")).toEqual([attach]);
  expect(pickedCommands(MAIN, SESSIONS, null, "w1")).toEqual([
    { type: "attach", workspace: "w1", session: "s1" },
  ]);
  expect(
    pickedCommands(OLD, [{ id: "s1", name: "main", active: true }, OLD], null, "w1"),
  ).toHaveLength(2);
});

test("starting a session unjoined attaches to the active one first", () => {
  const unjoined = { workspace: "w1", attached: "s1", joined: false };

  expect(startingCommands("auth", unjoined)).toEqual([
    { type: "attach", workspace: "w1", session: "s1" },
    { type: "new_session", name: "auth" },
  ]);
  expect(startingCommands(null, { ...unjoined, joined: true })).toEqual([
    { type: "new_session", name: null },
  ]);
  expect(startingCommands(null, { ...unjoined, attached: null })).toHaveLength(1);
});

test("the hint names the name box's keys, or the list's, esc going back at startup", () => {
  expect(sessionsHint(false, "naming")).toBe("enter start · esc back");
  expect(sessionsHint(true, "renaming")).toBe("enter rename · esc back");
  expect(sessionsHint(true, "list")).toBe("j/k move · enter open · r rename · x delete · esc back");
  expect(sessionsHint(false, "list")).toBe(
    "j/k move · enter open · r rename · x delete · esc close",
  );
});

test("the name box's button saves while renaming, else starts", () => {
  expect(labelNameBox("renaming")).toBe("Save");
  expect(labelNameBox("naming")).toBe("Start");
  expect(labelNameBox("list")).toBe("Start");
});

test.each<[string, SessionSummary, string | null]>([
  ["a saved session", OLD, null],
  ["the open session", MAIN, null],
  [
    "one open in another orbit",
    { ...OLD, locked: true },
    `Can't rename "old": it's open in another orbit.`,
  ],
  [
    "an unreadable one",
    { ...OLD, unreadable: "bad JSON" },
    "Can't rename the session s2: bad JSON.",
  ],
])("renaming %s is refused as the backend refuses it", (_case, summary, why) => {
  expect(findRenameRefusal(summary)).toBe(why);
});

test.each<[string, SessionSummary, boolean, string | null]>([
  ["a saved session", OLD, false, null],
  ["an unreadable one", { ...OLD, unreadable: "bad JSON" }, false, null],
  ["the session this frontend alone views", { ...OLD, viewers: 1 }, true, null],
  ["the open session", MAIN, true, "Can't delete the open session."],
  [
    "one open in another orbit",
    { ...OLD, locked: true },
    false,
    `Can't delete "old": it's open in another orbit.`,
  ],
  [
    "one another frontend views",
    { ...OLD, viewers: 1 },
    false,
    `Can't delete "old": 1 other frontend views it.`,
  ],
  [
    "one others view",
    { ...OLD, viewers: 3 },
    true,
    `Can't delete "old": 2 other frontends view it.`,
  ],
])("deleting %s is refused as the backend refuses it", (_case, summary, attached, why) => {
  expect(findDeleteRefusal(summary, attached)).toBe(why);
});

test("deleting asks first, cancelling by default, to delete from the list's place", () => {
  const from = { workspace: "w1", session: "s1" };
  const confirm = confirmDeleteSession("old", "s2", from);

  expect(noticeConfirm(confirm)).toEqual({
    title: "Delete session",
    message:
      'Delete "old"? Its tasks and review state are gone for good. (y delete · n/esc cancel)',
    choices: ["cancel", "delete"],
    primary: "delete",
  });
  expect(confirm.command).toEqual({ type: "delete_session", session_id: "s2", from });
});

test("a session listed but not active is read-only", () => {
  expect(isReadOnly(SESSIONS, "s2")).toBe(true);
  expect(isReadOnly(SESSIONS, "s1")).toBe(false);
  expect(isReadOnly(SESSIONS, "s9")).toBe(false);
});

test("the viewing mark names what the active session runs", () => {
  expect(viewingMark("old", "today", "running task 3")).toBe(
    "viewing old; today is running task 3 (enter to switch when it's idle)",
  );
});

test("the viewing mark says when the active session is idle", () => {
  expect(viewingMark("old", "today", null)).toBe("viewing old; today is idle (enter to switch)");
});

test("the viewing mark without a known active session says how to switch", () => {
  expect(viewingMark("auth rework", null, null)).toBe(
    "viewing auth rework, not the active session (enter to switch)",
  );
});

test("the viewing mark says the active session waits for a coder", () => {
  const running = [{ ...MAIN, state: "running" as const, activity: [CODER_WAIT] }, OLD];

  expect(viewingMark("old", "main", runningWords(running))).toBe(
    "viewing old; main is waiting for a coder: 2nd in line (enter to switch when it's idle)",
  );
});

test("what the active session runs is none while it's idle or none is active", () => {
  expect(runningWords(SESSIONS)).toBeNull();
  expect(runningWords([OLD])).toBeNull();
  expect(runningWords([{ ...MAIN, state: "running" }])).toBe("running work");
});

test("a session waiting for a coder says its place in line, after what else runs", () => {
  const planner = { kind: "planner" as const };
  const task = { kind: "task_run" as const, task_id: "t1" };

  expect(wordState([task, CODER_WAIT])).toBe("waiting for a coder: 2nd in line");
  expect(wordState([planner, task, CODER_WAIT])).toBe(
    "running the planner and waiting for a coder: 2nd in line",
  );
  expect(wordState([planner, task])).toBe("running the planner and a task");
});

test.each<[string, Activity]>([
  [
    "running the planner and waiting for checks: next in line",
    { kind: "waiting_for_checks", position: 1 },
  ],
  [
    "running the planner and waiting for memory: 1.2 GB free, needs 2 GB",
    { kind: "waiting_for_memory", free_bytes: 1_200_000_000, needed_bytes: 2e9 },
  ],
])("a session says %j while its task run waits, after what else runs", (words, wait) => {
  const planner = { kind: "planner" as const };
  const task = { kind: "task_run" as const, task_id: "t1" };

  expect(wordState([planner, task, wait])).toBe(words);
});

test("each kind of work is named, tasks unnumbered, and none is work", () => {
  expect(wordState([{ kind: "review" }, { kind: "planner" }])).toBe(
    "running the review of a task and the planner",
  );
  expect(wordState([])).toBe("running work");
});

test("the offer to activate an idle workspace's session says it's a view, offering to switch", () => {
  expect(offerActivation("s1", "old", "new", null)).toEqual({
    session: "s1",
    title: ACTIVATION_TITLE,
    message: "old is a read-only view; new is the active session, which runs work.",
    choices: [ACTIVATE_CHOICE, JUST_LOOK_CHOICE],
  });
});

test("the offer to activate while the active session runs says so, offering only to look", () => {
  const offer = offerActivation("s1", "old", "new", "running a task");

  expect(offer.message).toBe("new is running a task; you can switch once it's idle.");
  expect(offer.choices).toEqual([JUST_LOOK_CHOICE]);
});

test("the offer made again once the active session is idle says so, offering to switch", () => {
  expect(offerIdleNow("s1", "new")).toEqual({
    session: "s1",
    title: ACTIVATION_TITLE,
    message: "new is idle now.",
    choices: [ACTIVATE_CHOICE, JUST_LOOK_CHOICE],
  });
});

test.each<[string, SessionSummary[], string | null]>([
  ["idle", [{ id: "s1", name: "new", active: true, state: "idle" }], "new"],
  ["running", [{ id: "s1", name: "new", active: true, state: "running" }], null],
  ["the session held itself", [{ id: "s2", name: "old", active: true, state: "idle" }], null],
  ["none active", [{ id: "s1", name: "new", state: "idle" }], null],
] as [string, SessionSummary[], string | null][])(
  "the active session turned idle names it only when it's idle and not the one held: %s",
  (_, sessions, name) => {
    expect(findTurnedIdle(sessions, "s2")).toBe(name);
  },
);

test("an Attach alone to a session that isn't active views it only", () => {
  const sessions: SessionSummary[] = [
    { id: "s1", name: "new", active: true },
    { id: "s2", name: "old" },
  ] as SessionSummary[];
  const attach = { type: "attach", workspace: "w1", session: "s2" } as const;

  expect(isViewedOnly([attach], sessions)).toBe(true);
  expect(isViewedOnly([{ ...attach, session: "s1" }], sessions)).toBe(false);
  expect(isViewedOnly([attach, { type: "activate_session", session: "s2" }], sessions)).toBe(false);
  expect(isViewedOnly([{ type: "new_session", name: null }], sessions)).toBe(false);
  expect(isViewedOnly([], sessions)).toBe(false);
});

test.each<[string, boolean, [string, boolean][]]>([
  [
    "main · 10:00 · active · running",
    true,
    [
      ["main · 10:00 · ", false],
      ["active", true],
      [" · running", false],
    ],
  ],
  [
    "main · active",
    true,
    [
      ["main · ", false],
      ["active", true],
    ],
  ],
  ["main · active", false, [["main · active", false]]],
  ["active · idle", true, [["active · idle", false]]],
])("the label %j, active %s, splits its active note out", (label, active, parts) => {
  expect(splitSessionLabel(label, active)).toEqual(
    parts.map(([text, isActive]) => ({ text, active: isActive })),
  );
});

test("the New session row lists with no work, openable, and nothing to rename or delete", () => {
  expect(describeListedRow(NEW_SESSION_ROW)).toEqual({
    key: "",
    label: "New session",
    active: false,
    work: NO_WORK,
    openable: true,
    changes: null,
  });
});

test("a session's row lists its label, work, and whether it opens, renames and deletes", () => {
  const spent = { ...OLD, counts: { completed: 2 }, usage: { cost_usd: 1.5 } };

  expect(describeListedRow(row(spent))).toEqual({
    key: "s2",
    label: "old",
    active: false,
    work: { counts: [{ status: "completed", count: 2 }], cost: "$1.50" },
    openable: true,
    changes: { renamable: true, deletable: true },
  });
});

test("the active session's row is active and can't be deleted", () => {
  const listed = describeListedRow(row(MAIN, { attached: true }));

  expect(listed.active).toBe(true);
  expect(listed.changes).toEqual({ renamable: true, deletable: false });
});

test("a locked session's row can't be opened, renamed or deleted", () => {
  const listed = describeListedRow(row({ ...OLD, locked: true }));

  expect(listed.openable).toBe(false);
  expect(listed.work).toEqual(NO_WORK);
  expect(listed.changes).toEqual({ renamable: false, deletable: false });
});

test.each<[number, string, string]>([
  [0, "Run in progress", "Run in progress"],
  [1, "1 agent", "Run in progress · 1 agent"],
  [2, "2 agents", "Run in progress · 2 agents"],
])("the running pill with %i agents reads %s, titled %s", (agents, words, title) => {
  expect(wordRunPill(agents)).toEqual({ words, title });
});

const NOON = Date.parse("2026-12-09T12:00:00Z");

test.each([
  ["2026-12-09T11:59:30Z", "now"],
  ["2026-12-09T11:48:00Z", "12m"],
  ["2026-12-09T09:00:00Z", "3h"],
  ["2026-12-07T12:00:00Z", "2d"],
  ["2026-12-01T12:00:00Z", "Dec 1"],
  ["2026-11-28T12:00:00Z", "Nov 28"],
  ["2025-11-28T12:00:00Z", "Nov 28, 2025"],
  ["2026-12-09T12:05:00Z", "now"],
])("a session last active at %s is %s old", (lastActive, age) => {
  expect(wordAge(lastActive, NOON, UTC)).toBe(age);
});

test("a session with no time it was last active, or one that can't be read, has no age", () => {
  expect(wordAge(null, NOON, UTC)).toBeNull();
  expect(wordAge(undefined, NOON, UTC)).toBeNull();
  expect(wordAge("bogus", NOON, UTC)).toBeNull();
});

const NEW_YEAR_NOON = Date.parse("2027-01-10T12:00:00Z");

test("a session's date takes its year from the time zone, not from UTC, at a year boundary", () => {
  expect(wordAge("2027-01-01T03:00:00Z", NEW_YEAR_NOON, "America/New_York")).toBe("Dec 31, 2026");
  expect(wordAge("2026-12-31T20:00:00Z", NEW_YEAR_NOON, "Asia/Tokyo")).toBe("Jan 1");
});

test("a session's date is read in the local time zone by default", () => {
  expect(wordAge("2025-06-15T12:00:00Z", NOON)).toMatch(/^Jun 1[456], 2025$/);
});
