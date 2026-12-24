import type { TaskState } from "../protocol";
import { role, SHIPPED_TRIGGERS, WORKSPACE_ROLES } from "../testing/tabs";
import {
  filterTabEntries,
  findShownTab,
  isGroupStart,
  type Layout,
  layOutStrip,
  markUnread,
  NO_LAYOUT,
  NO_SEATING,
  pinnedKeys,
  type Scope,
  type Seated,
  type Seating,
  seatAgent,
  seatAgents,
  stepConversation,
  stepTab,
  tabKey,
  taskTabKey,
  unseatAgent,
  wordTabDots,
} from "./tabs";

const SHIPPED: Layout = { triggers: SHIPPED_TRIGGERS, agents: WORKSPACE_ROLES };

const ALL_TAB = findShownTab([], null);

function agent(id: string, agentRole: string, tab: string | null = null): Seated {
  return { agent_id: id, role: agentRole, tab };
}

function seatInOrder(layout: Layout, ...agents: Seated[]): Seating {
  const pinned = pinnedKeys(layout);
  return agents.reduce((seating, each) => seatAgent(seating, each, pinned), NO_SEATING);
}

function labels(
  layout: Layout,
  seating: Seating = NO_SEATING,
  busy: Record<string, boolean> = {},
  unread: string[] = [],
): string[] {
  return layOutStrip(layout, seating, busy, unread).map((tab) => tab.name);
}

test("the strip starts with All and a tab per built-in role", () => {
  expect(labels(NO_LAYOUT)).toEqual(["All", "planner", "experimenter", "coder", "reviewer"]);
});

test("with the shipped roles and triggers the strip reads the triggers' tabs, then architect", () => {
  expect(labels(SHIPPED)).toEqual([
    "All",
    "planner",
    "experimenter",
    "coder",
    "review",
    "super-review",
    "knowledge-review",
    "overview",
    "architect",
  ]);
});

test("a role only tabbed triggers queue keeps its tab while it's conversational", () => {
  const layout = { ...SHIPPED, agents: [role("reviewer", true, "review-lane")] };

  expect(labels(layout)).toContain("reviewer");
});

test.each([
  ["coder", null, "coder"],
  ["bugs-reviewer", "review", "tab:review"],
  ["reviewer", "review", "tab:review"],
  ["reviewer", null, null],
  ["checker", null, null],
  ["coder", "nowhere", "coder"],
  ["architect", null, "architect"],
])("an agent in %s from a trigger of the tab %s writes into %s", (agentRole, tab, key) => {
  expect(seatInOrder(SHIPPED, agent("agent-1", agentRole, tab)).routes["agent-1"] ?? null).toBe(
    key,
  );
});

test("the triggers' tabs are each keyed once, in order, and the roles they queue lose theirs", () => {
  const keys = layOutStrip(SHIPPED, NO_SEATING, {}, []).map((tab) => [tab.key, tab.group]);

  expect(keys.filter(([, group]) => group === "trigger").map(([key]) => key)).toEqual([
    "tab:review",
    "tab:super-review",
    "tab:knowledge-review",
    "tab:overview",
  ]);
  expect(keys.map(([key]) => key)).not.toContain("reviewer");
  expect(keys.map(([key]) => key)).toContain("coder");
});

function task(taskRole: string | undefined, origin: string): TaskState {
  const spec = taskRole === undefined ? { prompt: "p" } : { prompt: "p", role: taskRole };
  return { id: "t1", origin, task: spec } as unknown as TaskState;
}

test.each([
  ["coder", "planner", "coder"],
  [undefined, "planner", "coder"],
  ["reviewer", "merge-pass", "tab:review"],
  ["coder", "merge-pass", "coder"],
  ["bugs-reviewer", "bugs-review", "tab:review"],
  ["checker", "startup-check", null],
])("a %s task from %s notes under %s", (taskRole, origin, key) => {
  expect(taskTabKey(task(taskRole, origin), SHIPPED)).toBe(key);
});

test("a task not listed notes under All only", () => {
  expect(taskTabKey(null, SHIPPED)).toBeNull();
});

test("a coder's entries go under coder, and an agent with no pinned tab's under its own", () => {
  const seating = seatInOrder(SHIPPED, agent("agent-1", "coder"), agent("agent-2", "checker"));

  expect(tabKey("agent-1", seating)).toBe("coder");
  expect(tabKey("agent-2", seating)).toBe("agent-2");
  expect(tabKey(null, seating)).toBeNull();
});

test("two bugs lenses at once are named bugs-reviewer and bugs-reviewer 2", () => {
  const seating = seatInOrder(
    SHIPPED,
    agent("agent-1", "bugs-reviewer", "review"),
    agent("agent-2", "bugs-reviewer", "review"),
    agent("agent-3", "tests-reviewer", "review"),
    agent("agent-4", "coder"),
  );

  expect(seating.names).toEqual({
    "agent-1": "bugs-reviewer",
    "agent-2": "bugs-reviewer 2",
    "agent-3": "tests-reviewer",
  });
});

test("once the first lens exits, the next takes the bare role and the first keeps its name", () => {
  const pinned = pinnedKeys(SHIPPED);
  const both = seatInOrder(
    SHIPPED,
    agent("agent-1", "bugs-reviewer", "review"),
    agent("agent-2", "bugs-reviewer", "review"),
  );

  const exited = unseatAgent(both, "agent-1", pinned);

  expect(exited.names).toEqual({ "agent-1": "bugs-reviewer", "agent-2": "bugs-reviewer" });
  expect(exited.agents.map((each) => each.agent_id)).toEqual(["agent-2"]);
  expect(exited.routes["agent-1"]).toBe("tab:review");
});

test("an agent starting again under its id is at work once, after the others", () => {
  const seating = seatInOrder(
    NO_LAYOUT,
    agent("agent-1", "checker"),
    agent("agent-2", "checker"),
    agent("agent-1", "checker"),
  );

  expect(seating.agents.map((each) => each.agent_id)).toEqual(["agent-2", "agent-1"]);
});

test("the seating of the agents running keeps the routes and names of earlier ones", () => {
  const pinned = pinnedKeys(SHIPPED);
  const earlier = seatInOrder(SHIPPED, agent("agent-1", "bugs-reviewer", "review"));

  const seating = seatAgents(
    [agent("agent-2", "coder"), agent("agent-3", "checker")],
    pinned,
    earlier,
  );

  expect(seating.routes).toEqual({ "agent-1": "tab:review", "agent-2": "coder" });
  expect(seating.names).toEqual({ "agent-1": "bugs-reviewer" });
});

test("agents of other roles open tabs of their own, numbered by role, closing as they exit", () => {
  const seating = seatInOrder(
    SHIPPED,
    agent("agent-1", "checker"),
    agent("agent-2", "checker"),
    agent("agent-3", "coder"),
  );

  expect(labels(SHIPPED, seating).slice(-3)).toEqual(["architect", "checker", "checker 2"]);
  const exited = unseatAgent(seating, "agent-2", pinnedKeys(SHIPPED));
  expect(labels(SHIPPED, exited).slice(-2)).toEqual(["architect", "checker"]);
});

test("a tab runs while its agents run, a conversational role's while its lane is busy", () => {
  const seating = seatInOrder(SHIPPED, agent("agent-1", "coder"), agent("agent-2", "planner"));

  const strip = layOutStrip(SHIPPED, seating, { planner: false, architect: true }, []);

  expect(strip.filter((tab) => tab.activity === "running").map((tab) => tab.name)).toEqual([
    "coder",
    "architect",
  ]);
});

test("a tab with output not yet seen is unread", () => {
  const seating = seatInOrder(SHIPPED, agent("agent-1", "coder"));

  const strip = layOutStrip(SHIPPED, seating, {}, ["coder", "tab:review"]);

  expect(strip.filter((tab) => tab.seen === "unread").map((tab) => tab.name)).toEqual([
    "coder",
    "review",
  ]);
});

test("tabs are grouped as roles', triggers' and temporary, each group starting after another", () => {
  const seating = seatInOrder(SHIPPED, agent("agent-1", "checker"));

  const strip = layOutStrip(SHIPPED, seating, {}, []);

  expect(strip.map((tab) => tab.group)).toEqual([
    "role",
    "role",
    "role",
    "role",
    "trigger",
    "trigger",
    "trigger",
    "trigger",
    "role",
    "temporary",
  ]);
  expect(strip.flatMap((tab, index) => (isGroupStart(strip, index) ? [tab.name] : []))).toEqual([
    "review",
    "architect",
    "checker",
  ]);
});

test("a tab's dots are worded only while it has some", () => {
  const seating = seatInOrder(SHIPPED, agent("agent-1", "coder"));
  const strip = layOutStrip(SHIPPED, seating, {}, ["coder", "tab:review"]);
  const worded = (name: string) => wordTabDots(strip.find((tab) => tab.name === name) ?? ALL_TAB);

  expect([worded("coder"), worded("review"), worded("planner")]).toEqual([
    "coder: at work, unread output",
    "review: unread output",
    null,
  ]);
});

const STRIP = layOutStrip(SHIPPED, NO_SEATING, {}, []);

test("the tab shown is the active one, or All once it's gone", () => {
  expect(findShownTab(STRIP, "coder").name).toBe("coder");
  expect(findShownTab(STRIP, "agent-9")).toBe(ALL_TAB);
});

test.each([
  [null, 1, "planner"],
  ["coder", 1, "tab:review"],
  ["architect", 1, null],
  [null, -1, "architect"],
  ["planner", -1, null],
  ["agent-9", 1, "planner"],
] as const)("from %s, cycling %i shows %s", (active, step, shown) => {
  expect(stepTab(STRIP, active, step)).toBe(shown);
});

test("jumping between conversations goes to the planner, the architect, then back", () => {
  const first = stepConversation(STRIP, "coder", null);
  const second = stepConversation(STRIP, first.active, first.before);
  const third = stepConversation(STRIP, second.active, second.before);

  expect([first.active, second.active, third.active]).toEqual(["planner", "architect", "coder"]);
});

test("jumping back from the conversations shows All once the tab before has closed", () => {
  expect(stepConversation(STRIP, "architect", "agent-9").active).toBeNull();
});

test("with the planner alone, jumping goes to it and back", () => {
  const strip = layOutStrip(NO_LAYOUT, NO_SEATING, {}, []);
  const first = stepConversation(strip, null, null);

  expect(first).toEqual({ active: "planner", before: null });
  expect(stepConversation(strip, first.active, first.before).active).toBeNull();
});

test("with no conversational role's tab, jumping stays on the tab shown", () => {
  expect(stepConversation([ALL_TAB], null, null)).toEqual({ active: null, before: null });
});

test("a trigger listing no roles queues none, and a conversational role with no lane works", () => {
  const layout = {
    triggers: [{ name: "check", label: "check", manual: false, tab: "checks" }],
    agents: [{ name: "scout", label: "Scout", conversational: true }],
  };

  const strip = layOutStrip(layout, NO_SEATING, {}, []);

  expect(strip.map((tab) => tab.name)).toEqual([
    "All",
    "planner",
    "experimenter",
    "coder",
    "reviewer",
    "checks",
    "scout",
  ]);
  expect([strip.at(-1)?.key, strip.at(-1)?.lane]).toEqual(["scout", "work"]);
});

test("unread tabs gain those of new output but All's, the one shown and those already in", () => {
  const unread = ["coder"];

  expect(
    markUnread(unread, ["coder", null, "planner", "tab:review", "tab:review"], "planner"),
  ).toEqual(["coder", "tab:review"]);
  expect(markUnread(unread, [null, "coder"], null)).toBe(unread);
});

function filed(tab: string | null, turn: string | null = null, scope: Scope = "all") {
  return { tab, turn, scope };
}

test("a tab shows its own entries, All every one, leaving out thinking while it's hidden", () => {
  const entries = [filed("coder"), filed("planner"), filed("coder", "t1"), filed(null)];

  expect(filterTabEntries(entries, null, "shown")).toBe(entries);
  expect(filterTabEntries(entries, "coder", "shown")).toEqual([
    filed("coder"),
    filed("coder", "t1"),
  ]);
  expect(filterTabEntries(entries, "coder", "hidden")).toEqual([filed("coder")]);
  expect(filterTabEntries(entries, null, "hidden")).toHaveLength(3);
});

test("an entry confined to its tab shows under that tab alone, never under All", () => {
  const confined = filed("planner", null, "tab");
  const entries = [confined, filed("planner"), filed("coder")];

  expect(filterTabEntries(entries, null, "shown")).toEqual([filed("planner"), filed("coder")]);
  expect(filterTabEntries(entries, "planner", "shown")).toEqual([confined, filed("planner")]);
});
