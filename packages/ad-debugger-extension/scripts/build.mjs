// Bundles the extension into dist/extension and the CLI into dist/cli.js. No remote code: everything is local.
import { build } from "esbuild";
import { cp, mkdir, readFile, rm, writeFile } from "node:fs/promises";

const out = "dist/extension";
await rm("dist", { recursive: true, force: true });
await mkdir(out, { recursive: true });

const common = { bundle: true, target: "chrome120", legalComments: "none", logLevel: "warning" };
await build({
  ...common,
  entryPoints: ["src/collector/main.ts"],
  outfile: `${out}/collector.js`,
  format: "iife",
});
await build({
  ...common,
  entryPoints: ["src/extension/background.ts"],
  outfile: `${out}/background.js`,
  format: "esm",
});
await build({
  ...common,
  entryPoints: ["src/extension/panel.ts"],
  outfile: `${out}/panel.js`,
  format: "esm",
});
await build({ ...common, entryPoints: ["demo/page.ts"], outfile: "dist/demo/page.js", format: "iife" });
await build({
  ...common,
  entryPoints: ["src/index.ts"],
  outfile: "dist/index.js",
  format: "esm",
  platform: "neutral",
});
await build({
  ...common,
  entryPoints: ["src/cli.ts"],
  outfile: "dist/cli.js",
  format: "esm",
  platform: "node",
  target: "node20",
  banner: { js: "#!/usr/bin/env node" },
});

const pkg = JSON.parse(await readFile("package.json", "utf8"));
const manifest = JSON.parse(await readFile("static/manifest.json", "utf8"));
manifest.version = pkg.version;
await writeFile(`${out}/manifest.json`, JSON.stringify(manifest, null, 2) + "\n");
await cp("static/panel.html", `${out}/panel.html`);
await cp("static/panel.css", `${out}/panel.css`);
await cp("static/icons", `${out}/icons`, { recursive: true });
await cp("demo/index.html", "dist/demo/index.html");
await cp("demo/healthy.html", "dist/demo/healthy.html");
console.log(`Built ${out} (v${pkg.version}), dist/cli.js and dist/demo`);
