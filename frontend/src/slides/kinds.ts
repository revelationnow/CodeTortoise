/** What may be wrong at the places that no point holds, in words for somebody who doesn't know how the tool names its checks: by the name that
 * the server and Explore give each kind (backend/codetortoise/reading.py, `KIND_LABEL`). */
export const UNJUDGED = "Not judged by the AI";
const SAYS: Record<string, string> = {
  "Hazard": "Something here may go wrong", "Confirm": "Look whether this is meant", "Caller not updated": "A call that may need the same change",
  "Result handled the old way": "May not handle the new result", "Unchanged reader": "Uses a value that this change now writes",
  "Other build target": "May behave otherwise in another build", "No test touched": "No test was changed with it", "Not analysed": "The tool couldn’t read this code",
  "Ask the author": "The description doesn’t say why", "No hazard": "Nothing wrong was found", "Not judged": UNJUDGED,
};
/** What a creator can decide on comes first: what may go wrong, then a caller that wasn't changed with it, then what is only not checked. A kind that isn't
 * known here stands before those. */
const ORDER = ["Hazard", "Result handled the old way", "Caller not updated", "Unchanged reader", "Confirm", "Ask the author", "Not judged", "Other build target", "Not analysed", "No test touched", "No hazard"];
export const rankOf = (label: string): number => { const i = ORDER.indexOf(label); return i < 0 ? ORDER.indexOf("Not judged") - 0.5 : i; };
/** A kind that isn't known here keeps its name. */
export const saysOf = (label: string): string => SAYS[label] ?? label;
