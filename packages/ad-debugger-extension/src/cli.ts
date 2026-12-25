/**
 * ad-debugger: turn a snapshot saved from the extension ("Copy JSON") into a debug report, offline.
 *
 *   ad-debugger report snapshot.json [--json]
 *   ad-debugger demo [broken|healthy] [--json|--snapshot]
 */

import { readFileSync, realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { analyze } from "./core/analyze.js";
import { demoSnapshot, SCENARIOS } from "./core/demo.js";
import { redactSnapshot, toJson, toMarkdown } from "./core/format.js";
import { SCHEMA, TOOL, VERSION, type Report, type Snapshot } from "./core/types.js";

export interface Io {
  out(text: string): void;
  err(text: string): void;
  read(path: string): string;
}

const USAGE = `ad-debugger ${VERSION}: on-site ad debug reports, offline

Usage:
  ad-debugger report <snapshot.json> [--json]   Report from a snapshot copied with "Copy JSON"
  ad-debugger demo [broken|healthy] [--json]    Report from built-in synthetic data
  ad-debugger demo [broken|healthy] --snapshot  Print the synthetic snapshot itself
  ad-debugger --version

Exit code: 0 when the report has no errors, 1 when it has, 2 for a usage or input problem.`;

/** Accepts a bare snapshot or the {report, snapshot} object the extension copies. */
export function parseSnapshot(text: string): Snapshot {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error("The file is not valid JSON.");
  }
  const obj = (data && typeof data === "object" ? data : {}) as Record<string, unknown>;
  const snap = (obj.snapshot && typeof obj.snapshot === "object" ? obj.snapshot : obj) as Partial<Snapshot>;
  if (snap.tool !== TOOL) throw new Error(`This is not an ${TOOL} snapshot (no "tool": "${TOOL}").`);
  if (snap.schema !== SCHEMA)
    throw new Error(
      `Snapshot schema ${String(snap.schema)} is not supported; this version reads schema ${SCHEMA}.`,
    );
  if (!snap.page || !snap.consent || !Array.isArray(snap.prebid))
    throw new Error("The snapshot is incomplete.");
  return snap as Snapshot;
}

export function run(argv: string[], io: Io): number {
  const flags = new Set(argv.filter((a) => a.startsWith("--")));
  const [command, target] = argv.filter((a) => !a.startsWith("--"));
  if (flags.has("--version")) {
    io.out(VERSION);
    return 0;
  }
  if (!command || flags.has("--help") || command === "help") {
    io.out(USAGE);
    return command || flags.has("--help") ? 0 : 2;
  }
  let snapshot: Snapshot;
  if (command === "demo") {
    const name = target ?? "broken";
    if (!SCENARIOS[name]) {
      io.err(`Unknown demo "${name}". Choose one of: ${Object.keys(SCENARIOS).join(", ")}.`);
      return 2;
    }
    snapshot = demoSnapshot(name);
    if (flags.has("--snapshot")) {
      io.out(JSON.stringify(redactSnapshot(snapshot), null, 2));
      return 0;
    }
  } else if (command === "report") {
    if (!target) {
      io.err("Which file? Usage: ad-debugger report <snapshot.json>");
      return 2;
    }
    try {
      snapshot = parseSnapshot(io.read(target));
    } catch (err) {
      io.err(`Could not read ${target}: ${err instanceof Error ? err.message : String(err)}`);
      return 2;
    }
  } else {
    io.err(`Unknown command "${command}".\n\n${USAGE}`);
    return 2;
  }
  let report: Report;
  let text: string;
  try {
    report = analyze(snapshot);
    text = flags.has("--json") ? toJson(report, snapshot) : toMarkdown(report, snapshot);
  } catch {
    io.err("The snapshot is damaged: a part of it is missing or has the wrong type. Copy it again.");
    return 2;
  }
  io.out(text);
  return report.ok ? 0 : 1;
}

const invoked = process.argv[1] ? realpathSync(process.argv[1]) === fileURLToPath(import.meta.url) : false;
if (invoked) {
  process.exitCode = run(process.argv.slice(2), {
    out: (t) => console.log(t),
    err: (t) => console.error(t),
    read: (p) => readFileSync(p, "utf8"),
  });
}
