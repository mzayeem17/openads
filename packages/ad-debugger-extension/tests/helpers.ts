import { analyze } from "../src/core/analyze.js";
import { demoSnapshot } from "../src/core/demo.js";
import type { BidderResult, GptSlot, PrebidSnapshot, Snapshot } from "../src/core/types.js";

/** A healthy synthetic snapshot, changed by `mutate`. */
export function snap(mutate: (s: Snapshot) => void = () => undefined, base = "healthy"): Snapshot {
  const s = structuredClone(demoSnapshot(base));
  mutate(s);
  return s;
}

export const codes = (s: Snapshot): string[] => analyze(s).findings.map((f) => f.code);
export const slot = (s: Snapshot, i = 0): GptSlot => s.gpt!.slots[i]!;
export const pb = (s: Snapshot): PrebidSnapshot => s.prebid[0]!;
export const bidders = (s: Snapshot, unit = 0): BidderResult[] => pb(s).auctions[0]!.units[unit]!.bidders;
