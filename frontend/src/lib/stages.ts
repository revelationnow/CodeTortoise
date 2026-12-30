/** What the parts of a run are called for somebody who reads a review, and how one ended. Pure. */
import type { Stage } from "../api";

const NAMES: Record<string, string> = {
  ingest: "Reading the changelists", swarm_read: "Reading the Swarm reviews", diffmap: "Matching the changed lines", tu_select: "Choosing the files to analyse",
  layers: "Sorting the code into layers", facts: "Reading the code", impact: "Finding what the change reaches", detectors: "Comparing the old and the new code",
  pieces: "Splitting the change", stories: "Grouping the change", review: "The AI’s look at each group", verdicts: "The AI’s look at the effects", board: "Drawing the maps",
  llm: "The AI’s summaries", reading: "Putting it in an order to read", design: "The design overview", finalize: "Finishing" };
export const stageName = (name: string): string => NAMES[name] ?? name.replaceAll("_", " ");
/** What stands with it: the server's words, else how it ended, for one that says nothing. */
export const stageSaid = ({ status, message }: Pick<Stage, "status" | "message">): string => message.trim() || (status === "failed" ? "This part failed." : "This part is incomplete.");

/** A review's status as the list of reviews has it. */
export const reviewStatus = (status: string): string => (status === "degraded" ? "done, with gaps" : status);
