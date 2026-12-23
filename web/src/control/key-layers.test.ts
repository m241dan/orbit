import type { LinkState } from "../link/state";
import { type AppState, INITIAL_STATE, PICKER_OPENED } from "../state/app";
import { NOWHERE } from "../state/place";
import { openTaskEditor } from "../state/taskEditor";
import type { Binding } from "./bindings";
import { type KeyControllers, listKeyLayers } from "./key-layers";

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

const MODAL_PLACED = { key: "tool_call 1", show: "card and modal" } as const;

test("with no picker open, the detail pane's keys come first and the app's last", () => {
  expect(keysIn(VIEWING)).toEqual([
    ["detail"],
    ["browsing"],
    ["tasks"],
    ["agents"],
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
  ["the conversation selected", { ...VIEWING, selected: "conversation" }],
  [
    "the conversation selected beside the open detail pane",
    { ...VIEWING, selected: "conversation", detail: { kind: "open", focus: "left", note: null } },
  ],
  ["Flow selected", { ...VIEWING, selected: "flow", flow: { ...VIEWING.flow, view: "flow" } }],
  ["the task list selected", { ...VIEWING, selected: "tasks" }],
])("with %s, the page binds none of h, j, k and l to move between panes", (_, state) => {
  expect(pageKeysIn(state).filter((key) => ["h", "j", "k", "l"].includes(key))).toEqual([]);
});

const ACTIVE_TASKS: AppState = {
  ...VIEWING,
  selected: "tasks",
  taskList: { ...VIEWING.taskList, focus: "active" },
};

const ACTIVE_CONVERSATION: AppState = {
  ...VIEWING,
  selected: "conversation",
  browsing: { ...VIEWING.browsing, focus: "active" },
};

test.each<[string, AppState, string[]]>([
  ["the task list", ACTIVE_TASKS, ["alt+t"]],
  [
    "the agents pane",
    { ...VIEWING, selected: "agents", agentsPane: { ...VIEWING.agentsPane, focus: "active" } },
    ["alt+t"],
  ],
  ["the conversation", ACTIVE_CONVERSATION, ["alt+t", "t"]],
])(
  "with %s active, only alt+t of the tabs' keys, t in the conversation, is bound, and not u",
  (_, state, tabs) => {
    expect(keysIn(state)).toEqual([
      ["detail"],
      ["browsing"],
      ["tasks"],
      ["agents"],
      ["prompt"],
      ["flow"],
      tabs,
      ["run"],
      ["triggers"],
      ["settings"],
      ["reports"],
      ["navRail"],
      APP,
    ]);
  },
);

test("with the detail pane active, only alt+t of the tabs' keys is bound", () => {
  const state: AppState = {
    ...VIEWING,
    selected: "detail",
    detail: { kind: "open", focus: "active", note: null },
  };
  expect(keysIn(state)[6]).toEqual(["alt+t"]);
  expect(keysIn(state)).toHaveLength(13);
});

test("showing Flow, its keys come first, then the sidebar's, and the conversation's tabs aren't bound", () => {
  const state: AppState = { ...VIEWING, selected: "flow", flow: { ...VIEWING.flow, view: "flow" } };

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
      ["browsing"],
      ["tasks"],
      ["agents"],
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

test("while the why modal shows, only the task list's keys for it are bound", () => {
  const why = { ...VIEWING, why: { id: "40", task: { prompt: "go" } } };
  expect(keysIn(why)).toEqual([["tasks"]]);
});

test("while the breakdown of usage by role shows, only its keys are bound", () => {
  expect(keysIn({ ...VIEWING, spending: "open" })).toEqual([["breakdown"]]);
});

test("while the shortcut sheet shows, only its keys are bound", () => {
  expect(keysIn({ ...VIEWING, shortcuts: { kind: "open", filter: "" } })).toEqual([["shortcuts"]]);
});

test("while the shortcut sheet shows over a picker, only its keys are bound", () => {
  expect(keysIn({ ...PICKING_SESSIONS, shortcuts: { kind: "open", filter: "" } })).toEqual([
    ["shortcuts"],
  ]);
});

test("while a settings picker is open, only its keys are bound", () => {
  const settingsPicker = {
    kind: "open",
    picker: "model",
    role: "planner",
    highlighted: 0,
  } as const;
  expect(keysIn({ ...VIEWING, settingsPicker })).toEqual([["picker"]]);
});

test("while the task editor is open, only its keys are bound", () => {
  const editor = openTaskEditor(1, null, null, null);
  expect(keysIn({ ...VIEWING, editor })).toEqual([["editor"]]);
});

test("while a confirmation shows, only its keys are bound", () => {
  const confirm = {
    title: "Reset?",
    message: "",
    yes: "reset",
    command: { type: "release_hold" as const },
  };
  expect(keysIn({ ...VIEWING, confirm })).toEqual([["confirm"]]);
});

test("while a request held for approval is asked about, only its keys are bound, over a confirm", () => {
  const confirm = {
    title: "Reset?",
    message: "",
    yes: "reset",
    command: { type: "release_hold" as const },
  };
  const held = [
    { type: "tool_call_held" as const, call: 1, agent_id: "a1", role: "coder", server: "github" },
  ].map((each) => ({ ...each, tool: "github__create_issue", arguments: {} }));
  const heldPlace = MODAL_PLACED;
  expect(keysIn({ ...VIEWING, confirm, held, heldPlace })).toEqual([["approvals"]]);
});

test("while a held request's card shows alone, its keys come first and the page's still work", () => {
  const held = [
    {
      type: "tool_call_held" as const,
      call: 1,
      agent_id: "a1",
      role: "coder",
      server: "github",
      tool: "github__create_issue",
      arguments: {},
    },
  ];
  const heldPlace = { key: "tool_call 1", show: "card" } as const;

  expect(keysIn({ ...VIEWING, held, heldPlace })).toEqual([["approvals"], ...keysIn(VIEWING)]);
});

test("while the reports are open, only their keys are bound", () => {
  const reports = { kind: "open", reports: [], highlighted: null, box: { kind: "list" } } as const;
  expect(keysIn({ ...VIEWING, reports })).toEqual([["shelf"]]);
});

test("while the storage halt's modal shows, only its keys are bound, over a held request", () => {
  const held = [
    { type: "tool_call_held" as const, call: 1, agent_id: "a1", role: "coder", server: "github" },
  ].map((each) => ({ ...each, tool: "github__create_issue", arguments: {} }));
  const heldPlace = MODAL_PLACED;
  const halt = { kind: "halted", explanation: "Disk full.", modal: "open" } as const;
  expect(keysIn({ ...VIEWING, held, heldPlace, halt })).toEqual([["halt"]]);
});

test("once the storage halt's modal is closed, its keys give way", () => {
  const halt = { kind: "halted", explanation: "Disk full.", modal: "closed" } as const;
  expect(keysIn({ ...VIEWING, halt })).toEqual(keysIn(VIEWING));
});

test("while the offer of the repository shows, only its keys are bound, over a confirm", () => {
  const confirm = {
    title: "Reset?",
    message: "",
    yes: "reset",
    command: { type: "release_hold" as const },
  };
  expect(keysIn({ ...VIEWING, confirm, takeover: "asking" })).toEqual([["takeover"]]);
});

test("while a held request is asked about, the offer of the repository's keys give way", () => {
  const held = [
    { type: "tool_call_held" as const, call: 1, agent_id: "a1", role: "coder", server: "github" },
  ].map((each) => ({ ...each, tool: "github__create_issue", arguments: {} }));
  const heldPlace = MODAL_PLACED;
  expect(keysIn({ ...VIEWING, held, heldPlace, takeover: "asking" })).toEqual([["approvals"]]);
});

test("while the offer to make the session viewed active shows, only its keys are bound", () => {
  const activation = { session: "s1", title: "", message: "", choices: ["Just look"] };
  expect(keysIn({ ...VIEWING, activation })).toEqual([["offer"]]);
});

test("the nav's toggle is bound on the page, but not under a picker or a modal", () => {
  const bound = (state: AppState) => keysIn(state).some((layer) => layer.includes("navRail"));

  expect(bound(VIEWING)).toBe(true);
  expect(bound({ ...INITIAL_STATE, link: VIEWING.link })).toBe(true);
  expect(bound(PICKING_SESSIONS)).toBe(false);
  expect(bound({ ...VIEWING, picker: PICKER_OPENED })).toBe(false);
  expect(bound({ ...VIEWING, shortcuts: { kind: "open", filter: "" } })).toBe(false);
});
