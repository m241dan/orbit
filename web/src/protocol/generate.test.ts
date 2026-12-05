import type { Json, JsonObject } from "./generate.js";
import { generate, rootOnDefinitions, simplify } from "./generate.js";

const HEADER = `/**
 * Generated from schema/protocol.schema.json by web/scripts/protocol.mjs; do not edit.
 * Regenerate with \`npm --prefix web run protocol\`.
 */`;

test.each<[string, Json, boolean, Json]>([
  ["a scalar is kept", 3, false, 3],
  ["null is kept", null, false, null],
  ["a nested title is dropped", { title: "X", type: "string" }, false, { type: "string" }],
  ["a title is kept when asked", { title: "X" }, true, { title: "X" }],
  [
    "a $defs entry's title is kept",
    { $defs: { Hello: { title: "Hello", type: "object" } } },
    false,
    { $defs: { Hello: { title: "Hello", type: "object" } } },
  ],
  [
    "a title inside a $defs entry's properties is dropped",
    { $defs: { Hello: { title: "Hello", properties: { a: { title: "A" } } } } },
    false,
    { $defs: { Hello: { title: "Hello", properties: { a: {} } } } },
  ],
  [
    "a $ref with a default comes out as just the $ref",
    { $ref: "#/$defs/Hello", default: { a: 1 } },
    true,
    { $ref: "#/$defs/Hello" },
  ],
  ["titles in an array's items are dropped", [{ title: "X" }, 1], true, [{}, 1]],
  [
    "a $defs that isn't a map is simplified as it is",
    { $defs: [{ title: "X" }] },
    false,
    { $defs: [{}] },
  ],
])("simplify: %s", (_, node, keepTitles, expected) => {
  expect(simplify(node, keepTitles)).toEqual(expected);
});

test("rootOnDefinitions titles each definition by its key and lists it in ProtocolMessages", () => {
  const schema: JsonObject = {
    title: "Root",
    $defs: { Hello: { title: "Greeting", type: "object" }, Bye: { type: "string" } },
  };

  expect(rootOnDefinitions(schema)).toEqual({
    title: "ProtocolMessages",
    type: "object",
    properties: { Hello: { $ref: "#/$defs/Hello" }, Bye: { $ref: "#/$defs/Bye" } },
    additionalProperties: false,
    $defs: {
      Hello: { title: "Hello", type: "object" },
      Bye: { title: "Bye", type: "string" },
    },
  });
});

test("rootOnDefinitions roots a schema without definitions on an empty ProtocolMessages", () => {
  expect(rootOnDefinitions({})).toMatchObject({ properties: {}, $defs: {} });
});

test.each<[string, JsonObject]>([
  ["missing", {}],
  ["a string", { "x-protocol-version": "1" }],
  ["a fraction", { "x-protocol-version": 1.5 }],
])("generate refuses a schema whose x-protocol-version is %s", async (_, schema) => {
  await expect(generate(schema)).rejects.toThrow("The schema has no integer x-protocol-version.");
});

test("generate opens with the header and the protocol version, then the types", async () => {
  const text = await generate({
    "x-protocol-version": 7,
    $defs: { Hello: { type: "object", properties: { type: { const: "hello" } } } },
  });

  expect(text.startsWith(`${HEADER}\n\n/** The protocol version these types describe. */\n`)).toBe(
    true,
  );
  expect(text).toContain("export const PROTOCOL_VERSION = 7;\n");
  expect(text).toContain("export interface Hello {");
  expect(text).toContain("export interface ProtocolMessages {");
});
