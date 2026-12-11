/** Library entry point: the analysis core, usable from Node or a bundler without any browser API. */
export { analyze, LIMITS, showKeyValues } from "./core/analyze.js";
export { redactSnapshot, toJson, toMarkdown } from "./core/format.js";
export { demoSnapshot, SCENARIOS } from "./core/demo.js";
export * from "./core/types.js";
