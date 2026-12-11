// Serves the built demo pages on http://localhost:<port>. Local only; the fake ad request ends here too.
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

// /panel/ is the built extension and /lib/ the built library, so both can be tried from a plain page.
// (Outside the extension the panel shows synthetic demo data.)
const dist = (path) => fileURLToPath(new URL(`../dist/${path}`, import.meta.url));
const mounts = { "/panel/": dist("extension/"), "/lib/": dist(""), "/": dist("demo/") };
const index = { "/panel/": "/panel.html", "/lib/": "/index.js", "/": "/index.html" };
const types = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".png": "image/png",
};

export function startDemoServer(port = Number(process.env.PORT ?? 4173)) {
  const server = createServer(async (req, res) => {
    const url = new URL(req.url ?? "/", "http://localhost");
    if (url.pathname === "/gampad/ads") {
      // Stand-in for the ad server: slow enough to look like a network call, and it returns nothing.
      setTimeout(
        () => res.writeHead(200, { "content-type": "text/plain", "timing-allow-origin": "*" }).end(""),
        120,
      );
      return;
    }
    const mount = Object.keys(mounts).find((m) => url.pathname.startsWith(m)) ?? "/";
    const path = url.pathname.slice(mount.length - 1);
    const file = normalize(path === "/" ? index[mount] : path);
    try {
      const body = await readFile(join(mounts[mount], file));
      res.writeHead(200, {
        "content-type": types[extname(file)] ?? "application/octet-stream",
        "cache-control": "no-store",
      });
      res.end(body);
    } catch {
      res.writeHead(404, { "content-type": "text/plain" }).end("Not found. Run `npm run build` first.");
    }
  });
  return new Promise((resolve) => server.listen(port, "127.0.0.1", () => resolve(server)));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const server = await startDemoServer();
  const { port } = server.address();
  console.log(
    `Demo pages: http://localhost:${port}/ (planted problems) and http://localhost:${port}/healthy.html`,
  );
}
