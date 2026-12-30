import { createContext, type ReactNode, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useLocation } from "react-router-dom";
import { api, type Comment } from "../api";
import { answersTo, NewComment, Thread } from "../components/Comments";
import { type Box, type Drafts, DraftsContext, draftsOf } from "../lib/drafts";
import { useViewer } from "../viewer";
import { useHeard } from "../lib/useHeard";
import { mentionsAi, TORTOISE } from "../lib/mention";
import { panelOf, reveal } from "../lib/reveal";
import { commentOf } from "../slides/places";
import { useModel } from "../slides/useModel";
import { useWs } from "../workspace/context";
import { type Batch, batchAnchor, type Index, lineOf, rowAnchor, rowKey, shownLine, topicIn, withFiles } from "./anchors";
import { linesOf, wholeFile } from "./diff";
import type { CodeRow, FileAt, FnAt } from "./types";

/** What a page shows that can be talked about. `base`: every line it has from the start; `changed`: the changed lines of each file, and
 * the first batch that has any; `said`: the topics of each batch, by its key, that a comment can stand under. */
export interface Talked {
  files: Record<string, FileAt>; base: Index;
  changed: ReadonlyMap<string, { rows: CodeRow[]; n: number | null }>; said: ReadonlyMap<string, ReadonlySet<string>>;
}
interface FileText { before: string[]; after: string[]; functions: FnAt[] }

interface Talk {
  of: Talked; index: Index; drafts: Drafts;
  /** The root comments on each line, by its key. */
  lines: ReadonlyMap<string, Comment[]>;
  placeOf: (b: Box) => string | null;
  /** A changed file's lines, all of them; null: its text couldn't be had, or isn't that of the read. `load` asks for it. */
  whole: (path: string) => CodeRow[] | null | undefined;
  /** Every function of a file whose text is here, else those the page came with. */
  functions: (path: string) => FnAt[];
  load: (path: string) => void;
  /** A file's text is on its way that a comment may be on. */
  pending: boolean;
  /** The reader's own comment is with the server: it comes into sight with the list, and so does the AI's answer to it. */
  sent: (c: Comment) => void;
  /** A box has gone: the panel is where the reader left it. */
  settle: () => void;
}

const TalkContext = createContext<Talk | null>(null);
export function useTalk(): Talk {
  const t = useContext(TalkContext);
  if (!t) throw new Error("useTalk outside a page that is talked on");
  return t;
}
const NO_FNS: FnAt[] = [];
/** The comments and drafts of a page of batches, for everything on it. */
export function TalkProvider({ of, children }: { of: Talked; children: ReactNode }) {
  const { data } = useWs(), user = useViewer()?.user ?? "";
  const drafts = useMemo(() => draftsOf(data.id, user), [data.id, user]);
  useLayoutEffect(() => { drafts.tidy(); }, [drafts]);
  useHeard(data, drafts, user);
  const { files, base, changed } = of;
  const [texts, setTexts] = useState<ReadonlyMap<string, FileText | null>>(() => new Map()), sent = useRef(new Set<string>());
  const load = useCallback((path: string) => {
    if (sent.current.has(path)) return;
    sent.current.add(path);
    api.fileFunctions(data.id, files[path]?.depot ?? path).then((f) => ({ before: linesOf(f.before), after: linesOf(f.after), functions: f.functions ?? NO_FNS }), () => null)
      .then((t) => setTexts((was) => new Map(was).set(path, t)));
  }, [data.id, files]);
  const made = useRef(new WeakMap<object, { of: unknown; rows: CodeRow[] | null }>());       // the next file's text is no reason to do these again
  const wholes = useMemo(() => new Map([...texts].map(([path, t]) => {
    const own = changed.get(path);
    if (!own || !t) return [path, null] as const;
    if (made.current.get(t)?.of !== own) made.current.set(t, { of: own, rows: wholeFile(own.rows, t.before, t.after) });
    return [path, made.current.get(t)!.rows] as const;
  })), [texts, changed]);
  const whole = useCallback((path: string) => wholes.get(path), [wholes]);
  const functions = useCallback((path: string) => (wholes.get(path) && texts.get(path)?.functions.length ? texts.get(path)!.functions : files[path]?.functions ?? NO_FNS), [wholes, texts, files]);
  const index = useMemo(() => withFiles(base, new Map([...wholes].filter(([, rows]) => rows)
    .map(([path]) => [path, { after: texts.get(path)!.after, n: changed.get(path)!.n }]))), [base, wholes, texts, changed]);
  // what was said on a line that only a file's whole diff has: that file is asked for
  const wants = useMemo(() => [...new Set([...data.comments.filter((c) => c.parent_id === null && c.anchor_kind === "line"), ...drafts.boxes().filter((b) => b.kind === "line")]
    .map((c) => lineOf(c.anchor, files)).filter((key): key is string => !!key && !base.has(key))
    .map((key) => key.replace(/\|(old|new)\|\d+$/, "")).filter((path) => changed.has(path)))], [data.comments, drafts, files, base, changed]);
  useEffect(() => { wants.forEach(load); }, [wants, load]);
  const pending = wants.some((path) => !texts.has(path));
  const lines = useMemo(() => {
    const at = new Map<string, Comment[]>();
    for (const c of data.comments) {
      const key = c.parent_id === null && c.anchor_kind === "line" ? shownLine(c.anchor, files, index) : null;
      if (key !== null) at.set(key, [...(at.get(key) ?? []), c]);
    }
    return at;
  }, [data.comments, files, index]);
  const placeOf = useMemo(() => {
    const known = new Map<string, string | null>();
    const place = ({ kind, anchor: a }: Box) => (kind === "line" ? shownLine(a, files, index) : kind === "point" ? String(a.key) : `${a.key}|${topicIn(a.text)}`);
    return (b: Box) => {
      if (!known.has(b.key)) known.set(b.key, place(b));
      return known.get(b.key)!;
    };
  }, [files, index]);
  const own = useOwn(data.comments);
  const talk = useMemo(() => ({ of, index, drafts, lines, placeOf, whole, functions, load, pending, ...own }),
                       [of, index, drafts, lines, placeOf, whole, functions, load, pending, own]);
  return <TalkContext.Provider value={talk}><DraftsContext.Provider value={drafts}>{children}</DraftsContext.Provider></TalkContext.Provider>;
}

const typing = () => document.activeElement instanceof HTMLTextAreaElement;
/** What the reader has just said or asked comes into sight when the list has it. The answer of the AI does too, if they asked, unless they write
 * by then or have scrolled elsewhere. Nothing else that comes moves anything. */
function useOwn(comments: Comment[]): Pick<Talk, "sent" | "settle"> {
  const said = useRef<{ id: number; from: Element | null } | null>(null);
  const waits = useRef<{ root: number; id: number; box: HTMLElement; top: number } | null>(null);
  useLayoutEffect(() => {
    const mine = said.current && comments.find((c) => c.id === said.current!.id);
    if (mine) {
      const { from } = said.current!, find = (id: number) => { const all = [...document.querySelectorAll<HTMLElement>(`[data-c="${id}"]`)].filter((e) => e.checkVisibility()); return all.find((e) => from?.contains(e)) ?? all[0]; };
      said.current = null;
      const el = find(mine.id), last = comments.filter((c) => c.id > mine.id && c.parent_id === (mine.parent_id ?? mine.id) && c.author === TORTOISE).at(-1), box = el && panelOf(el);
      if (el) reveal(mine.parent_id === null ? el.closest(".thread") ?? el : el, (last && find(last.id)) || (mine.parent_id === null ? undefined : el));
      box?.dispatchEvent(new Event("scroll"));             // where it is now is where the reader is
      waits.current = box && mentionsAi(mine.body) ? { root: mine.parent_id ?? mine.id, id: mine.id, box, top: box.scrollTop } : null;
    }
    const w = waits.current, answer = w && comments.find((c) => c.parent_id === w.root && c.id > w.id && c.author === TORTOISE && !c.ai_meta?.pending);
    if (!w || !answer) return;
    waits.current = null;
    const el = [...w.box.querySelectorAll<HTMLElement>(`[data-c="${answer.id}"]`)].find((e) => e.checkVisibility());
    if (el && w.box.isConnected && !typing() && Math.abs(w.box.scrollTop - w.top) < 2) { reveal(el); w.box.dispatchEvent(new Event("scroll")); }
  }, [comments]);
  return useMemo(() => ({
    sent: (c) => { said.current = { id: c.id, from: document.activeElement?.closest(".gd-code, .sl-topic, .sl-card, .sl-comments") ?? null }; },
    settle: () => { const w = waits.current; if (w) requestAnimationFrame(() => { w.top = w.box.scrollTop; }); },
  }), []);
}

/** The open boxes that stand in this part of the page, which shows `places`. */
export function useBoxes(places: readonly string[]): { holder: number; boxes: Box[] } {
  const { drafts, placeOf } = useTalk(), [holder, setHolder] = useState(0);
  const mine = useRef(0);
  useLayoutEffect(() => {
    mine.current ||= drafts.next();
    setHolder(mine.current);
    return drafts.hold(places, mine.current).release;
  }, [drafts, places]);
  const keys = useSyncExternalStore(drafts.subscribe, () => drafts.boxesIn(holder, placeOf).map((b) => `${b.asks ? "?" : "."}${b.key}`).join("\n"));
  return { holder, boxes: useMemo(() => drafts.boxes().filter((b) => keys.split("\n").some((k) => k.slice(1) === b.key)), [drafts, keys]) };
}

/** Threads and open boxes at one place. */
export function Threads({ roots, boxes }: { roots: Comment[]; boxes: Box[] }) {
  const { data } = useWs(), { sent } = useTalk(), asked = commentOf(useLocation().hash.slice(1));
  return (
    <>
      {roots.map((root) => (
        <div key={root.id} data-comment={root.id} tabIndex={-1} className="gd-said">
          <Thread root={root} replies={answersTo(root, data.comments)} reviewId={data.id} onChange={data.loadComments} onSent={sent}
                  asked={asked !== null && data.comments.some((c) => c.id === asked && (c.parent_id ?? c.id) === root.id)} />
        </div>
      ))}
      {boxes.map((b) => <DraftBox key={b.key} box={b} />)}
    </>
  );
}

/** What a page says of a question to the AI: `about`: what it is about; `more`: what stands under its box;
 * `names`: what stands under any box there, also one that asks nothing. */
export const AskContext = createContext<((b: Box) => { about: string; more: ReactNode; names?: ReactNode }) | null>(null);

/** A box for a new comment. Sent or given up, it gives the focus back to what had it, unless the reader has gone on. */
function DraftBox({ box: b }: { box: Box }) {
  const { data } = useWs(), { of: { said }, drafts, sent, settle } = useTalk(), ai = useModel(), el = useRef<HTMLDivElement>(null);
  const [fresh] = useState(() => drafts.fresh(b.key));
  const close = () => {
    const from = drafts.from(b.key), at = document.activeElement;
    const mine = !at || at === document.body || el.current?.contains(at);
    const key = el.current?.closest<HTMLElement>("[data-thread]")?.dataset.thread;
    const line = key && el.current!.closest(".gd-code")?.querySelector<HTMLElement>(`[data-line="${CSS.escape(key)}"]`) || null;
    drafts.drop(b.key);
    if (mine) (from?.isConnected && from.checkVisibility() && from !== document.body ? from : line)?.focus({ preventScroll: true });
    settle();
  };
  const turn = (asks: boolean) => { turned.current = true; drafts.turn(b.key, asks); el.current!.querySelector("textarea")!.focus({ preventScroll: true }); }, turned = useRef(false);
  const under = useContext(AskContext)?.(b), known = b.kind === "batch" && said.get(String(b.anchor.key))?.has(topicIn(b.anchor.text));
  useEffect(() => { drafts.drawn(b.key); if (fresh || turned.current) reveal(el.current!); }, [drafts, b.key, b.asks, fresh]);
  return (
    <div ref={el} className="gd-box" data-box={b.key}>
      <NewComment reviewId={data.id} box={b} onChange={data.loadComments} onClose={close} own={() => drafts.own(b)} autoFocus={fresh} about={under?.about}
                  onSent={sent} onTurn={b.kind === "line" && ai ? turn : undefined} />
      {b.asks && under?.more}
      {under?.names}
      {known && !b.asks && <p className="muted small">Posted as a comment on this batch. The author sees it when they open this review.</p>}
    </div>
  );
}

/** Talking about these words of a batch: `ask` opens a comment box that begins with `start` under the button that was pressed, where `Under`
 * stands, and nothing scrolls. `ai`: it is a question to the AI. */
export const useAsk = (batch: Batch, text: string) => useAskOn("batch", batchAnchor(batch, text), `${batch.key}|${topicIn(text)}`);
/** The same about one of the creator's points. */
export const useAskPoint = (batch: Batch, key: string, title: string) => useAskOn("point", { ...batchAnchor(batch, title), key }, key);

function useAskOn(kind: "batch" | "point", anchor: Record<string, unknown>, place: string) {
  const { drafts } = useTalk(), { holder, boxes } = useBoxes(useMemo(() => [place], [place]));
  const ask = (start: string, ai = false) => {
    const box = drafts.open(kind, boxes[0]?.anchor ?? anchor, start, holder, document.activeElement as HTMLElement | null, ai);
    const open = [...document.querySelectorAll<HTMLElement>(`[data-asks="${holder}"] .gd-box`)].find((el) => el.dataset.box === box.key);
    open?.querySelector("textarea")?.focus({ preventScroll: true });       // one that was open; a thread above it has a box of its own
  };
  return { ask, holder, boxes };
}

/** What was said about these words, and the boxes open on them; nothing when there is nothing. */
export function Under({ roots, of: { holder, boxes } }: { roots: Comment[]; of: ReturnType<typeof useAskOn> }) {
  return roots.length || boxes.length ? <div className="gd-talk" data-asks={holder}><Threads roots={roots} boxes={boxes} /></div> : null;
}

/** A line's own box, opened or, when nothing was written in it, shut. */
export function useLineBox(path: string, holder: number) {
  const { of: { files }, drafts, placeOf } = useTalk();
  const plain = (key: string) => drafts.boxes().find((b) => b.kind === "line" && placeOf(b) === key);
  return {
    /** `ai`: a question to the AI. */
    toggle: (row: CodeRow, from: HTMLElement | null, force = false, ai?: boolean) => {
      const was = plain(rowKey(path, row));
      if (was && !force && !drafts.own(was)) { drafts.drop(was.key); return; }
      drafts.open("line", was?.anchor ?? rowAnchor(path, row, files), "", holder, from, ai);
    },
    shut: (key: string) => { for (const b of drafts.boxes()) if (placeOf(b) === key && !drafts.text(b.key)?.trim()) drafts.drop(b.key); },
  };
}

/** The comments and ticks again when the reader comes back to the window; one that fails is asked for the next time. */
export function useFresh() {
  const { loadComments, loadTicks } = useWs().data;
  useEffect(() => {
    const back = () => { void Promise.allSettled([loadComments(), loadTicks()]); };
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, [loadComments, loadTicks]);
}
