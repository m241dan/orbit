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
    "a property named title is kept, its own title dropped",
    { properties: { title: { title: "Title", type: "string" } } },
    false,
    { properties: { title: { type: "string" } } },
  ],
  [
    "a properties that isn't a map is simplified as it is",
    { properties: [{ title: "X" }] },
    false,
    { properties: [{}] },
  ],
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

test("generate writes the header, the protocol version, then each definition's interface", async () => {
  const text = await generate({
    "x-protocol-version": 7,
    $defs: {
      Hello: {
        title: "Hello",
        type: "object",
        properties: {
          type: { const: "hello" },
          peer: { $ref: "#/$defs/Peer", default: { name: "orbit" } },
          size: {
            title: "Size",
            type: "object",
            properties: { rows: { type: "integer" } },
            required: ["rows"],
          },
        },
        required: ["type"],
      },
      Peer: { title: "Peer", type: "object", properties: { name: { type: "string" } } },
    },
  });

  expect(text).toBe(`${HEADER}

/** The protocol version these types describe. */
export const PROTOCOL_VERSION = 7;

export interface ProtocolMessages {
  Hello?: Hello;
  Peer?: Peer;
}
export interface Hello {
  type: "hello";
  peer?: Peer;
  size?: {
    rows: number;
  };
}
export interface Peer {
  name?: string;
}
`);
});
