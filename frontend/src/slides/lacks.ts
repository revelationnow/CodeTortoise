/** What the creator is told of what reviewers will get, before they share (spec 2026-12-27-issue-then-solution §5). Pure. */
import { count } from "../guided/text";
import type { SlidesView } from "./types";

/** "2 batches have no explanation. Nobody confirmed 3 animations."; "": there is nothing to say. An answer of the creator's alone explains nothing. */
export function lacksSaid(v: SlidesView): string {
  const bare = v.batches.filter((b) => !b.issue?.tag && !b.solution?.tag).length, all = v.batches.length, unsure = v.batches.filter((b) => b.scene && !b.scene.by).length;
  return [bare && (bare === all ? "Nothing explains this change." : `${count(bare, "batch")} ${bare === 1 ? "has" : "have"} no explanation.`),
    unsure && `You haven’t confirmed ${count(unsure, "animation")}.`].filter(Boolean).join(" ");
}
