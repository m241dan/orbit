// Generates src/protocol/generated.ts from ../schema/protocol.schema.json, or with --check,
// exits 1 when the file differs from what the schema generates. The generating itself is
// src/protocol/generate.js.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { generate } from "../src/protocol/generate.js";

const schemaUrl = new URL("../../schema/protocol.schema.json", import.meta.url);
const outputUrl = new URL("../src/protocol/generated.ts", import.meta.url);

const schema = JSON.parse(readFileSync(schemaUrl, "utf8"));
const generated = await generate(schema);
if (process.argv.includes("--check")) {
  const current = existsSync(outputUrl) ? readFileSync(outputUrl, "utf8") : "";
  if (current !== generated) {
    console.error(
      "web/src/protocol/generated.ts differs from schema/protocol.schema.json; " +
        "run `npm --prefix web run protocol`.",
    );
    process.exit(1);
  }
} else {
  writeFileSync(outputUrl, generated);
}
