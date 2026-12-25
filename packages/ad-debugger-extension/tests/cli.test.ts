import { describe, expect, it } from "vitest";
import { parseSnapshot, run } from "../src/cli.js";
import { demoSnapshot } from "../src/core/demo.js";

function cli(argv: string[], files: Record<string, string> = {}) {
  const out: string[] = [];
  const err: string[] = [];
  const code = run(argv, {
    out: (t) => out.push(t),
    err: (t) => err.push(t),
    read: (p) => {
      const f = files[p];
      if (f === undefined) throw new Error("no such file");
      return f;
    },
  });
  return { code, out: out.join("\n"), err: err.join("\n") };
}

describe("ad-debugger CLI", () => {
  it("prints usage with no command, and exits 2", () => {
    const r = cli([]);
    expect(r.code).toBe(2);
    expect(r.out).toContain("Usage:");
    expect(cli(["--help"]).code).toBe(0);
    expect(cli(["help"]).code).toBe(0);
  });

  it("prints the version", () => expect(cli(["--version"]).out).toBe("0.1.0"));

  it("demo: exit 1 for the broken page, 0 for the healthy one", () => {
    const broken = cli(["demo"]);
    expect(broken.code).toBe(1);
    expect(broken.out).toMatch(/^# Ad debug report/);
    const healthy = cli(["demo", "healthy", "--json"]);
    expect(healthy.code).toBe(0);
    expect(JSON.parse(healthy.out).report.verdict).toMatch(/^Looks healthy/);
    expect(cli(["demo", "nope"])).toMatchObject({ code: 2 });
  });

  it("demo --snapshot output feeds report", () => {
    const snapshot = cli(["demo", "broken", "--snapshot"]);
    expect(snapshot.code).toBe(0);
    const r = cli(["report", "snap.json"], { "snap.json": snapshot.out });
    expect(r.code).toBe(1);
    expect(r.out).toContain("## Findings");
  });

  it("report accepts the extension's Copy JSON export", () => {
    const exported = cli(["demo", "healthy", "--json"]).out;
    expect(cli(["report", "export.json"], { "export.json": exported }).code).toBe(0);
  });

  it("explains bad input", () => {
    expect(cli(["report"]).err).toMatch(/Which file/);
    expect(cli(["report", "missing.json"]).err).toMatch(/Could not read missing\.json: no such file/);
    expect(cli(["report", "a.json"], { "a.json": "{nope" }).err).toMatch(/not valid JSON/);
    expect(cli(["report", "a.json"], { "a.json": "[]" }).err).toMatch(
      /not an ad-debugger-extension snapshot/,
    );
    expect(cli(["bogus"])).toMatchObject({ code: 2 });
  });

  it("rejects other schemas and incomplete snapshots", () => {
    const s = demoSnapshot();
    expect(() => parseSnapshot(JSON.stringify({ ...s, schema: 99 }))).toThrow(/schema 99 is not supported/);
    expect(() => parseSnapshot(JSON.stringify({ ...s, page: undefined }))).toThrow(/incomplete/);
  });
});

describe("damaged snapshots", () => {
  /** Every place in the snapshot, replaced in turn by each kind of junk. */
  function* damaged(root: unknown): Generator<string> {
    const walk = function* (node: unknown): Generator<string> {
      if (!node || typeof node !== "object") return;
      const box = node as Record<string, unknown>;
      for (const key of Object.keys(box)) {
        const before = box[key];
        for (const junk of [null, 7, "x", [], {}, [null], { a: null }]) {
          box[key] = junk;
          yield JSON.stringify(root);
        }
        box[key] = before;
        yield* walk(before);
      }
    };
    yield* walk(root);
  }

  it("never crash the command line, and are never called healthy when they cannot be read", () => {
    const s = demoSnapshot("broken");
    s.gpt!.slots = s.gpt!.slots.slice(0, 1);
    s.page.shifts = s.page.shifts.slice(0, 1);
    s.prebid[0]!.auctions[0]!.units = s.prebid[0]!.auctions[0]!.units.slice(0, 1);
    let n = 0;
    for (const text of damaged(s)) {
      const out: string[] = [];
      const code = run(["report", "s.json"], {
        out: (t) => out.push(t),
        err: () => undefined,
        read: () => text,
      });
      n += 1;
      if (code === 2) expect(out).toEqual([]);
      else expect(out.join("")).toContain("# Ad debug report");
    }
    expect(n).toBeGreaterThan(500);
  });
});
