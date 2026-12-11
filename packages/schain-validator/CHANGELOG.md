# Changelog

## v0.1.0 (2026-12-06)

First release.

- **sellers.json validation** against sellers.json 1.0: every Parent, Identifier and Seller field, duplicate and conflicting seller IDs, and how the file is served.
- **schain parsing** from a bid request (`source.schain`, `source.ext.schain`, `ext.schain`), a bare object, a URL with `schain=`, or the serialized value; conversion both ways.
- **Node walk**: each `sid` against its system's sellers.json, seller type by position, links between hops, and agreement with the publisher's ads.txt / app-ads.txt.
- **Supply-path diagram** as text, Mermaid or SVG.
- CLI (`chain`, `sellers`, `parse`, `demo`, `serve`), Python API and a read-only MCP server with three tools.
- Demo mode with ten synthetic chains and four synthetic sellers.json files; no credentials and no network needed.
