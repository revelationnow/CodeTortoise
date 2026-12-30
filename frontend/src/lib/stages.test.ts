import { expect, it } from "vitest";
import { reviewStatus, stageName, stageSaid } from "./stages";

it("names every part of a run in words, and says how one ended that has nothing to say", () => {
  const all = ["ingest", "swarm_read", "diffmap", "tu_select", "layers", "facts", "impact", "detectors", "pieces", "stories", "review", "verdicts", "board", "llm", "reading", "design", "finalize"];
  expect(all.filter((s) => stageName(s) === s.replaceAll("_", " "))).toEqual([]);
  expect(stageName("a_new_one")).toBe("a new one");
  expect([stageSaid({ status: "failed", message: " " }), stageSaid({ status: "degraded", message: "" }), stageSaid({ status: "degraded", message: "Swarm is down" })])
    .toEqual(["This part failed.", "This part is incomplete.", "Swarm is down"]);
});
it("says of a review whose analysis has gaps that it is done", () => {
  expect(["done", "degraded", "failed"].map(reviewStatus)).toEqual(["done", "done, with gaps", "failed"]);
});
