/** How much room words take on a scene's stage, and where they break. Layouts are worked out without a browser, so a
 * width here is reckoned from the letters of common system fonts; the page squeezes a line that its own font makes wider.
 * backend scenes/room.py reckons with the same table (a test compares the two), to refuse words that must be torn. */

/** Words broken into lines, in pixels of the 400 wide stage. `torn`: a word was broken where it has no joint. */
export interface Fit { lines: string[]; size: number; w: number; h: number; torn: boolean }

export const LINE = 1.2;                       // the height of a line, of its letters' size
export const SMALLEST = 10;

const WIDTHS: [string, number][] = [
  [" ijl.,:;'!`′", 0.28],
  ["fI()[]-", 0.36],
  ["rt/|{}\"″", 0.42],
  ["cszkvxyJ_*", 0.53],
  ["aeFL?$+=<>^~0123456789", 0.57],
  ["bdghnopqu#", 0.62],
  ["ABEKPRSTVXYZ", 0.68],
  ["wCDGHNOQU&", 0.79],
  ["mMW%", 0.94],
];
const EM = new Map(WIDTHS.flatMap(([letters, em]) => [...letters].map((c) => [c, em] as const)));

function em(letter: string): number {
  const known = EM.get(letter), code = letter.codePointAt(0)!;
  if (known) return known;
  return code >= 0x1f000 ? 1.4 : code >= 0x1100 ? 1.02 : 0.8;      // pictures; letters as wide as they are high; the rest
}

const segments = new Intl.Segmenter(undefined, { granularity: "grapheme" });
/** What a reader takes for one letter each, whatever it is made of. */
const letters = (text: string) => [...segments.segment(text)].map((s) => s.segment);

export const reckon = (text: string, size: number, bold: boolean) => letters(text).reduce((sum, c) => sum + em(c), 0) * size * (bold ? 1.1 : 1);

const EAST = "[\\u2e80-\\u9fff\\uac00-\\ud7a3\\uff00-\\uffef\\u{20000}-\\u{3ffff}]";       // scripts written without spaces
const S = "/_\\-.,:(=", LED = "[._\\-]+";             // the signs in names; those that a name after a slash can start with
/** After the signs between two parts of a name. Not after those that a name starts with, nor in a path: there the joint is before them. */
const SIGNS = `(?<=[^${S}][${S}]+)(?<!/${LED})(?![${S}])|(?<=[^${S}][${S}]*/)(?=${LED}[^${S}])`;
const JOINT = new RegExp(`${SIGNS}|(?<=[a-z0-9])(?=[A-Z])|(?<=${EAST})|(?=${EAST})`, "u");
/** What a word can be broken into without tearing it: refs/heads/topic, tx_give_up, giveUp, home/.gitconfig, but --force and /etc are whole.
 * room.py does the same. */
const pieces = (word: string): string[] => word.split(JOINT);

/** The last resort for a piece without room: the signs that it starts with stand above the rest. */
const LEAD = new RegExp(`(?<=^[${S}]+)(?![${S}])`, "u"), unsigned = (piece: string): string[] => piece.split(LEAD);

/** How wide the words must be at least for none of them to be torn, in the smallest letters. `apart`: where names may lose the signs they start with. */
export const whole = (text: string, bold = false, apart = true): number =>
  Math.max(0, ...text.split(/\s+/).filter(Boolean).flatMap(pieces).flatMap((p) => (apart ? unsigned(p) : [p])).map((p) => reckon(p, SMALLEST, bold)));

/** `apart`: a name lost the signs that it starts with. */
function wrap(text: string, max: number, size: number, bold: boolean): Omit<Fit, "size" | "h"> & { apart: boolean } {
  const lines: string[] = [];
  let line = "", torn = false, apart = false;
  const fits = (s: string) => reckon(s, size, bold) <= max + 1e-6;
  const add = (piece: string, gap: string) => {
    if (fits(line + gap + piece)) { line += gap + piece; return true; }
    return false;
  };
  for (const word of text.split(/\s+/).filter(Boolean)) {
    let gap = line ? " " : "";
    if (add(word, gap)) continue;
    const parts = fits(word) ? [word] : pieces(word).flatMap((p) => (fits(p) ? [p] : unsigned(p)));
    if (parts.length > pieces(word).length) apart = true;
    for (const piece of parts) {
      if (add(piece, gap)) { gap = ""; continue; }
      if (line) lines.push(line);
      line = gap = "";
      if (add(piece, "")) continue;
      torn = true;
      for (const c of letters(piece)) if (!add(c, "")) { if (line) lines.push(line); line = c; }
    }
  }
  if (line) lines.push(line);
  return { lines, torn, apart, w: Math.max(0, ...lines.map((l) => reckon(l, size, bold))) };
}

/** The words within `max`, in the largest letters that tear none of them; in smaller ones where that keeps a name with its signs. */
export function fit(text: string, max: number, { bold = false, sizes = [13, 11, SMALLEST] } = {}): Fit {
  let out: Fit | undefined, first: Fit | undefined;
  for (const size of sizes) {
    const { apart, ...wrapped } = wrap(text, max, size, bold);
    out = { ...wrapped, size, h: wrapped.lines.length * size * LINE };
    if (!out.torn && !apart) return out;
    if (!out.torn) first ??= out;
  }
  return first ?? out!;
}
