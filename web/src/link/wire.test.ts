import { decodeEvent, EventUnreadable, encode } from "./wire";

test("an event envelope is read", () => {
  const envelope = { seq: 3, payload: { type: "notice", text: "hi" }, session: null };

  expect(decodeEvent(JSON.stringify(envelope))).toEqual(envelope);
});

test("an event of a type this app doesn't know is skipped", () => {
  expect(decodeEvent('{"payload": {"type": "from_the_future"}}')).toBeNull();
});

test.each([
  ["{nope", /^Not JSON: /],
  ["[1]", /^Not a JSON object$/],
  ["null", /^Not a JSON object$/],
  ['{"seq": 1}', /^The envelope has no payload object$/],
  ['{"seq": 1, "payload": {"type": 4}}', /^The payload has no type$/],
  ['{"seq": "1", "payload": {"type": "notice"}}', /^The envelope has no whole-number seq$/],
])("the frame %s can't be read", (text, message) => {
  expect(() => decodeEvent(text)).toThrow(EventUnreadable);
  expect(() => decodeEvent(text)).toThrow(message);
});

const WORKSPACE = { id: "w1", label: "mine", path: "/src/mine", sessions: [] };
const SESSION = { id: "s1", name: "today", active: true, state: "idle", activity: [] };

function makeCatalog(session: unknown): object {
  return { type: "catalog", workspaces: [{ ...WORKSPACE, sessions: [session] }] };
}

function frame(payload: object, extra: object = {}): string {
  return JSON.stringify({ seq: 2, payload, ...extra });
}

test.each([
  { type: "welcome", command_id: "h1", server_version: "1.0" },
  {
    type: "catalog",
    workspaces: [
      WORKSPACE,
      { id: "w2", label: "theirs", path: null, read_only: true, managed: false, sessions: [] },
      { id: "w3", label: "elsewhere", sessions: [SESSION] },
    ],
  },
  { type: "snapshot", session: { id: "s1", name: "s1" } },
  { type: "agents_changed", agents: [{ agent_id: "a1", role: "coder", workspace: "w1" }] },
  { type: "session_state_changed", session: "s1", state: "idle", active: true, viewers: 1 },
  {
    type: "session_state_changed",
    session: "s1",
    state: "running",
    activity: [
      { kind: "waiting_for_coder", position: 2 },
      { kind: "task_run", position: null },
    ],
  },
  { type: "command_accepted", command_id: "c1" },
  { type: "command_refused", command_id: "c1", code: "unknown", message: "no" },
  { type: "habitat_changed", workspace_id: "w1", state: "proven", source: "repository" },
  { type: "habitat_progress", workspace_id: "w1", phase: "build", line: "STEP 1/4" },
  {
    type: "pair_changed",
    pair_id: "p1",
    state: "working",
    provider_task: "t1",
    provider_workspace: "w1",
    consumer_task: "t7",
    consumer_workspace: "w2",
  },
  { type: "contract_changed", pair_id: "p1", version: 2, diff: "-a\n+b\n" },
  {
    type: "peer_message_sent",
    id: "m1",
    pair_id: "p1",
    from_task: "t1",
    from_workspace: "w1",
    to_task: "t7",
    to_workspace: "w2",
    kind: "mail",
    text: "hi",
  },
  {
    type: "scenario_changed",
    scenario_id: 1,
    title: "A late login is refused",
    sentence: "Given an expired token, when a user logs in, then the login is refused.",
    author: "scenario-writer",
    approval: "approved",
    status: "failing",
    needs: ["3"],
  },
])("a well-formed $type payload is read", (payload) => {
  expect(decodeEvent(frame(payload))?.payload).toEqual(payload);
});

test.each([null, "w1"])("an envelope with the workspace %s is read", (workspace) => {
  expect(decodeEvent(frame({ type: "notice", text: "hi" }, { workspace }))?.workspace).toBe(
    workspace,
  );
});

test.each([
  [{ type: "notice" }, { workspace: 4 }, "The envelope's workspace isn't a string"],
  [{ type: "welcome", command_id: "h1" }, {}, "The welcome has no string server_version"],
  [{ type: "catalog", workspaces: null }, {}, "The catalog's workspaces aren't a list"],
  [{ type: "catalog", workspaces: [3] }, {}, "A catalog workspace isn't an object"],
  [{ type: "catalog", workspaces: [{ label: "x" }] }, {}, "The catalog workspace has no string id"],
  [
    { type: "catalog", workspaces: [{ ...WORKSPACE, label: 7 }] },
    {},
    "The catalog workspace has no string label",
  ],
  [
    { type: "catalog", workspaces: [{ ...WORKSPACE, path: ["/src"] }] },
    {},
    "A catalog workspace's path isn't a string",
  ],
  [
    { type: "catalog", workspaces: [{ ...WORKSPACE, read_only: "yes" }] },
    {},
    "A catalog workspace's read_only isn't a boolean",
  ],
  [
    { type: "catalog", workspaces: [{ ...WORKSPACE, managed: null }] },
    {},
    "A catalog workspace's managed isn't a boolean",
  ],
  [{ type: "snapshot" }, {}, "The snapshot has no session object"],
  [{ type: "snapshot", session: {} }, {}, "The snapshot has no string session.id"],
  [{ type: "snapshot", session: { id: "s1" } }, {}, "The snapshot has no string session.name"],
  [
    { type: "catalog", workspaces: [{ id: "w1", label: "x" }] },
    {},
    "A catalog workspace's sessions aren't a list",
  ],
  [makeCatalog(4), {}, "A catalog session isn't an object"],
  [makeCatalog({ id: "s1" }), {}, "The catalog session has no string name"],
  [makeCatalog({ name: "x" }), {}, "The catalog session has no string id"],
  [makeCatalog({ ...SESSION, active: 1 }), {}, "A catalog session's active isn't a boolean"],
  [makeCatalog({ ...SESSION, state: 1 }), {}, "A catalog session's state isn't a string"],
  [makeCatalog({ ...SESSION, activity: {} }), {}, "An activity isn't a list"],
  [makeCatalog({ ...SESSION, activity: [1] }), {}, "An activity entry isn't an object"],
  [makeCatalog({ ...SESSION, activity: [{}] }), {}, "The activity entry has no string kind"],
  [
    makeCatalog({ ...SESSION, activity: [{ kind: "task_run", position: "2" }] }),
    {},
    "An activity's position isn't a number",
  ],
  [{ type: "agents_changed" }, {}, "The agents_changed's agents aren't a list"],
  [{ type: "agents_changed", agents: [null] }, {}, "An agent isn't an object"],
  [{ type: "agents_changed", agents: [{ workspace: "w" }] }, {}, "The agent has no string role"],
  [
    { type: "agents_changed", agents: [{ role: "coder" }] },
    {},
    "The agent has no string workspace",
  ],
  [
    { type: "session_state_changed", state: "idle" },
    {},
    "The session_state_changed has no string session",
  ],
  [
    { type: "session_state_changed", session: "s" },
    {},
    "The session_state_changed has no string state",
  ],
  [
    { type: "session_state_changed", session: "s", state: "idle", active: "no" },
    {},
    "A session_state_changed's active isn't a boolean",
  ],
  [{ type: "command_accepted" }, {}, "The command_accepted has no string command_id"],
  [
    { type: "command_refused", code: "x", message: "no" },
    {},
    "The command_refused has no string command_id",
  ],
])("the malformed payload %j can't be read", (payload, extra, message) => {
  expect(() => decodeEvent(frame(payload, extra))).toThrow(EventUnreadable);
  expect(() => decodeEvent(frame(payload, extra))).toThrow(message);
});

test("a command is written as its JSON", () => {
  const command = { command_id: "c1", payload: { type: "watch" as const } };

  expect(JSON.parse(encode(command))).toEqual(command);
});
