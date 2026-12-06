// Generates src/types/generated/*.ts from ../backend/schemas/*.schema.json. Never edit the output by hand.
import { compile } from "json-schema-to-typescript";
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const schemas = resolve(here, "../../backend/schemas");
const out = resolve(here, "../src/types/generated");
mkdirSync(out, { recursive: true });
// Engine -> UI documents are serialised with every field present, so they are generated with all properties required
// (that is also what makes `type` a usable discriminant). Inputs (Command, Persona, AssetsMap) keep their optionals,
// except the `type` discriminant of every message.
const INPUTS = new Set(["Command", "Persona", "AssetsMap", "Selection"]);
function harden(node, allRequired) {
  if (Array.isArray(node)) return node.forEach((n) => harden(n, allRequired));
  if (!node || typeof node !== "object") return;
  if (node.properties && typeof node.properties === "object") {
    const keys = Object.keys(node.properties);
    const req = new Set(node.required ?? []);
    for (const k of keys) {
      const p = node.properties[k];
      if (allRequired || (k === "type" && p && p.const !== undefined)) req.add(k);
    }
    if (req.size) node.required = [...req];
  }
  Object.values(node).forEach((v) => harden(v, allRequired));
}
const names = [];
for (const f of readdirSync(schemas).filter((n) => n.endsWith(".schema.json")).sort()) {
  const name = f.replace(".schema.json", "");
  const schema = JSON.parse(readFileSync(join(schemas, f), "utf8"));
  harden(schema, !INPUTS.has(name));
  const ts = await compile(schema, name, {
    bannerComment: "/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */",
    additionalProperties: false,
    unreachableDefinitions: false,
    style: { singleQuote: false },
  });
  writeFileSync(join(out, `${name}.ts`), ts.replace(/\r\n/g, "\n"), "utf8");
  names.push(name);
}
console.log(`generated ${names.length} type files`);
