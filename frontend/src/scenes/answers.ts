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

export const answered = (ids: string[], answers: Answers) => ids.filter((id) => answers[id]?.clearer).length;

/** All answers as text, those not given too, so that none is missed. */
export function asText(title: string, items: { id: string; heading: string }[], answers: Answers): string {
  const each = items.map(({ id, heading }) => {
    const note = answers[id]?.note?.trim();
    return `${id}: ${heading}\nClearer than the text? ${answers[id]?.clearer ?? "not answered"}${note ? `\nNote: ${note}` : ""}`;
  });
  return `${title}: answers (${answered(items.map((i) => i.id), answers)} of ${items.length})\n\n${each.join("\n\n")}\n`;
}
