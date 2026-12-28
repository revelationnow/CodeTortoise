/** What was just done and can be taken back, for a few seconds, on whatever page the reader is by then. */
export interface Undoable { text: string; undo: () => Promise<unknown>; failed: string }

let now: Undoable | null = null;
const seen = new Set<() => void>();
export const undoable = {
  now: () => now,
  subscribe: (fn: () => void) => { seen.add(fn); return () => { seen.delete(fn); }; },
  /** Offers it in the place of the one before; null: nothing any more. */
  offer: (what: Undoable | null) => { now = what; seen.forEach((fn) => fn()); },
};
