/** Comments being written, kept for the tab's session: a page that goes away and comes back, or is loaded again, still has them.
 * A box that is open stands here with what it is about; replies and edits are texts under a key of their own. */
import { createContext, useCallback, useContext, useState, useSyncExternalStore } from "react";
import { type AnchorKind, type Comment, UNREACHED } from "../api";
import { TORTOISE } from "./mention";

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
  private there = new Set<string>();                       // with the server, while their box still shows them
  /** What was sent, and nobody heard whether it arrived: the page was left meanwhile. `after`: the newest comment then, null: nobody
   * knew it; `was`: of a wish, the one that the server told of then. Where it isn't known what was there before, the same words may be from before. */
  private sent = new Map<string, { words: string; after: number | null; was?: string }>();
  private newest: number | null = null;
  private wishes = new Map<string, string>();              // what the server tells of each

  /** `who`: the review and the reader, "7.ana": nobody finds another's words. */
  constructor(private who: string, private shelf: Shelf | null) {
    try {
      const v: unknown = JSON.parse(shelf?.getItem(this.name) ?? "{}");
      if (!isObj(v)) return;
      if (isObj(v.texts)) for (const [k, t] of Object.entries(v.texts)) if (typeof t === "string") this.texts.set(k, t);
      if (isObj(v.sent)) for (const [k, s] of Object.entries(v.sent)) if (this.texts.has(k) && isObj(s) && typeof s.words === "string" && (s.after === null || typeof s.after === "number")) this.sent.set(k, { words: s.words, after: s.after, ...(typeof s.was === "string" ? { was: s.was } : {}) });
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
      const boxes = this.open_.filter((b) => this.own(b) && !this.there.has(b.key)).map(({ kind, anchor, asks }) => ({ kind, anchor, ...(asks ? { asks } : {}) }));
      const texts = Object.fromEntries([...this.texts].filter(([k]) => !this.there.has(k)).filter(([k]) => !k.startsWith("new:") || this.open_.some((b) => b.key === k && this.own(b))));
      if (Object.keys(texts).length) this.shelf?.setItem(this.name, JSON.stringify({ boxes, texts, ...(this.sent.size ? { sent: Object.fromEntries(this.sent) } : {}) }));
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
    this.there.delete(key);
    if (this.sent.get(key)?.words !== text.trim()) this.sent.delete(key);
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
    const words = this.texts.get(key)?.trim();
    if (on && words) { this.sent.set(key, { words, after: this.newest, was: this.wishes.get(key) }); this.changed(); } else this.tell();
  }
  /** The server has these words. Their box may show them until the page has them too, and nothing else counts them any more. */
  arrived(key: string, words: string) { if (this.texts.get(key)?.trim() === words) { this.there.add(key); this.sent.delete(key); this.changed(); } }
  /** Whether anything was sent of which nobody knows what became of it. */
  unsure(): boolean { return [...this.sent.keys()].some((k) => !this.away.has(k)); }
  /** What the server has by now of what this reader said: what was sent when the page was left is no draft if it is among it. */
  heard(comments: Comment[], user: string) {
    for (const [key, { words, after }] of [...this.sent]) {
      if (this.away.has(key)) continue;
      const [, how, id] = /^(reply|edit):(\d+)$/.exec(key) ?? [], at = /^(?:new|here):([a-z]+):(.*)$/s.exec(key);
      const is = (c: Comment) => (how === "edit" ? c.id === Number(id) && c.body.trim() === words
        : after !== null && c.id > after && c.author === user && (c.body.trim() === words || c.body.trim() === `@${TORTOISE} ${words}`)
          && (how ? c.parent_id === Number(id) : !!at && c.parent_id === null && c.anchor_kind === at[1] && (JSON.parse(at[2]) as [string, unknown][]).every(([k, x]) => !(k in c.anchor) || c.anchor[k] === x)));
      if (comments.some(is)) this.drop(key);
    }
    this.newest = Math.max(this.newest ?? 0, ...comments.map((c) => c.id));
  }
  /** What the server tells of a wish, and whether it is at it: one that was sent when the page was left is no draft if this is it, and not the same
   * from before. */
  asked(key: string, wish: string, busy: boolean) {
    const now = wish.trim(), sent = this.sent.get(key);
    if (now && !this.away.has(key) && sent?.words === now && (busy || (sent.was !== undefined && sent.was !== now))) this.drop(key);
    this.wishes.set(key, now);
  }

  /** Why these words were refused when they were last sent, wherever their box is shown by then; null: they weren't. */
  refused(key: string): string | null { return this.why.get(key) ?? null; }
  refuse(key: string, why: string | null) {
    if (why === null) this.why.delete(key); else this.why.set(key, why);
    if (why !== null && why !== UNREACHED && this.sent.delete(key)) this.changed();       // it answered, so it hasn't got them
    this.tell();
  }

  /** What everything was refused for is over: nothing says it any more. */
  pardon() { this.why.clear(); this.tell(); }

  /** The replies and edits that are being written, by the comment they are of. */
  answers(): { key: string; to: number }[] {
    return [...this.texts].filter(([k, t]) => t.trim() && !this.there.has(k)).flatMap(([key]) => { const m = /^(?:reply|edit):(\d+)$/.exec(key); return m ? [{ key, to: Number(m[1]) }] : []; });
  }

  /** What was written under keys that begin so. */
  under(start: string): { key: string; text: string }[] {
    return [...this.texts].filter(([k, t]) => k.startsWith(start) && t.trim() && !this.there.has(k)).map(([key, text]) => ({ key, text }));
  }

  /** What the texts under `hereKey` of this kind are about. */
  here(kind: AnchorKind): Anchor[] {
    const pre = `here:${kind}:`;
    return [...this.texts].filter(([k, t]) => k.startsWith(pre) && t.trim() && !this.there.has(k)).flatMap(([k]) => {
      try { return [Object.fromEntries(JSON.parse(k.slice(pre.length)) as [string, unknown][])]; } catch { return []; }
    });
  }

  /** The same with the texts and their keys. */
  on(kind: AnchorKind): { key: string; a: Anchor; text: string }[] {
    return this.here(kind).map((a) => ({ key: hereKey(kind, a), a, text: this.texts.get(hereKey(kind, a))! }));
  }

  /** The server has these words. Others that stand there by now stay. */
  landed(key: string, words: string) { if (this.texts.get(key)?.trim() === words) this.drop(key); }

  /** Sent, or given up. */
  drop(key: string) {
    this.open_ = this.open_.filter((b) => b.key !== key);
    this.texts.delete(key);
    this.why.delete(key);
    this.there.delete(key);
    this.sent.delete(key);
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
