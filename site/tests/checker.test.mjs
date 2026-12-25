// The in-browser ads.txt checker must say exactly what adstxt-manager says.
// tests/expected.json comes from the Python tool (scripts/make_expected.py). Run: node tests/checker.test.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const HERE = dirname(fileURLToPath(import.meta.url));
const ASSETS = join(HERE, "..", "assets");

export function loadChecker() {
  const ctx = vm.createContext({ TextDecoder, Uint8Array, Map });
  for (const f of ["psl.js", "adstxt-check.js"]) vm.runInContext(readFileSync(join(ASSETS, f), "utf8"), ctx, { filename: f });
  return ctx.AdsTxtCheck;
}

const C = loadChecker();
let failed = 0;
const fail = (msg) => { failed++; console.error("FAIL " + msg); };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

for (const c of JSON.parse(readFileSync(join(HERE, "expected.json"), "utf8"))) {
  const name = `${c.file} kind=${c.kind ?? "ads.txt"} host=${c.host ?? "-"}`;
  const r = C.check(readFileSync(join(HERE, "fixtures", c.file)), { kind: c.kind, host: c.host });
  const got = {
    lines: r.lines, records: r.records, direct: r.direct, reseller: r.reseller, exchanges: r.exchanges,
    findings: r.findings.map((f) => ({ severity: f.severity, code: f.code, line: f.line, message: f.message, fix: f.fix, assumption: f.assumption })),
  };
  if (!eq(got, c.expected)) {
    fail(name);
    console.error("  expected", JSON.stringify(c.expected, null, 1));
    console.error("  got     ", JSON.stringify(got, null, 1));
  } else console.log("ok   " + name);
}

// Root domains from the Public Suffix List, including wildcard and exception rules.
const roots = {
  "news.acme.co.uk": "acme.co.uk", "acme.co.uk": "acme.co.uk", "www.example.com": "example.com",
  "a.b.foo.ck": "b.foo.ck", "www.ck": "www.ck", "x.www.ck": "www.ck", "site.unknowntld": "site.unknowntld",
  "user.github.io": "user.github.io", "co.uk": "co.uk", "https://Shop.Example.COM/ads.txt": "example.com",
};
for (const [host, want] of Object.entries(roots)) {
  const got = C.rootDomain(host);
  got === want ? console.log(`ok   root ${host}`) : fail(`root ${host}: want ${want}, got ${got}`);
}

// Pasted text (a string) is read the same as the bytes of the file.
const text = readFileSync(join(HERE, "fixtures", "example.txt"), "utf8");
eq(C.check(text).findings, C.check(readFileSync(join(HERE, "fixtures", "example.txt"))).findings)
  ? console.log("ok   string and bytes agree") : fail("string and bytes disagree");

// A big file stays fast (the duplicate check is not quadratic).
const big = Array.from({ length: 60000 }, (_, i) => `ssp${i % 50}.example, ${i}, ${i % 3 ? "RESELLER" : "DIRECT"}`).join("\n");
const t0 = Date.now();
const rb = C.check(big);
const ms = Date.now() - t0;
rb.records === 60000 && ms < 3000 ? console.log(`ok   60,000 lines in ${ms} ms`) : fail(`big file: ${rb.records} records in ${ms} ms`);

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("All checker tests passed.");
