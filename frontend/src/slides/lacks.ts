/** What the creator is told of what reviewers will get, before they share (spec 2026-12-27-issue-then-solution §5). Pure. */
import { count } from "../guided/text";
import type { SlidesView } from "./types";

/** "2 batches have no explanation."; "": there is nothing to say. An answer of the creator's alone explains nothing. */
export function lacksSaid(v: SlidesView): string {
  const bare = v.batches.filter((b) => !b.issue?.tag && !b.solution?.tag).length, all = v.batches.length;
  return !bare ? "" : bare === all ? "Nothing explains this change." : `${count(bare, "batch")} ${bare === 1 ? "has" : "have"} no explanation.`;
}

/** What reviewers will read at animations, which they can see for themselves: it is told, and nothing is asked about it (R74). */
export function unsureSaid(v: SlidesView): string {
  const unsure = v.batches.filter((b) => b.scene && !b.scene.by).length;
  return unsure ? `Reviewers will read “Not confirmed by the creator” at ${count(unsure, "animation")}.` : "";
}
