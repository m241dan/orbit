// The text of generated.ts for the protocol's JSON schema, which scripts/protocol.mjs reads and
// writes. JavaScript typed with JSDoc, which tsc checks, so plain `node` runs it as it is.
import { compile } from "json-schema-to-typescript";

/** @typedef {null | boolean | number | string | Json[] | { [key: string]: Json }} Json */
/** @typedef {{ [key: string]: Json }} JsonObject */
/** @typedef {Parameters<typeof compile>[0]} CompiledSchema */

const HEADER = `/**
 * Generated from schema/protocol.schema.json by web/scripts/protocol.mjs; do not edit.
 * Regenerate with \`npm --prefix web run protocol\`.
 */`;

/**
 * ``node`` with every title dropped but those naming a definition, so only they get types, and
 * every reference stripped of its siblings (defaults), so it names its definition's type; a
 * property named ``title`` is a property, kept like any other.
 * ``keepTitles`` keeps ``node``'s own title, as for a definition.
 * @param {Json} node
 * @param {boolean} keepTitles
 * @returns {Json}
 */
export function simplify(node, keepTitles) {
  if (Array.isArray(node)) {
    return node.map((item) => simplify(item, false));
  }
  if (node === null || typeof node !== "object") {
    return node;
  }
  if ("$ref" in node) {
    return { $ref: /** @type {Json} */ (node.$ref) };
  }
  return Object.fromEntries(
    Object.entries(node)
      .filter(([key]) => keepTitles || key !== "title")
      .map(([key, value]) => [key, simplifyValue(key, value)]),
  );
}

/**
 * ``value``, a schema's ``key``, simplified: its ``$defs`` and ``properties`` by name, none
 * dropped for its name, anything else as a schema.
 * @param {string} key
 * @param {Json} value
 * @returns {Json}
 */
function simplifyValue(key, value) {
  switch (key) {
    case "$defs":
      return simplifyDefinitions(value);
    case "properties":
      return simplifyProperties(value);
    default:
      return simplify(value, false);
  }
}

/**
 * ``properties``, a map of a schema's properties by name, with each simplified, a property
 * named ``title`` kept.
 * @param {Json} properties
 * @returns {Json}
 */
function simplifyProperties(properties) {
  if (properties === null || typeof properties !== "object" || Array.isArray(properties)) {
    return simplify(properties, false);
  }
  return Object.fromEntries(
    Object.entries(properties).map(([name, value]) => [name, simplify(value, false)]),
  );
}

/**
 * ``defs``, a map of definitions by name, with each simplified keeping its own title.
 * @param {Json} defs
 * @returns {Json}
 */
function simplifyDefinitions(defs) {
  if (defs === null || typeof defs !== "object" || Array.isArray(defs)) {
    return simplify(defs, false);
  }
  return Object.fromEntries(Object.entries(defs).map(([name, def]) => [name, simplify(def, true)]));
}

/**
 * The schema rooted on an object naming every definition, so each is exported by name.
 * @param {JsonObject} schema
 * @returns {JsonObject}
 */
export function rootOnDefinitions(schema) {
  const defs = /** @type {JsonObject} */ (simplifyDefinitions(schema.$defs ?? {}));
  const named = Object.fromEntries(
    Object.entries(defs).map(([name, def]) => [
      name,
      { .../** @type {JsonObject} */ (def), title: name },
    ]),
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

/**
 * The text of generated.ts for ``schema``.
 * @param {JsonObject} schema
 * @returns {Promise<string>}
 */
export async function generate(schema) {
  const version = schema["x-protocol-version"];
  if (!Number.isInteger(version)) {
    throw new Error("The schema has no integer x-protocol-version.");
  }
  const root = /** @type {CompiledSchema} */ (rootOnDefinitions(schema));
  const types = await compile(root, "ProtocolMessages", {
    bannerComment: "",
    additionalProperties: false,
    format: true,
    style: { printWidth: 100, singleQuote: false },
  });
  return `${HEADER}\n\n/** The protocol version these types describe. */\nexport const PROTOCOL_VERSION = ${version};\n\n${types}`;
}
