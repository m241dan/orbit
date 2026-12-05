/** Reading events from text frames, and writing commands into them. */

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

/** The text frame of an envelope holding `payload`, with seq 2 and anything `extra` adds. */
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
      { id: "w3", label: "elsewhere", sessions: [] },
    ],
  },
  { type: "snapshot", session: { id: "s1" } },
  { type: "command_accepted", command_id: "c1" },
  { type: "command_refused", command_id: "c1", code: "unknown", message: "no" },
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
