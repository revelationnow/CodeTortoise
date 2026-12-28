import { createContext, type ReactNode, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { api, type Comment } from "../api";
import { NewComment, Thread } from "../components/Comments";
import { type Box, type Drafts, DraftsContext, draftsOf } from "../lib/drafts";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { type Batch, batchAnchor, cut, type Index, lineOf, rowAnchor, rowKey, shownLine, withFiles } from "./anchors";
import { linesOf, wholeFile } from "./diff";
import type { CodeRow, FileAt, FnAt } from "./types";

/** What a page shows that can be talked about. `base`: every line it has from the start; `changed`: the changed lines of each file, and
 * the first batch that has any; `said`: the words of each batch, by its key, that a comment can stand under. */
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
    const place = ({ kind, anchor: a }: Box) => (kind === "line" ? shownLine(a, files, index) : `${a.key}|${a.text}`);
    return (b: Box) => {
      if (!known.has(b.key)) known.set(b.key, place(b));
      return known.get(b.key)!;
    };
  }, [files, index]);
  const talk = useMemo(() => ({ of, index, drafts, lines, placeOf, whole, functions, load, pending }),
                       [of, index, drafts, lines, placeOf, whole, functions, load, pending]);
  return <TalkContext.Provider value={talk}><DraftsContext.Provider value={drafts}>{children}</DraftsContext.Provider></TalkContext.Provider>;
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
  const { data } = useWs();
  return (
    <>
      {roots.map((root) => (
        <div key={root.id} data-comment={root.id} tabIndex={-1} className="gd-said">
          <Thread root={root} replies={data.comments.filter((c) => c.parent_id === root.id)} reviewId={data.id} onChange={data.loadComments} />
        </div>
      ))}
      {boxes.map((b) => <DraftBox key={b.key} box={b} />)}
    </>
  );
}

/** What a page says of a question to the AI: `about`: what it is about; `more`: what stands under its box. */
export const AskContext = createContext<((b: Box) => { about: string; more: ReactNode }) | null>(null);

/** A box for a new comment. Sent or given up, it gives the focus back to what had it, unless the reader has gone on. */
function DraftBox({ box: b }: { box: Box }) {
  const { data } = useWs(), { of: { said }, drafts } = useTalk(), el = useRef<HTMLDivElement>(null);
  const close = () => {
    const from = drafts.from(b.key), at = document.activeElement;
    const mine = !at || at === document.body || el.current?.contains(at);
    const key = el.current?.closest<HTMLElement>("[data-thread]")?.dataset.thread;
    const line = key && el.current!.closest(".gd-code")?.querySelector<HTMLElement>(`[data-line="${CSS.escape(key)}"]`) || null;
    drafts.drop(b.key);
    if (mine) (from?.isConnected && from.checkVisibility() && from !== document.body ? from : line)?.focus({ preventScroll: true });
  };
  const under = useContext(AskContext)?.(b), known = b.kind === "batch" && said.get(String(b.anchor.key))?.has(String(b.anchor.text));
  useEffect(() => { if (drafts.from(b.key)) el.current!.scrollIntoView({ block: "nearest" }); }, [drafts, b.key]);        // nothing moves when it is all in sight
  return (
    <div ref={el} className="gd-box" data-box={b.key}>
      <NewComment reviewId={data.id} box={b} onChange={data.loadComments} onClose={close} own={() => drafts.own(b)} autoFocus={!!drafts.from(b.key)} about={under?.about} />
      {b.asks && under?.more}
      {known && !b.asks && <p className="muted small">Posted as a comment on this batch. The author sees it when they open this review.</p>}
    </div>
  );
}

/** Talking about these words of a batch: `ask` opens a comment box that begins with `start` under the button that was pressed, where `Under`
 * stands, and nothing scrolls. `ai`: it is a question to the AI. */
export function useAsk(batch: Batch, text: string) {
  const { drafts } = useTalk(), { holder, boxes } = useBoxes(useMemo(() => [`${batch.key}|${cut(text)}`], [batch.key, text]));
  const ask = (start: string, ai = false) => {
    const box = drafts.open("batch", batchAnchor(batch, text), start, holder, document.activeElement as HTMLElement | null, ai);
    const open = [...document.querySelectorAll<HTMLElement>(`[data-asks="${holder}"] .gd-box`)].find((el) => el.dataset.box === box.key);
    open?.querySelector("textarea")?.focus({ preventScroll: true });       // one that was open; a thread above it has a box of its own
  };
  return { ask, holder, boxes };
}

/** What was said about these words, and the boxes open on them; nothing when there is nothing. */
export function Under({ roots, of: { holder, boxes } }: { roots: Comment[]; of: ReturnType<typeof useAsk> }) {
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
