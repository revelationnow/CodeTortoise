import { createContext, type ReactNode, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { api, type Comment } from "../api";
import { NewComment, Thread } from "../components/Comments";
import { Link } from "react-router-dom";
import { type Box, type Drafts, DraftsContext, draftsOf } from "../lib/drafts";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { askOf, batchAnchor, changedIn, cut, type Index, indexRows, lineOf, placesOf, rowAnchor, rowKey, shownLine, spoken, withFiles } from "./anchors";
import { linesOf, wholeFile } from "./diff";
import { useBatchLink } from "./links";
import { spell } from "./text";
import type { ChapterView, CodeRow, FileAt, FnAt, ReadView } from "./types";

/** Something on the page to go to, which a shut row may hold. `row`: a line's key; `text`: the words of the batch a
 * comment is on; `n`: the batch it is in, if any. */
export interface Seek {
  row?: string; id?: string; text?: string; n: number | null;
  find: () => HTMLElement | null;
  then: (el: HTMLElement) => void;
  lost: () => void;
}

/** What a page shows that can be talked about. `base`: every line it has from the start; `changed`: the changed lines of each file, and
 * the first batch that has any; `said`: the words of each batch, by its key, that a comment can stand under. */
export interface Talked {
  files: Record<string, FileAt>; batches: Pick<ChapterView, "n" | "key" | "title">[]; base: Index;
  changed: ReadonlyMap<string, { rows: CodeRow[]; n: number | null }>; said: ReadonlyMap<string, ReadonlySet<string>>;
  /** The guided read, where that is the page. */
  read: ReadView | null;
}
interface FileText { before: string[]; after: string[]; functions: FnAt[] }

interface Talk {
  of: Talked; index: Index; drafts: Drafts;
  /** The root comments on each line, by its key. */
  lines: ReadonlyMap<string, Comment[]>;
  placeOf: (b: Box) => string | null;
  seek: Seek | null;
  /** How far the search for it has gone: 1 opens the rows that hold it, 2 also "All changes in this batch". */
  reach: number;
  go: (s: Seek) => void;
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
  if (!t) throw new Error("useTalk outside the guided page");
  return t;
}
/** The guided read whose page this is on. */
export function useRead(): ReadView {
  const { read } = useTalk().of;
  if (!read) throw new Error("outside the guided page");
  return read;
}

const NO_FNS: FnAt[] = [];
const ofRead = (view: ReadView): Talked => ({
  files: view.files, batches: view.chapters, base: indexRows(view), changed: changedIn(view), read: view,
  said: new Map([...view.chapters, ...view.unlisted].map((ch) => [ch.key, spoken(ch)])) });
/** The comments of the guided page. */
export function ReadTalk({ view, children }: { view: ReadView; children: ReactNode }) {
  return <TalkProvider of={useMemo(() => ofRead(view), [view])}>{children}</TalkProvider>;
}

/** The chapter that a row stands in; null: the page's opening or end. */
export const ChapterContext = createContext<ChapterView | null>(null);

/** Whether a row that opens has to, for what is looked for. */
export function useWanted(has: ((s: Seek) => boolean) | undefined, level = 1): boolean {
  const talk = useContext(TalkContext), ch = useContext(ChapterContext), s = talk?.seek;
  return !!s && !!has && talk.reach >= level && (s.n === null || s.n === ch?.n) && has(s);
}

/** The comments, drafts and searches of a page of batches, for everything on it. */
export function TalkProvider({ of, children }: { of: Talked; children: ReactNode }) {
  const { data } = useWs(), user = useViewer()?.user ?? "";
  const drafts = useMemo(() => draftsOf(data.id, user), [data.id, user]);
  useLayoutEffect(() => { drafts.tidy(); }, [drafts]);
  const { files, base, changed, said } = of;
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
    const place = ({ kind, anchor: a }: Box) => {
      if (kind !== "line") return `${a.key}|${a.text}`;
      const line = shownLine(a, files, index);       // a question's box stands under the question, though it goes on a line
      return line !== null && said.get(String(a.batch))?.has(String(a.question)) ? `${a.batch}|${a.question}` : line;
    };
    return (b: Box) => {
      if (!known.has(b.key)) known.set(b.key, place(b));
      return known.get(b.key)!;
    };
  }, [files, said, index]);
  const [{ seek, reach }, look] = useState<{ seek: Seek | null; reach: number }>({ seek: null, reach: 0 });
  const go = useCallback((s: Seek) => look({ seek: s, reach: 0 }), []);
  useLayoutEffect(() => {                                  // after every draw of a search: what it opened has been drawn with it
    if (!seek) return;
    const el = seek.find();
    if (!el && reach < 2) { look({ seek, reach: reach + 1 }); return; }
    look({ seek: null, reach: 0 });
    if (el) seek.then(el); else seek.lost();
  }, [seek, reach]);
  const talk = useMemo(() => ({ of, index, drafts, lines, placeOf, seek, reach, go, whole, functions, load, pending }),
                       [of, index, drafts, lines, placeOf, seek, reach, go, whole, functions, load, pending]);
  return <TalkContext.Provider value={talk}><DraftsContext.Provider value={drafts}>{children}</DraftsContext.Provider></TalkContext.Provider>;
}

/** The first of these elements that isn't in a shut row. */
export const seen = (selector: string, n: number | null): HTMLElement | null =>
  [...(document.getElementById(n === null ? "gd" : `batch-${n}`)?.querySelectorAll<HTMLElement>(selector) ?? [])].find((el) => el.checkVisibility()) ?? null;
/** Brings an element to the middle of the window; one that is about as high as that, or higher, to its first line, which says what it is. */
export const bring = (el: HTMLElement) => el.scrollIntoView({ block: el.offsetHeight > window.innerHeight * 0.7 ? "start" : "center" });
/** The same, and the focus to it. */
export const show = (el: HTMLElement) => { bring(el); el.focus({ preventScroll: true }); };
export const lineSelector = (key: string) => `.gd-line[data-key="${CSS.escape(key)}"]`;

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

/** The drafts no part of the page has a place for. */
export function useUnplaced(): Box[] {
  const { drafts, placeOf } = useTalk();
  const keys = useSyncExternalStore(drafts.subscribe, () => drafts.unplaced(placeOf).map((b) => b.key).join("\n"));
  return useMemo(() => drafts.boxes().filter((b) => keys.split("\n").includes(b.key)), [drafts, keys]);
}

/** Threads and open boxes at one place. `after`: what a thread offers once it is resolved; `above`: what stands over one. */
export function Threads({ roots, boxes, after, above }:
  { roots: Comment[]; boxes: Box[]; after?: (root: Comment) => ReactNode; above?: (root: Comment) => ReactNode }) {
  const { data } = useWs();
  return (
    <>
      {roots.map((root) => (
        <div key={root.id} data-comment={root.id} tabIndex={-1} className="gd-said">
          {above?.(root)}
          <Thread root={root} replies={data.comments.filter((c) => c.parent_id === root.id)} reviewId={data.id} onChange={data.loadComments}
                  after={root.resolved ? after?.(root) : undefined} />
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
  const on = useLineName(b.anchor), under = useContext(AskContext)?.(b), asks = !!(b.anchor.question || (b.kind === "batch" && said.get(String(b.anchor.key))?.has(String(b.anchor.text))));
  useEffect(() => { if (drafts.from(b.key)) el.current!.scrollIntoView({ block: "nearest" }); }, [drafts, b.key]);        // nothing moves when it is all in sight
  return (
    <div ref={el} className="gd-box" data-box={b.key} data-question={b.anchor.question ? "" : undefined}>
      <NewComment reviewId={data.id} box={b} onChange={data.loadComments} onClose={close} own={() => drafts.own(b)} autoFocus={!!drafts.from(b.key)} about={under?.about} />
      {b.asks && under?.more}
      {asks && !b.asks && (
        <p className="muted small">Posted as a comment on {b.kind === "line" ? on ?? "its line" : "this batch"}. The author sees it when they open this review.</p>)}
    </div>
  );
}

/** The line a comment or a draft is on, by name, and where one that asks something stands under its words, a link to it; null: the page has
 * no such line. `id`: the comment's. */
function useLineName(a: Comment["anchor"], id?: number): ReactNode {
  const { of: { files, read }, index } = useTalk(), to = useBatchLink(), key = shownLine(a, files, index);
  if (key === null) return null;
  const [path, , no] = key.split("|"), name = `${spell(path.split("/").at(-1)!)}, line ${no}`;
  if (id !== undefined) return <Link to={to(index.get(key)!.n, `line-comment-${id}`)}>{name}</Link>;
  const ch = read?.chapters.find((c) => c.key === a.batch);
  const at = ch && [...ch.questions, ...placesOf(ch)].map((x) => x.at).find((x) => {
    const of = x ? askOf(ch, x) : null;
    return of?.row && cut(of.text) === a.question && rowKey(of.row.path, of.row.row) === key;
  });
  return ch && at ? <Link to={to(ch.n, `line-${at}`)}>{name}</Link> : name;
}

function OnLine({ root }: { root: Comment }) {
  const name = useLineName(root.anchor, root.id);
  return root.anchor_kind === "line" && name ? <p className="cm-about">on {name}</p> : null;
}

/** Asking the author about these words of a batch: `ask` opens a comment box that begins with `start` under the button that was pressed,
 * where `Under` stands, and nothing scrolls. The comment goes on the line `at`, else on the batch. `ai`: it is a question to the AI. */
export function useAsk(ch: Pick<ChapterView, "key" | "title">, text: string, at: { path: string; row: CodeRow } | null = null) {
  const { of: { files }, drafts } = useTalk(), { holder, boxes } = useBoxes(useMemo(() => [`${ch.key}|${cut(text)}`], [ch.key, text]));
  const ask = (start: string, ai = false) => {
    const from = document.activeElement as HTMLElement | null;
    const box = at ? drafts.open("line", { ...rowAnchor(at.path, at.row, files), question: cut(text), batch: ch.key }, start, holder, from, ai)
      : drafts.open("batch", batchAnchor(ch, text), start, holder, from, ai);
    const open = [...document.querySelectorAll<HTMLElement>(`[data-asks="${holder}"] .gd-box`)].find((el) => el.dataset.box === box.key);
    open?.querySelector("textarea")?.focus({ preventScroll: true });       // one that was open; a thread above it has a box of its own
  };
  return { ask, holder, boxes };
}

/** What was asked about these words, on the batch or on a line, and the boxes open on them; nothing when there is nothing. */
export function Under({ roots, of: { holder, boxes } }: { roots: Comment[]; of: ReturnType<typeof useAsk> }) {
  return roots.length || boxes.length ? <div className="gd-talk" data-asks={holder}><Threads roots={roots} boxes={boxes} above={(c) => <OnLine root={c} />} /></div> : null;
}

/** A line's own box, opened or, when nothing was written in it, shut. */
export function useLineBox(path: string, holder: number) {
  const { of: { files }, drafts, placeOf } = useTalk();
  const plain = (key: string) => drafts.boxes().find((b) => b.kind === "line" && !b.anchor.question && placeOf(b) === key);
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

/** The comments and ticks, and the `marks` of a page that shows them, again when the reader comes back to the window; one that fails is asked
 * for the next time. */
export function useFresh(marks: boolean) {
  const { loadComments, loadTicks, loadMarks } = useWs().data;
  useEffect(() => {
    const back = () => { void Promise.allSettled([loadComments(), loadTicks(), marks && loadMarks()]); };
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, [marks, loadComments, loadTicks, loadMarks]);
}
