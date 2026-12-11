// Zips dist/extension into the file you would upload to the Chrome Web Store. Uploading is a manual step.
import { execFileSync } from "node:child_process";
import { readFileSync, rmSync } from "node:fs";

const { version } = JSON.parse(readFileSync("package.json", "utf8"));
const zip = `ad-debugger-extension-${version}.zip`;
rmSync(`dist/${zip}`, { force: true });
execFileSync("zip", ["-r", "-X", `../${zip}`, "."], { cwd: "dist/extension", stdio: "inherit" });
console.log(`Wrote dist/${zip}`);
