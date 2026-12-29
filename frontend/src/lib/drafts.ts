/** Comments being written, kept for the tab's session: a page that goes away and comes back, or is loaded again, still has them.
 * A box that is open stands here with what it is about; replies and edits are texts under a key of their own. */
import { createContext, useCallback, useContext, useState, useSyncExternalStore } from "react";
import type { AnchorKind } from "../api";

export type Shelf = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type Anchor = Record<string, unknown>;
/** An open box for a new comment. `start`: what it began with, which is nobody's own words; `asks`: it is a question to the
 * AI. */
export interface Box { key: string; kind: AnchorKind; anchor: Anchor; start: string; asks?: boolean }
/** `wrote`: the reader did write in it, so it stays although they cleared it; `fresh`: they have just opened it, and it isn't drawn yet. */
interface Open extends Box { holder?: number; from?: HTMLElement | null; wrote?: boolean; fresh?: boolean }

const KINDS: readonly unknown[] = ["line", "batch", "point"];       // what a box can be opened for
const isObj = (v: unknown): v is Anchor => !!v && typeof v === "object" && !Array.isArray(v);
const flat = (kind: AnchorKind, a: Anchor) => `${kind}:${JSON.stringify(Object.entries(a).sort(([x], [y]) => (x < y ? -1 : 1)))}`;
const keyOf = (kind: AnchorKind, a: Anchor) => `new:${flat(kind, a)}`;
/** The key of what is written where a page always has a box, as the Changes page under a file's comments: no box is kept for it. */
export const hereKey = (kind: AnchorKind, a: Anchor) => `here:${flat(kind, a)}`;

export class Drafts {
  private open_: Open[] = [];
  private texts = new Map<string, string>();
  private holders: { id: number; places: ReadonlySet<string> }[] = [];
  private seen = new Set<() => void>();
  private last = 0;
  private away = new Set<string>();                        // on their way to the server
  private why = new Map<string, string>();                 // the server's words on those that it refused

  /** `who`: the review and the reader, "7.ana": nobody finds another's words. */
  constructor(private who: string, private shelf: Shelf | null) {
    try {
      const v: unknown = JSON.parse(shelf?.getItem(this.name) ?? "{}");
      if (!isObj(v)) return;
      if (isObj(v.texts)) for (const [k, t] of Object.entries(v.texts)) if (typeof t === "string") this.texts.set(k, t);
      for (const b of Array.isArray(v.boxes) ? v.boxes : [])
        if (isObj(b) && KINDS.includes(b.kind) && isObj(b.anchor)) {
          const kind = b.kind as AnchorKind, key = keyOf(kind, b.anchor);
          if (this.texts.has(key)) this.open_.push({ key, kind, anchor: b.anchor, start: "", wrote: true, ...(b.asks === true ? { asks: true } : {}) });
        }
    } catch { /* no storage, or not ours: nothing is remembered */ }
  }

  private get name() { return `ct.drafts.${this.who}`; }

  subscribe = (fn: () => void) => { this.seen.add(fn); return () => { this.seen.delete(fn); }; };

  private changed() {
    try {
      const boxes = this.open_.filter((b) => this.own(b)).map(({ kind, anchor, asks }) => ({ kind, anchor, ...(asks ? { asks } : {}) }));
      const texts = Object.fromEntries([...this.texts].filter(([k]) => !k.startsWith("new:") || this.open_.some((b) => b.key === k && this.own(b))));
      if (Object.keys(texts).length) this.shelf?.setItem(this.name, JSON.stringify({ boxes, texts }));
      else this.shelf?.removeItem(this.name);
    } catch { /* full or blocked: they last as long as the page */ }
    this.tell();
  }
  private tell() { this.seen.forEach((fn) => fn()); }

  /** Whether the reader wrote in a box: what it began with alone is no loss. */
  own(b: Box): boolean {
    const t = this.texts.get(b.key);
    return t !== undefined && !!t.trim() && t !== b.start;
  }

  /** Opens a box, or finds the one there is, whose words stay. `holder`: the place on the page it is opened in; `from`: what
   * had the focus, which gets it back; `asks`: whether it is a question to the AI; left out: what it was. */
  open(kind: AnchorKind, anchor: Anchor, start: string, holder?: number, from?: HTMLElement | null, asks?: boolean): Box {
    const key = keyOf(kind, anchor), was = this.open_.find((b) => b.key === key);
    const mine = was && this.own(was), box = { ...(mine ? was : { key, kind, anchor, start }), holder, from, fresh: true, asks: asks ?? (mine ? was.asks : undefined) };
    if (!was || !this.own(was)) { if (start) this.texts.set(key, start); else this.texts.delete(key); }
    this.open_ = was ? this.open_.map((b) => (b === was ? box : b)) : [...this.open_, box];
    this.changed();
    return box;
  }

  boxes(): Box[] { return this.open_; }
  /** Those the reader wrote in, until they are sent or given up. */
  written(): Box[] { return this.open_.filter((b) => b.wrote || this.own(b)); }
  text(key: string): string | undefined { return this.texts.get(key); }

  /** `keep`: the box began with words, so an empty text is one too: they took those away. */
  write(key: string, text: string, keep = false) {
    if (text || keep || this.open_.some((b) => b.key === key)) this.texts.set(key, text); else this.texts.delete(key);
    this.open_ = this.open_.map((b) => (b.key === key && !b.wrote && this.own(b) ? { ...b, wrote: true } : b));
    this.changed();
  }

  /** Makes a question to the AI of a box, or a comment again; its words stay. */
  turn(key: string, asks: boolean) {
    this.open_ = this.open_.map((b) => (b.key === key ? { ...b, asks } : b));
    this.changed();
  }

  /** Whether a box's words are on their way: until it is known what became of them it takes no others, wherever it is shown. */
  sending(key: string): boolean { return this.away.has(key); }
  send(key: string, on: boolean) {
    if (on) this.away.add(key); else this.away.delete(key);
    this.tell();
  }

  /** Why these words were refused when they were last sent, wherever their box is shown by then; null: they weren't. */
  refused(key: string): string | null { return this.why.get(key) ?? null; }
  refuse(key: string, why: string | null) {
    if (why === null) this.why.delete(key); else this.why.set(key, why);
    this.tell();
  }

  /** The replies and edits that are being written, by the comment they are of. */
  answers(): { key: string; to: number }[] {
    return [...this.texts].filter(([, t]) => t.trim()).flatMap(([key]) => { const m = /^(?:reply|edit):(\d+)$/.exec(key); return m ? [{ key, to: Number(m[1]) }] : []; });
  }

  /** What was written under keys that begin so. */
  under(start: string): { key: string; text: string }[] {
    return [...this.texts].filter(([k, t]) => k.startsWith(start) && t.trim()).map(([key, text]) => ({ key, text }));
  }

  /** What the texts under `hereKey` of this kind are about. */
  here(kind: AnchorKind): Anchor[] {
    const pre = `here:${kind}:`;
    return [...this.texts].filter(([k, t]) => k.startsWith(pre) && t.trim()).flatMap(([k]) => {
      try { return [Object.fromEntries(JSON.parse(k.slice(pre.length)) as [string, unknown][])]; } catch { return []; }
    });
  }

  /** The server has these words. Others that stand there by now stay. */
  landed(key: string, words: string) { if (this.texts.get(key)?.trim() === words) this.drop(key); }

  /** Sent, or given up. */
  drop(key: string) {
    this.open_ = this.open_.filter((b) => b.key !== key);
    this.texts.delete(key);
    this.why.delete(key);
    this.changed();
  }

  /** What had the focus when a box was opened. */
  from(key: string): HTMLElement | null { return this.open_.find((b) => b.key === key)?.from ?? null; }

  /** Whether a box has just been opened, and takes the focus: only the first time that it is drawn, not when the reader comes past it again. */
  fresh(key: string): boolean { return !!this.open_.find((b) => b.key === key)?.fresh; }
  drawn(key: string) { const b = this.open_.find((x) => x.key === key); if (b) b.fresh = false; }

  /** The page opens anew: a box nobody wrote in is gone. */
  tidy() {
    for (const b of this.open_) if (!this.own(b)) this.texts.delete(b.key);
    this.open_ = this.open_.filter((b) => this.own(b)).map((b) => ({ ...b, holder: undefined, from: null }));
    this.changed();
  }

  /** A name for a part of the page, in the order in which they are drawn. */
  next(): number { return ++this.last; }
  /** A part of the page that shows these places: boxes about them can stand in it. */
  hold(places: Iterable<string>, id = this.next()): { id: number; release: () => void } {
    this.holders = [...this.holders, { id, places: new Set(places) }].sort((a, b) => a.id - b.id);
    if (this.open_.length) this.tell();
    return { id, release: () => { this.holders = this.holders.filter((h) => h.id !== id); if (this.open_.length) this.tell(); } };
  }

  /** The one place a box stands in, though a line may be shown in several. */
  private home(b: Open, placeOf: (b: Box) => string | null): number | null {
    const place = placeOf(b);
    if (place === null) return null;
    const all = this.holders.filter((h) => h.places.has(place));
    return (all.find((h) => h.id === b.holder) ?? all[0])?.id ?? null;
  }
  boxesIn(holder: number, placeOf: (b: Box) => string | null): Box[] {
    return this.open_.filter((b) => this.home(b, placeOf) === holder);
  }
}

const all = new Map<string, Drafts>();
/** A reader's drafts on a review: the same ones from page to page. */
export function draftsOf(review: number, user: string): Drafts {
  const who = `${review}.${user}`;
  if (!all.has(who)) {
    let shelf: Shelf | null = null;
    try { shelf = window.sessionStorage; } catch { /* blocked */ }
    all.set(who, new Drafts(who, shelf));
  }
  return all.get(who)!;
}

/** The drafts the comment boxes under it keep their words in; null: a box's words go with it, as on pages that don't. */
export const DraftsContext = createContext<Drafts | null>(null);

const none = () => () => { /* nothing to hear of */ };
/** A box's words, kept under `key` where drafts are. */
export function useDraft(key: string | undefined, start = ""): [string, (text: string) => void] {
  const drafts = useContext(DraftsContext), kept = key === undefined ? null : drafts;
  const [own, setOwn] = useState(start);
  const text = useSyncExternalStore(kept?.subscribe ?? none, () => (kept ? kept.text(key!) ?? start : own));
  const write = useCallback((t: string) => (kept ? kept.write(key!, t, start !== "") : setOwn(t)), [kept, key, start]);
  return [text, write];
}
