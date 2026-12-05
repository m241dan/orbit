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

test("a command is written as its JSON", () => {
  const command = { command_id: "c1", payload: { type: "watch" as const } };

  expect(JSON.parse(encode(command))).toEqual(command);
});
