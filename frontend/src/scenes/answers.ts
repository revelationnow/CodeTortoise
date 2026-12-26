/** What the one who judges a page of scenes answers: kept in the browser, and copied as text. */
export type Clearer = "Yes" | "Same" | "No";
export const CHOICES: Clearer[] = ["Yes", "Same", "No"];
export interface Answer { clearer?: Clearer; note?: string }
export type Answers = Record<string, Answer>;

/** What was kept, without anything that is no answer. */
export function readAnswers(kept: unknown): Answers {
  if (!kept || typeof kept !== "object" || Array.isArray(kept)) return {};
  return Object.fromEntries(Object.entries(kept).flatMap(([id, a]) => (a && typeof a === "object" ? [[id, {
    ...(CHOICES.includes(a.clearer) && { clearer: a.clearer }), ...(typeof a.note === "string" && { note: a.note }) }]] : [])));
}

export const answered = (keys: string[], answers: Answers) => keys.filter((key) => answers[key]?.clearer).length;

/** All answers as text, those not given too, so that none is missed. `key`: what an answer is kept under. */
export function asText(title: string, items: { id: string; key: string; heading: string }[], answers: Answers): string {
  const each = items.map(({ id, key, heading }) => {
    const note = answers[key]?.note?.trim();
    return `${id}: ${heading}\nClearer than the text? ${answers[key]?.clearer ?? "not answered"}${note ? `\nNote: ${note}` : ""}`;
  });
  return `${title}: answers (${answered(items.map((i) => i.key), answers)} of ${items.length})\n\n${each.join("\n\n")}\n`;
}
