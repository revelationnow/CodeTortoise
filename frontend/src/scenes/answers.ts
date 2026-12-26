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

/** What is asked about. `key`: what its answer is kept under. `none`: it has no scene, so that there is nothing to judge. */
export interface Asked { id: string; key: string; heading: string; none?: boolean }

const counts = (items: Asked[], answers: Answers) => {
  const asked = items.filter((i) => !i.none);
  return `${asked.filter((i) => answers[i.key]?.clearer).length} of ${asked.length}`;
};
export const countOf = (items: Asked[], answers: Answers) => `${counts(items, answers)} answered`;

/** All answers as text, those not given too, so that none is missed. */
export function asText(title: string, items: Asked[], answers: Answers): string {
  const each = items.map(({ id, key, heading, none }) => {
    const note = answers[key]?.note?.trim();
    return `${id}: ${heading}\nClearer than the text? ${answers[key]?.clearer ?? (none ? "no scene" : "not answered")}${note ? `\nNote: ${note}` : ""}`;
  });
  return `${title}: answers (${counts(items, answers)})\n\n${each.join("\n\n")}\n`;
}
