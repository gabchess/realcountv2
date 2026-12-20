// Zero-dependency design-system token validator for web/demo/realcount/.
// Checks: zero hex literals outside :root, no raw 100vh, no ease-in, prefers-reduced-motion present.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, extname, relative } from "node:path";

const ROOT = new URL("../realcount", import.meta.url).pathname;
const EXTS = new Set([".css", ".html", ".svg"]);

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (EXTS.has(extname(name))) out.push(full);
  }
  return out;
}

function stripRootBlocks(text) {
  return text.replace(/:root\s*\{[^}]*\}/gs, "");
}

const files = walk(ROOT);
const findings = [];

for (const file of files) {
  const rel = relative(ROOT, file);
  const raw = readFileSync(file, "utf8");
  const stripped = stripRootBlocks(raw);
  const hexMatches = stripped.match(/#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b/g);
  if (hexMatches) {
    findings.push(`${rel}: raw hex outside :root (${[...new Set(hexMatches)].join(", ")})`);
  }
  if (/\b100vh\b/.test(raw)) {
    findings.push(`${rel}: raw 100vh found (use dvh)`);
  }
  if (/\bease-in\b/.test(raw)) {
    findings.push(`${rel}: ease-in timing found (use --ease-snap)`);
  }
  if (extname(file) === ".css" && /\b(?:transition|animation)\s*:/.test(raw) && !/prefers-reduced-motion/.test(raw)) {
    findings.push(`${rel}: animations/transitions without prefers-reduced-motion`);
  }
}

if (findings.length) {
  for (const f of findings) console.error("FAIL:", f);
  process.exit(1);
}
console.log(`OK ds:validate (${files.length} file(s), 0 findings)`);
