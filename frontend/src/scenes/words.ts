/** How much room words take on a scene's stage, and where they break. Layouts are worked out without a browser, so a
 * width here is an estimate for the widest of the usual system fonts: words may take less room, not more. */

/** Words broken into lines, in pixels of the 400 wide stage. `torn`: a word was broken where it has no joint. */
export interface Fit { lines: string[]; size: number; w: number; h: number; torn: boolean }

export const LINE = 1.2;                       // the height of a line, of its letters' size

const WIDTHS: [string, number][] = [[" ijl.,:;'|!`′″", 0.37], ["ftrI()[]{}/\\-", 0.47], ["mw", 0.98], ["MW@%", 1.08]];
const EM = new Map(WIDTHS.flatMap(([letters, em]) => [...letters].map((c) => [c, em] as const)));

function em(letter: string): number {
  const known = EM.get(letter), code = letter.codePointAt(0)!;
  if (known) return known;
  if (code >= 0x1f000) return 1.4;              // pictures
  if (code >= 0x1100) return 1.02;              // letters as wide as they are high
  return /[\p{Lu}]|[^\x20-\x7f]/u.test(letter) ? 0.82 : 0.65;
}

const segments = new Intl.Segmenter(undefined, { granularity: "grapheme" });
/** What a reader takes for one letter each, whatever it is made of. */
const letters = (text: string) => [...segments.segment(text)].map((s) => s.segment);

const wide = (text: string, size: number, bold: boolean) => letters(text).reduce((sum, c) => sum + em(c), 0) * size * (bold ? 1.1 : 1);

function wrap(text: string, max: number, size: number, bold: boolean): Omit<Fit, "size" | "h"> {
  const lines: string[] = [];
  let line = "", torn = false;
  const fits = (s: string) => wide(s, size, bold) <= max;
  const add = (piece: string, gap: string) => {
    if (fits(line + gap + piece)) { line += gap + piece; return true; }
    return false;
  };
  for (const word of text.split(/\s+/).filter(Boolean)) {
    let gap = line ? " " : "";
    if (add(word, gap)) continue;
    // a path or a name breaks after a joint before it is torn: refs/heads/topic, tx_give_up
    for (const piece of fits(word) ? [word] : word.match(/[^/_\-.,:]*[/_\-.,:]*/g)!.filter(Boolean)) {
      if (add(piece, gap)) { gap = ""; continue; }
      if (line) lines.push(line);
      line = gap = "";
      if (add(piece, "")) continue;
      torn = true;
      for (const c of letters(piece)) if (!add(c, "")) { if (line) lines.push(line); line = c; }
    }
  }
  if (line) lines.push(line);
  return { lines, torn, w: Math.max(0, ...lines.map((l) => wide(l, size, bold))) };
}

/** The words within `max`, in the largest of the sizes that tears none of them. */
export function fit(text: string, max: number, { bold = false, sizes = [13, 11] } = {}): Fit {
  let out: Fit | undefined;
  for (const size of sizes) {
    const wrapped = wrap(text, max, size, bold);
    out = { ...wrapped, size, h: wrapped.lines.length * size * LINE };
    if (!out.torn) break;
  }
  return out!;
}
