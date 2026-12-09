// The tablet and this service agree on request shapes.
//
// fixtures/tablet-requests.json holds the exact bodies the tablet's Lua sends,
// captured by the headless tablet tests (tests/lua/run.lua rewrites it on every
// full passing run). If a validator change rejects one of them, the live
// tablets would start failing: change both sides together.
import { describe, expect, it } from "vitest";
import bodies from "./fixtures/tablet-requests.json";
import { validateFeedback, validateRecent, validateSpawn } from "../src/validate";

const MIN = "0.1.0";

describe("tablet request contract", () => {
  it("has every request the tablet makes", () => {
    expect(Object.keys(bodies).sort()).toEqual(["feedback", "feedback_deckless", "recent", "spawn"]);
  });

  it("accepts the tablet's /spawn body", () => {
    const r = validateSpawn(bodies.spawn, MIN);
    expect(r.ok ? [] : r.errors).toEqual([]);
  });

  it("accepts the tablet's /recent body", () => {
    const r = validateRecent(bodies.recent, MIN);
    expect(r.ok ? [] : r.errors).toEqual([]);
  });

  it("accepts the tablet's /feedback body for a known deck", () => {
    const r = validateFeedback(bodies.feedback, MIN);
    expect(r.ok ? [] : r.errors).toEqual([]);
  });

  it("accepts the tablet's deckless /feedback body", () => {
    const r = validateFeedback(bodies.feedback_deckless, MIN);
    expect(r.ok ? [] : r.errors).toEqual([]);
  });
});
