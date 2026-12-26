import { createContext, type ReactNode, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { Comment } from "../api";
import { NewComment, Thread } from "../components/Comments";
import { type Box, type Drafts, DraftsContext, draftsOf } from "../lib/drafts";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { aboutBatch, batchAnchor, cut, type Index, indexRows, rowAnchor, rowKey, shownLine } from "./anchors";
import type { ChapterView, CodeRow, ReadView } from "./types";

/** Something on the page to go to, which a shut row may hold. `row`: a line's key; `text`: the words of the batch a
 * comment is on; `n`: the batch it is in, if any. */
export interface Seek {
  row?: string; id?: string; text?: string; n: number | null;
  find: () => HTMLElement | null;
  then: (el: HTMLElement) => void;
  lost: () => void;
}

interface Talk {
  view: ReadView; index: Index; drafts: Drafts;
  /** The root comments on each line, by its key. */
  lines: ReadonlyMap<string, Comment[]>;
  placeOf: (b: Box) => string | null;
  seek: Seek | null;
  /** How far the search for it has gone: 1 opens the rows that hold it, 2 also "All changes in this batch". */
  reach: number;
  go: (s: Seek) => void;
}

const TalkContext = createContext<Talk | null>(null);
export function useTalk(): Talk {
  const t = useContext(TalkContext);
  if (!t) throw new Error("useTalk outside the guided page");
  return t;
}
/** The chapter that a row stands in; null: the page's opening or end. */
export const ChapterContext = createContext<ChapterView | null>(null);

/** Whether a row that opens has to, for what is looked for. */
export function useWanted(has: ((s: Seek) => boolean) | undefined, level = 1): boolean {
  const talk = useContext(TalkContext), ch = useContext(ChapterContext), s = talk?.seek;
  return !!s && !!has && talk.reach >= level && (s.n === null || s.n === ch?.n) && has(s);
}

/** The comments, drafts and searches of the guided page, for everything on it. */
export function TalkProvider({ view, children }: { view: ReadView; children: ReactNode }) {
  const { data } = useWs(), user = useViewer()?.user ?? "";
  const drafts = useMemo(() => draftsOf(data.id, user), [data.id, user]);
  useLayoutEffect(() => { drafts.tidy(); }, [drafts]);
  const index = useMemo(() => indexRows(view), [view]);
  const lines = useMemo(() => {
    const at = new Map<string, Comment[]>();
    for (const c of data.comments) {
      const key = c.parent_id === null && c.anchor_kind === "line" ? shownLine(c.anchor, view.files, index) : null;
      if (key !== null) at.set(key, [...(at.get(key) ?? []), c]);
    }
    return at;
  }, [data.comments, view, index]);
  const placeOf = useMemo(() => {
    const known = new Map<string, string | null>();
    return (b: Box) => {
      if (!known.has(b.key)) known.set(b.key, b.kind === "line" ? shownLine(b.anchor, view.files, index) : `${b.anchor.key}|${b.anchor.text}`);
      return known.get(b.key)!;
    };
  }, [view, index]);
  const [{ seek, reach }, look] = useState<{ seek: Seek | null; reach: number }>({ seek: null, reach: 0 });
  const go = useCallback((s: Seek) => look({ seek: s, reach: 0 }), []);
  useLayoutEffect(() => {                                  // after every draw of a search: what it opened has been drawn with it
    if (!seek) return;
    const el = seek.find();
    if (!el && reach < 2) { look({ seek, reach: reach + 1 }); return; }
    look({ seek: null, reach: 0 });
    if (el) seek.then(el); else seek.lost();
  }, [seek, reach]);
  const talk = useMemo(() => ({ view, index, drafts, lines, placeOf, seek, reach, go }), [view, index, drafts, lines, placeOf, seek, reach, go]);
  return <TalkContext.Provider value={talk}><DraftsContext.Provider value={drafts}>{children}</DraftsContext.Provider></TalkContext.Provider>;
}

/** The first of these elements that isn't in a shut row. */
export const seen = (selector: string, n: number | null): HTMLElement | null =>
  [...(document.getElementById(n === null ? "gd" : `batch-${n}`)?.querySelectorAll<HTMLElement>(selector) ?? [])].find((el) => el.checkVisibility()) ?? null;
/** Brings an element to the middle of the window and the focus to it. */
export const show = (el: HTMLElement) => { el.scrollIntoView({ block: "center" }); el.focus({ preventScroll: true }); };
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
  const keys = useSyncExternalStore(drafts.subscribe, () => drafts.boxesIn(holder, placeOf).map((b) => b.key).join("\n"));
  return { holder, boxes: useMemo(() => drafts.boxes().filter((b) => keys.split("\n").includes(b.key)), [drafts, keys]) };
}

/** The drafts no part of the page has a place for. */
export function useUnplaced(): Box[] {
  const { drafts, placeOf } = useTalk();
  const keys = useSyncExternalStore(drafts.subscribe, () => drafts.unplaced(placeOf).map((b) => b.key).join("\n"));
  return useMemo(() => drafts.boxes().filter((b) => keys.split("\n").includes(b.key)), [drafts, keys]);
}

/** Threads and open boxes at one place. `after`: what a thread offers once it is resolved. */
export function Threads({ roots, boxes, after }: { roots: Comment[]; boxes: Box[]; after?: (root: Comment) => ReactNode }) {
  const { data } = useWs();
  return (
    <>
      {roots.map((root) => (
        <div key={root.id} data-comment={root.id} tabIndex={-1} className="gd-said">
          <Thread root={root} replies={data.comments.filter((c) => c.parent_id === root.id)} reviewId={data.id} onChange={data.loadComments}
                  after={root.resolved ? after?.(root) : undefined} />
        </div>
      ))}
      {boxes.map((b) => <DraftBox key={b.key} box={b} />)}
    </>
  );
}

/** A box for a new comment. Sent or given up, it gives the focus back to what had it, unless the reader has gone on. */
function DraftBox({ box: b }: { box: Box }) {
  const { data } = useWs(), { drafts } = useTalk(), el = useRef<HTMLDivElement>(null);
  const close = () => {
    const from = drafts.from(b.key), at = document.activeElement;
    const mine = !at || at === document.body || el.current?.contains(at);
    const line = el.current?.closest<HTMLElement>("[data-thread]")?.previousElementSibling?.querySelector<HTMLElement>("[data-line]");
    drafts.drop(b.key);
    if (mine) (from?.isConnected && from.checkVisibility() && from !== document.body ? from : line)?.focus({ preventScroll: true });
  };
  return (
    <div ref={el} className="gd-box">
      <NewComment reviewId={data.id} box={b} onChange={data.loadComments} onClose={close} own={() => drafts.own(b)} autoFocus={!!drafts.from(b.key)} />
      {!!(b.anchor.question || (b.kind === "batch" && b.anchor.text)) && (
        <p className="muted small">Everyone who opens this review can read it here. Nobody is sent a message.</p>)}
    </div>
  );
}

/** What was said on these words of a batch, and the boxes open on them; nothing when there is nothing. */
export function SaidOn({ ch, text }: { ch: ChapterView; text: string }) {
  const { data } = useWs(), { boxes } = useBoxes(useMemo(() => [`${ch.key}|${cut(text)}`], [ch.key, text])), on = aboutBatch(ch, text);
  const roots = data.comments.filter((c) => c.parent_id === null && on(c));
  return roots.length || boxes.length ? <div className="gd-talk"><Threads roots={roots} boxes={boxes} /></div> : null;
}

/** Opens a comment box that begins with `start`: on the line `at`, else on the batch. `within`: the element to find the line in, which other
 * places of the chapter can show too. */
export function useAsk() {
  const { view, drafts, go } = useTalk();
  return (ch: ChapterView, text: string, start: string, at: { path: string; row: CodeRow } | null = null, within = "") => {
    const from = document.activeElement as HTMLElement | null;
    const onBatch = () => { drafts.open("batch", batchAnchor(ch, text), start, undefined, from); };
    if (!at) { onBatch(); return; }
    const key = rowKey(at.path, at.row), n = ch.n > 0 ? ch.n : null;
    go({ row: key, n, find: () => seen(`${within && `#${within} `}${lineSelector(key)}`, n), lost: onBatch, then: (el) => {
      el.scrollIntoView({ block: "center" });
      const holder = Number(el.closest<HTMLElement>("[data-holder]")!.dataset.holder);
      drafts.open("line", { ...rowAnchor(at.path, at.row, view.files), question: cut(text), batch: ch.key }, start, holder, from);
    } });
  };
}

/** A line's own box, opened or, when nothing was written in it, shut. */
export function useLineBox(path: string, holder: number) {
  const { view, drafts, placeOf } = useTalk();
  const plain = (key: string) => drafts.boxes().find((b) => b.kind === "line" && !b.anchor.question && placeOf(b) === key);
  return {
    toggle: (row: CodeRow, from: HTMLElement | null, force = false) => {
      const was = plain(rowKey(path, row));
      if (was && !force && !drafts.own(was)) { drafts.drop(was.key); return; }
      drafts.open("line", was?.anchor ?? rowAnchor(path, row, view.files), "", holder, from);
    },
    shut: (key: string) => { for (const b of drafts.boxes()) if (placeOf(b) === key && !drafts.text(b.key)?.trim()) drafts.drop(b.key); },
  };
}

/** The comments, marks and ticks again when the reader comes back to the window; one that fails is asked for the next time. */
export function useFresh() {
  const { loadComments, loadTicks, loadMarks } = useWs().data;
  useEffect(() => {
    const back = () => { void Promise.allSettled([loadComments(), loadTicks(), loadMarks()]); };
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, [loadComments, loadTicks, loadMarks]);
}
