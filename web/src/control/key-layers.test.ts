import type { LinkState } from "../link/state";
import { type AppState, INITIAL_STATE, reduce } from "../state/app";
import { NOWHERE } from "../state/place";
import { openReports, REPORTS_CLOSED } from "../state/reports";
import { openTaskEditor } from "../state/taskEditor";
import { PICKER_OPENED } from "../testing/picker";
import { confirmDeleteBatch } from "../view/confirm";
import type { Binding } from "./bindings";
import { type KeyControllers, listKeyLayers } from "./key-layers";
import { TaskListControl } from "./task-keys";

const URL = "wss://cp/";

const VIEWING: AppState = {
  ...INITIAL_STATE,
  link: { kind: "connected", url: URL },
  serverVersion: "1.0",
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

const PICKING_SESSIONS: AppState = {
  ...VIEWING,
  sessions: {
    kind: "open",
    workspace: "w1",
    startup: false,
    highlighted: 0,
    note: null,
    box: { kind: "list" },
  },
};

function marker(name: string) {
  return { keys: (): readonly Binding[] => [{ key: name, run: () => {} }] };
}

const CONTROLLERS: KeyControllers = {
  workspaces: marker("workspaces"),
  sessions: marker("sessions"),
  browsing: marker("browsing"),
  detail: marker("detail"),
  prompt: { ...marker("prompt"), offerKeys: () => [{ key: "offer", run: () => {} }] },
  tasks: marker("tasks"),
  agents: marker("agents"),
  editor: marker("editor"),
  run: { ...marker("run"), confirmKeys: () => [{ key: "confirm", run: () => {} }] },
  spending: { ...marker("spending"), openKeys: () => [{ key: "breakdown", run: () => {} }] },
  settings: { ...marker("settings"), openKeys: () => [{ key: "picker", run: () => {} }] },
  triggers: marker("triggers"),
  approvals: marker("approvals"),
  halt: marker("halt"),
  takeover: marker("takeover"),
  reports: { ...marker("reports"), openKeys: () => [{ key: "shelf", run: () => {} }] },
  shortcuts: marker("shortcuts"),
  flow: marker("flow"),
  navRail: marker("navRail"),
};

function keysIn(state: AppState): string[][] {
  return listKeyLayers(state, () => {}, CONTROLLERS).map((layer) => layer.map(({ key }) => key));
}

const APP = ["alt+w", "ctrl+p", "ctrl+b", "?"];

const TABS = ["tab", "shift+tab", "alt+t", "t"];

const HELD: Pick<AppState, "held" | "heldPlace"> = {
  held: [
    {
      type: "tool_call_held",
      call: 1,
      agent_id: "a1",
      role: "coder",
      server: "github",
      tool: "github__create_issue",
      arguments: {},
    },
  ],
  heldPlace: { key: "tool_call 1", show: "card and modal" },
};

const CONFIRM = confirmDeleteBatch("bug-sweep");

const SHORTCUTS = { kind: "open", filter: "" } as const;

test("with nothing covering the page, the detail pane's and the lists' keys come before the conversation's, and the app's last", () => {
  expect(keysIn(VIEWING)).toEqual([
    ["detail"],
    ["tasks"],
    ["agents"],
    ["browsing"],
    ["prompt"],
    ["flow"],
    TABS,
    ["spending"],
    ["run"],
    ["triggers"],
    ["settings"],
    ["reports"],
    ["navRail"],
    APP,
  ]);
});

function pageKeysIn(state: AppState): string[] {
  return keysIn(state).flat();
}

test.each<[string, AppState]>([
  ["the conversation shown", VIEWING],
  ["the detail pane open", { ...VIEWING, detail: { kind: "open", note: null } }],
  ["Flow shown", { ...VIEWING, flow: { ...VIEWING.flow, view: "flow" } }],
])("with %s, the page binds none of h, j, k and l to move between panes", (_, state) => {
  expect(pageKeysIn(state).filter((key) => ["h", "j", "k", "l"].includes(key))).toEqual([]);
});

test.each<[string, AppState]>([
  [
    "a held task list",
    { ...VIEWING, taskList: { ...VIEWING.taskList, following: "picked", highlighted: "7" } },
  ],
  ["a highlighted agent", { ...VIEWING, agentsPane: { ...VIEWING.agentsPane, highlighted: "a1" } }],
  ["the detail pane open", { ...VIEWING, detail: { kind: "open", note: null } }],
])("with %s, the tabs' keys and u stay bound", (_, state) => {
  expect(keysIn(state)[6]).toEqual(TABS);
  expect(keysIn(state)[7]).toEqual(["spending"]);
});

test("showing Flow, its keys come first, then the sidebar's, and the conversation's tabs aren't bound", () => {
  const state: AppState = { ...VIEWING, flow: { ...VIEWING.flow, view: "flow" } };

  expect(keysIn(state)).toEqual([
    ["flow"],
    ["tasks"],
    ["agents"],
    ["spending"],
    ["run"],
    ["triggers"],
    ["settings"],
    ["reports"],
    ["navRail"],
    APP,
  ]);
});

test("with the session picker open, only its keys and the app's are bound", () => {
  expect(keysIn(PICKING_SESSIONS)).toEqual([["sessions"], APP]);
});

const PICKER = PICKER_OPENED;

test.each<[string, AppState]>([
  ["viewing a session", { ...VIEWING, picker: PICKER }],
  ["on a workspace", { ...VIEWING, place: { ...NOWHERE, workspace: "w1" }, picker: PICKER }],
  ["nowhere", { ...VIEWING, place: NOWHERE, picker: PICKER }],
])("with the workspace picker open %s, only its keys and the app's are bound", (_, state) => {
  expect(keysIn(state)).toEqual([["workspaces"], APP]);
});

test.each<[string, AppState, string[][]]>([
  [
    "on a workspace with no session viewed, the session's keys, the breakdown's and the settings'",
    { ...VIEWING, place: { ...NOWHERE, workspace: "w1" } },
    [TABS, ["run"], ["triggers"], ["navRail"], APP],
  ],
  [
    "on no workspace, the session's keys, the tabs', the breakdown's and the settings'",
    { ...VIEWING, place: NOWHERE },
    [["run"], ["triggers"], ["navRail"], APP],
  ],
  [
    "on a workspace before the welcome, the session's keys, the tabs', the breakdown's and the settings'",
    { ...VIEWING, serverVersion: null, place: { ...NOWHERE, workspace: "w1" } },
    [["run"], ["triggers"], ["navRail"], APP],
  ],
  [
    "viewing a session before the welcome, the tabs'",
    { ...VIEWING, serverVersion: null },
    [
      ["detail"],
      ["tasks"],
      ["agents"],
      ["browsing"],
      ["prompt"],
      ["flow"],
      ["spending"],
      ["run"],
      ["triggers"],
      ["settings"],
      ["reports"],
      ["navRail"],
      APP,
    ],
  ],
])("%s are not bound", (_, state, layers) => {
  expect(keysIn(state)).toEqual(layers);
});

test.each<[string, AppState]>([
  ["off the live page", { ...VIEWING, page: "disconnected" }],
  ["while asking whether to keep trying", { ...VIEWING, asking: "lost" }],
  [
    "while a link that ended says so",
    { ...VIEWING, link: { kind: "ended", url: URL, reason: "" } satisfies LinkState },
  ],
  ["with the session picker open off the live page", { ...PICKING_SESSIONS, page: "disconnected" }],
])("no keys are bound %s", (_, state) => {
  expect(keysIn(state)).toEqual([]);
});

test.each<[string, string, Partial<AppState>]>([
  ["the why modal shows", "tasks", { why: { id: "40", task: { prompt: "go" } } }],
  ["the breakdown of usage by role shows", "breakdown", { spending: "open" }],
  ["the shortcut sheet shows", "shortcuts", { shortcuts: SHORTCUTS }],
  [
    "the shortcut sheet shows over a picker",
    "shortcuts",
    { ...PICKING_SESSIONS, shortcuts: SHORTCUTS },
  ],
  [
    "a settings picker is open",
    "picker",
    { settingsPicker: { kind: "open", picker: "model", role: "planner", highlighted: 0 } },
  ],
  ["the task editor is open", "editor", { editor: openTaskEditor(1, null, null, null) }],
  ["a confirmation shows", "confirm", { confirm: CONFIRM }],
  [
    "a request held for approval is asked about over a confirm",
    "approvals",
    { ...HELD, confirm: CONFIRM },
  ],
  [
    "a held request is asked about over the offer of the repository",
    "approvals",
    { ...HELD, takeover: "asking" },
  ],
  ["the reports are open", "shelf", { reports: openReports(REPORTS_CLOSED) }],
  [
    "the storage halt's modal shows over a held request",
    "halt",
    { ...HELD, halt: { kind: "halted", explanation: "Disk full.", modal: "open" } },
  ],
  [
    "the offer of the repository shows over a confirm",
    "takeover",
    { confirm: CONFIRM, takeover: "asking" },
  ],
  [
    "the offer to make the session viewed active shows",
    "offer",
    { activation: { session: "s1", title: "", message: "", choices: ["Just look"] } },
  ],
])("while %s, only the %s keys are bound", (_, bound, shown) => {
  expect(keysIn({ ...VIEWING, ...shown })).toEqual([[bound]]);
});

test.each<[string, AppState]>([
  ["the workspace picker", { ...VIEWING, picker: PICKER_OPENED }],
  ["the sessions list", PICKING_SESSIONS],
  ["the reports", { ...VIEWING, reports: openReports(REPORTS_CLOSED) }],
])("a confirmation over %s takes the keys from it", (_case, state) => {
  expect(keysIn({ ...state, confirm: CONFIRM })).toEqual([["confirm"]]);
});

test("while a held request's card shows alone, its keys come first and the page's still work", () => {
  const heldPlace = { key: "tool_call 1", show: "card" } as const;

  expect(keysIn({ ...VIEWING, ...HELD, heldPlace })).toEqual([["approvals"], ...keysIn(VIEWING)]);
});

test("once the storage halt's modal is closed, its keys give way", () => {
  const halt = { kind: "halted", explanation: "Disk full.", modal: "closed" } as const;
  expect(keysIn({ ...VIEWING, halt })).toEqual(keysIn(VIEWING));
});

test("the nav's toggle is bound on the page, but not under a picker or a modal", () => {
  const bound = (state: AppState) => keysIn(state).some((layer) => layer.includes("navRail"));

  expect(bound(VIEWING)).toBe(true);
  expect(bound({ ...INITIAL_STATE, link: VIEWING.link })).toBe(true);
  expect(bound(PICKING_SESSIONS)).toBe(false);
  expect(bound({ ...VIEWING, picker: PICKER_OPENED })).toBe(false);
  expect(bound({ ...VIEWING, shortcuts: { kind: "open", filter: "" } })).toBe(false);
});

const CONVERSATION_KEYS = ["enter", "j", "k", "esc"];

function routeTaskKeys(state: AppState): { readonly ran: string[]; readonly sent: number } {
  const ran: string[] = [];
  const sent: unknown[] = [];
  const tasks = new TaskListControl({
    desk: { send: (command) => sent.push(command) > 0 },
    dispatch: (event) => ran.push(`tasks ${event.kind}`),
    clipboard: { writeText: async () => {} },
    read: () => state,
  });
  const browsing = {
    keys: (): readonly Binding[] =>
      CONVERSATION_KEYS.map((key) => ({ key, run: () => ran.push(`browsing ${key}`) })),
  };
  const layers = listKeyLayers(state, () => {}, { ...CONTROLLERS, tasks, browsing });
  for (const key of [...CONVERSATION_KEYS, "x", "a"]) {
    layers
      .flat()
      .find((binding) => binding.key === key)
      ?.run();
  }
  return { ran, sent: sent.length };
}

test("a list held by a scroll leaves enter, j, k and esc to the conversation, and x and a to nothing", () => {
  const running: AppState = {
    ...VIEWING,
    conversation: {
      ...VIEWING.conversation,
      tasks: [{ id: "7", status: "running", task: { prompt: "Run it" } }],
    },
    taskList: { ...VIEWING.taskList, highlighted: "7" },
  };
  const held = reduce(running, { kind: "taskListHeld" });

  expect(held.taskList.following).toBe("held");
  expect(routeTaskKeys(held)).toEqual({
    ran: CONVERSATION_KEYS.map((key) => `browsing ${key}`),
    sent: 0,
  });
});
