// @vitest-environment node
import { readFileSync } from "node:fs";
import schema from "../../../schema/protocol.schema.json";

const generated = readFileSync(new URL("./generated.ts", import.meta.url), "utf8");

/** The names generated.ts exports. */
function findExports(text: string): string[] {
  return [...text.matchAll(/^export (?:interface|type|const) (\w+)/gm)].map(
    (match) => match[1] ?? "",
  );
}

test("generated.ts exports every message the schema defines and nothing else", () => {
  const expected = [...Object.keys(schema.$defs), "ProtocolMessages", "PROTOCOL_VERSION"];

  expect(findExports(generated).sort()).toEqual(expected.sort());
});

test("generated.ts exports each message as an interface or a type", () => {
  const missing = Object.keys(schema.$defs).filter(
    (name) => !new RegExp(`^export (?:interface|type) ${name}\\b`, "m").test(generated),
  );

  expect(missing).toEqual([]);
});

test("generated.ts exports nothing but declarations it names", () => {
  const exportLines = generated.split("\n").filter((line) => line.startsWith("export "));

  expect(exportLines.length).toBe(findExports(generated).length);
});
