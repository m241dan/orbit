import schema from "../../../schema/protocol.schema.json";
import type { CommandEnvelope, EventEnvelope, Hello } from "./index";
import * as protocol from "./index";
import { PROTOCOL_VERSION } from "./index";

test("the protocol version is the schema's", () => {
  expect(PROTOCOL_VERSION).toBe(schema["x-protocol-version"]);
});

test("the generated types name the protocol's messages", () => {
  const hello: Hello["type"] = "hello";
  const envelopes: [CommandEnvelope["command_id"], EventEnvelope["seq"]] = ["c1", 1];

  expect([hello, ...envelopes]).toEqual(["hello", "c1", 1]);
});

test("the protocol exports no value but its version", () => {
  expect(Object.keys(protocol)).toEqual(["PROTOCOL_VERSION"]);
});
