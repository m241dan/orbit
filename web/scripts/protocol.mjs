// Generates src/protocol/generated.ts from ../schema/protocol.schema.json, or with --check,
// exits 1 when the file differs from what the schema generates.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { compile } from "json-schema-to-typescript";

const schemaUrl = new URL("../../schema/protocol.schema.json", import.meta.url);
const outputUrl = new URL("../src/protocol/generated.ts", import.meta.url);

const HEADER = `/**
 * Generated from schema/protocol.schema.json by web/scripts/protocol.mjs; do not edit.
 * Regenerate with \`npm --prefix web run protocol\`.
 */`;

/**
 * ``node`` with every title dropped but those naming a definition, so only they get types, and
 * every reference stripped of its siblings (defaults), so it names its definition's type.
 */
function simplify(node, keepTitles) {
  if (Array.isArray(node)) {
    return node.map((item) => simplify(item, false));
  }
  if (node === null || typeof node !== "object") {
    return node;
  }
  if ("$ref" in node) {
    return { $ref: node.$ref };
  }
  return Object.fromEntries(
    Object.entries(node)
      .filter(([key]) => keepTitles || key !== "title")
      .map(([key, value]) => [key, simplify(value, key === "$defs")]),
  );
}

/** The schema rooted on an object naming every definition, so each is exported by name. */
function rootOnDefinitions(schema) {
  const defs = simplify(schema.$defs, true);
  const named = Object.fromEntries(
    Object.entries(defs).map(([name, def]) => [name, { ...def, title: name }]),
  );
  return {
    title: "ProtocolMessages",
    type: "object",
    properties: Object.fromEntries(
      Object.keys(named).map((name) => [name, { $ref: `#/$defs/${name}` }]),
    ),
    additionalProperties: false,
    $defs: named,
  };
}

/** The text of generated.ts for ``schema``. */
async function generate(schema) {
  const version = schema["x-protocol-version"];
  if (!Number.isInteger(version)) {
    throw new Error("The schema has no integer x-protocol-version.");
  }
  const types = await compile(rootOnDefinitions(schema), "ProtocolMessages", {
    bannerComment: "",
    additionalProperties: false,
    format: true,
    style: { printWidth: 100, singleQuote: false },
  });
  return `${HEADER}\n\n/** The protocol version these types describe. */\nexport const PROTOCOL_VERSION = ${version};\n\n${types}`;
}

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
