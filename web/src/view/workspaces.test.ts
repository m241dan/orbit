import type { Activity, AgentRef, SessionSummary, WorkspaceCloning } from "../protocol";
import {
  addCommand,
  cloneLabel,
  conversationTitle,
  decideRemoval,
  dropClone,
  findAddedWorkspace,
  findRowKey,
  followClone,
  isUrl,
  joinPath,
  type Listed,
  listRemoveChoices,
  listWorkspaceRows,
  ordinal,
  readTyped,
  removeTitle,
  simplifyPath,
  withState,
  workspaceLabel,
} from "./workspaces";

const TODAY: SessionSummary = { id: "s1", name: "today", active: true, state: "running" };

function listed(extra: Partial<Listed> = {}): Listed {
  return { id: "w1", label: "orbit", path: "/src/orbit", readOnly: false, sessions: [], ...extra };
}

function agent(role: string, workspace = "w1"): AgentRef {
  return { agent_id: `${role}-${workspace}`, role, session: "s1", task_id: "t", workspace };
}

test("a workspace's row says its label, path, active session, agents, wait and read-only", () => {
  const waiting: Activity[] = [{ kind: "waiting_for_coder", position: 2 }];
  const entry = listed({
    readOnly: true,
    sessions: [
      { id: "s0", name: "old" },
      { ...TODAY, activity: waiting },
    ],
  });

  expect(workspaceLabel(entry, [agent("coder"), agent("coder"), agent("coder", "w2")])).toBe(
    "orbit · /src/orbit · today, running · 2 coders · waiting: 2nd · read-only",
  );
});

test("a workspace without a path or an active session says its label alone", () => {
  expect(workspaceLabel(listed({ path: null, sessions: [{ id: "s0", name: "old" }] }))).toBe(
    "orbit",
  );
});

test("an active session with no state given counts as idle", () => {
  expect(workspaceLabel(listed({ sessions: [{ id: "s1", name: "today", active: true }] }))).toBe(
    "orbit · /src/orbit · today, idle",
  );
});

test("the agents are counted by role, the built-in ones first", () => {
  const roles = ["tests-reviewer", "reviewer", "coder", "planner", "coder"];

  expect(
    workspaceLabel(
      listed({ path: null }),
      roles.map((role) => agent(role)),
    ),
  ).toBe("orbit · 2 coders · 1 reviewer · 1 planner · 1 tests reviewer");
  expect(workspaceLabel(listed({ path: null }), [])).toBe("orbit");
});

test.each<[Activity[], string]>([
  [[], "orbit · today, running"],
  [[{ kind: "task_run" }], "orbit · today, running"],
  [[{ kind: "waiting_for_coder", position: 1 }], "orbit · today, running · waiting: next"],
  [[{ kind: "waiting_for_coder" }], "orbit · today, running · waiting"],
  [
    [{ kind: "waiting_for_memory" }, { kind: "waiting_for_checks", position: 3 }],
    "orbit · today, running · waiting: 3rd",
  ],
  [[{ kind: "waiting_for_memory" }], "orbit · today, running · waiting: memory"],
  [[{ kind: "waiting_for_memory", pod_places: 1 }], "orbit · today, running · waiting: pod place"],
])("the activity %j waits as %s", (activity, label) => {
  expect(workspaceLabel(listed({ path: null, sessions: [{ ...TODAY, activity }] }))).toBe(label);
});

test.each([
  [1, "1st"],
  [2, "2nd"],
  [3, "3rd"],
  [4, "4th"],
  [11, "11th"],
  [12, "12th"],
  [13, "13th"],
  [21, "21st"],
  [112, "112th"],
])("%i is the ordinal %s", (number, words) => {
  expect(ordinal(number)).toBe(words);
});

test("a session's state changes as the change about it says, others staying", () => {
  const changed = {
    type: "session_state_changed" as const,
    session: "s1",
    active: false,
    state: "idle" as const,
    viewers: 2,
  };
  const other = { id: "s2", name: "other" };

  expect(withState(TODAY, changed)).toEqual({
    ...TODAY,
    active: false,
    state: "idle",
    viewers: 2,
    activity: [],
    paused_until: null,
    paused_for: null,
    paused_runtime: null,
  });
  expect(withState(other, changed)).toBe(other);
});

test("the conversation's title ends in the session's name, cut to 30 characters", () => {
  const long = "a".repeat(40);

  expect(conversationTitle("today")).toBe("Conversation — today");
  expect(conversationTitle(long)).toBe(`Conversation — ${"a".repeat(29)}…`);
  expect(conversationTitle("a".repeat(30))).toBe(`Conversation — ${"a".repeat(30)}`);
  expect(conversationTitle("")).toBe("Conversation");
});

test("a session viewed read-only says so after its name", () => {
  expect(conversationTitle("old", true)).toBe("Conversation — old · read-only");
  expect(conversationTitle("", true)).toBe("Conversation");
});

test("the conversation's title names the tab shown, marks hidden thinking, then the session", () => {
  expect(conversationTitle("auth rework", false, "coder", "hidden")).toBe(
    "Conversation · coder · thinking hidden — auth rework",
  );
  expect(conversationTitle("old", true, "planner")).toBe(
    "Conversation · planner — old · read-only",
  );
  expect(conversationTitle("", false, null, "hidden")).toBe("Conversation · thinking hidden");
});

const CLONE: WorkspaceCloning = {
  type: "workspace_cloning",
  url: "https://github.com/o/proj.git",
  name: "proj",
  phase: "Receiving objects",
  percent: 42,
};

test("the picker lists the workspaces, then the clones, then starting a batch, then adding a path or URL", () => {
  expect(listWorkspaceRows(["w1"], [CLONE])).toEqual([
    { kind: "workspace", workspace: "w1" },
    { kind: "cloning", cloning: CLONE },
    { kind: "start" },
    { kind: "add" },
  ]);
});

test("the batches come after the clones and before adding a path or URL, keyed by name", () => {
  const sweep = { name: "sweep", state: "running" as const, repos: [], spec: { name: "sweep" } };

  expect(listWorkspaceRows(["w1"], [CLONE], [sweep])).toEqual([
    { kind: "workspace", workspace: "w1" },
    { kind: "cloning", cloning: CLONE },
    { kind: "batch", batch: sweep },
    { kind: "start" },
    { kind: "add" },
  ]);
});

test("each row's key is its workspace's id, its clone's URL, its batch's name or its kind", () => {
  const sweep = { name: "sweep", state: "running" as const, repos: [], spec: { name: "sweep" } };

  expect(listWorkspaceRows([{ id: "w1" }], [CLONE], [sweep]).map(findRowKey)).toEqual([
    "w1",
    "cloning https://github.com/o/proj.git",
    "batch sweep",
    "start",
    "add",
  ]);
});

test("a clone's row says its name and how far it's got, or its phase, or its URL without a name", () => {
  expect(cloneLabel(CLONE)).toBe("Cloning proj… 42%");
  expect(cloneLabel({ ...CLONE, percent: null })).toBe("Cloning proj… Receiving objects");
  expect(cloneLabel({ ...CLONE, name: null })).toBe("Cloning https://github.com/o/proj.git… 42%");
});

test("a clone's progress replaces its URL's, comes after the others when new, and goes once served", () => {
  const other = { ...CLONE, url: "git@h:o/z.git", name: "z" };
  const later = { ...CLONE, percent: 80 };

  expect(followClone([CLONE, other], later)).toEqual([later, other]);
  expect(followClone([other], CLONE)).toEqual([other, CLONE]);
  expect(followClone([CLONE, other], { ...CLONE, workspace: "w7" })).toEqual([other]);
  expect(dropClone([CLONE, other], CLONE.url)).toEqual([other]);
});

test.each([
  ["https://github.com/x/y", true],
  ["ssh://git@h/o/z.git", true],
  ["file:///srv/repo", true],
  ["git@github.com:o/proj.git", true],
  ["/srv/projects/app", false],
  ["ftp://x", false],
  ["https://has space", false],
])("%s looks like a URL: %s", (text, url) => {
  expect(isUrl(text)).toBe(url);
});

test("what's typed adds by its URL if it's one, else by its path", () => {
  expect(readTyped("git@h:o/z.git")).toEqual({ kind: "url", url: "git@h:o/z.git" });
  expect(readTyped("/srv/app")).toEqual({ kind: "path", path: "/srv/app" });
  expect(addCommand({ kind: "url", url: "git@h:o/z.git" })).toEqual({
    type: "add_workspace",
    url: "git@h:o/z.git",
    path: null,
  });
  expect(addCommand({ kind: "path", path: "/srv/app" })).toEqual({
    type: "add_workspace",
    path: "/srv/app",
    url: null,
  });
});

test.each([
  ["/srv", "app", "/srv/app"],
  ["/", "srv", "/srv"],
  ["/srv", "/data/app", "/data/app"],
])("%s joined to %s is %s", (base, name, joined) => {
  expect(joinPath(base, name)).toBe(joined);
});

test.each([
  ["/srv/./a//b/../c", "/srv/a/c"],
  ["/..", "/"],
  ["/", "/"],
  ["a/../..", ".."],
  ["../../a", "../../a"],
  ["a/..", "."],
])("%s normalised is %s", (path, normal) => {
  expect(simplifyPath(path)).toBe(normal);
});

test("the workspace an added path added is the deepest holding it, compared by components", () => {
  const repo = { id: "w1", path: "/src/repoA" };
  const sub = { id: "w2", path: "/src/repoA/sub" };
  const none = { id: "w3", path: null };
  const workspaces = [none, repo, sub];

  expect(findAddedWorkspace(workspaces, "/src/repoA/./x/..")).toBe(repo);
  expect(findAddedWorkspace(workspaces, "/src/repoA/sub/deep")).toBe(sub);
  expect(findAddedWorkspace(workspaces, "/src/repoAB")).toBeNull();
  expect(findAddedWorkspace([], "/src/repoA")).toBeNull();
  expect(findAddedWorkspace([{ id: "w4", path: "rel" }], "rel/x")?.id).toBe("w4");
});

const APP = { id: "w3", label: "app", path: "/srv/app", managed: false };
const MANAGED = { id: "w4", label: "y", path: "/var/orbit/clones/y", managed: true };

test("removing asks whether to stop serving the workspace, by its label", () => {
  expect(removeTitle(APP)).toBe("Stop serving app");
});

test("removing offers keeping its sessions, deleting them too, or cancelling", () => {
  expect(listRemoveChoices(APP)).toEqual([
    "Keep its sessions",
    "Delete its sessions too",
    "Cancel",
  ]);
});

test("removing a clone orbit made names the directory deleting its sessions deletes", () => {
  expect(listRemoveChoices(MANAGED)[1]).toBe(
    "Delete its sessions too, and its clone directory /var/orbit/clones/y",
  );
});

test.each([
  ["Keep its sessions", APP, { type: "remove_workspace", workspace: "w3", purge: false }],
  ["Delete its sessions too", APP, { type: "remove_workspace", workspace: "w3", purge: true }],
  [
    "Delete its sessions too, and its clone directory /var/orbit/clones/y",
    MANAGED,
    { type: "remove_workspace", workspace: "w4", purge: true },
  ],
  ["Cancel", APP, null],
  ["Delete its sessions too", MANAGED, null],
])("choosing %s removes as it says", (choice, entry, removal) => {
  expect(decideRemoval(entry, choice)).toEqual(removal);
});
