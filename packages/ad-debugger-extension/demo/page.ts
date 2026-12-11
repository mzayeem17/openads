// Entry point for the demo pages: picks the scenario from the script tag and starts the fake ad stack.
import { SCENARIOS } from "../src/core/demo.js";
import { installFakeStack } from "./fake-stack.js";

const name = document.currentScript?.getAttribute("data-scenario") ?? "broken";
const scenario = SCENARIOS[name];
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- the fake stack writes untyped page globals
if (scenario) installFakeStack(window as any, scenario, { network: true, draw: true });
