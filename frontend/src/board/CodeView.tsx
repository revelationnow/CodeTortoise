import { Fragment, memo, useId, useMemo, useState } from "react";
import type { Comment } from "../api";
import Comments from "../components/Comments";
import FoldButton from "../components/FoldButton";
import SinkMark from "../components/SinkMark";
import { cut, lineAnchor, onLine } from "../lib/anchors";
import { writtenAbout } from "../lib/about";
import type { Tag } from "../reading/sequence";
import { codeItems, lineKey, type Line, type Side, WINDOW, windowAround } from "./codeRows";
import { type Run, STEP } from "./fold";
import { tokens } from "./highlight";
import type { Annotation } from "./types";
import { useLineKeys } from "./useLineKeys";

interface Props {
  reviewId: number;
  path: string;
  lines: Line[];
  mode: "unified" | "split";
  anns: Annotation[];
  comments: Comment[];
  onComments: () => void;
  focus?: number | null;
  /** Full-file views: render big files as a window around the focus that grows on request. */
  windowed?: boolean;
  /** Changes view: only these runs are shown; folded runs offer to open (fold.ts). */
  runs?: Run[] | null;
  onExpand?: (run: Run, how: "up" | "down" | "all") => void;
  /** Comments made on one changelist's diff are anchored to it. */
  cl?: number | null;
  /** The file's CLs, when it shows them all together: comments made on one CL's diff show too where its text is this one's. */
  cls?: number[];
  /** Rows' CLs by lineKey (spec 2026-10-07-review-reading-phase2 §5): chips, and greyed lines a later CL replaced. */
  tags?: Map<string, Tag>;
  /** A chip was clicked: show that CL alone. */
  onTag?: (cl: number) => void;
  /** Lines can be commented on from the keyboard too (useLineKeys.ts); left out, they take the pointer only. */
  keyboard?: boolean;
  /** The lines (by lineKey) with a comment the reader hasn't sent, whose boxes are open from the start. Given, a new comment keeps
   * its line's text, by which its words find that line again. */
  kept?: ReadonlySet<string>;
}

const ICON = { warn: "⚠ ", ok: "✓ ", info: "ⓘ " } as const;

function Src({ text }: { text: string }) {
  return <>{tokens(text).map((t, i) => (t.cls ? <span key={i} className={`hl-${t.cls}`}>{t.text}</span> : t.text))}</>;
}

function Chip({ tag, onTag }: { tag?: Tag; onTag?: (cl: number) => void }) {
  if (!tag?.chip) return null;
  return (
    <button className="cl-chip" title={`Show CL ${tag.cl} alone`} aria-label={`${tag.label}: show CL ${tag.cl} alone`}
            onClick={(e) => { e.stopPropagation(); onTag?.(tag.cl); }}>
      <span className="long">{tag.label}</span><span className="short">{tag.short}</span>
    </button>
  );
}

/** Code lines (diff or plain) with inline annotations and line comment threads; click a line to comment. */
function CodeView({ reviewId, path, lines, mode, anns, comments, onComments, focus, windowed, runs, onExpand, cl = null, cls, tags, onTag, keyboard = false, kept }: Props) {
  const [opened, setOpened] = useState<Set<string>>(() => new Set(kept));
  const [quiet, setQuiet] = useState<Set<string>>(() => new Set(kept));      // those take no focus: nobody opened them just now
  const at = `${cl}:${path}`, [openedAt, setOpenedAt] = useState(at);
  if (openedAt !== at) {                                   // another diff: boxes opened on the last one's lines would open on this one's and take focus
    setOpenedAt(at);
    setOpened(new Set());
  }
  const mine = useMemo(() => anns.filter((a) => a.path === path), [anns, path]);
  const threads = useMemo(() => {
    const keys = new Set(opened);
    for (const c of comments) {
      if (c.parent_id !== null || c.anchor_kind !== "line") continue;
      const side = c.anchor.side as Side, line = c.anchor.line as number;
      if (onLine(c, path, side, line, cl, cls)) keys.add(lineKey(side, line));
    }
    return keys;
  }, [comments, opened, path, cl, cls]);
  const [extra, setExtra] = useState({ above: 0, below: 0, focus });
  const grow = extra.focus === focus ? extra : { above: 0, below: 0, focus };       // a new focus starts a new window
  const win = useMemo(() => (windowed && !runs ? windowAround(lines, mine, focus ?? null, grow) : { start: 0, end: lines.length }),
                      [windowed, runs, lines, mine, focus, grow]);
  // the changes view draws each shown run, and a control for each folded one
  type Block = { kind: "items"; items: ReturnType<typeof codeItems> } | { kind: "gap"; run: Run };
  const blocks = useMemo<Block[]>(() => (runs ?? [{ kind: "show", start: win.start, end: win.end } as Run]).map((r) =>
    r.kind === "gap" ? { kind: "gap", run: r } : { kind: "items", items: codeItems(lines.slice(r.start, r.end), mode, mine, threads) }),
  [runs, win.start, win.end, lines, mode, mine, threads]);
  // a fold's key: the change after it, which stays as the fold opens from either end, so its buttons keep the focus
  const gapKey = (run: Run) => {
    const next = lines.findIndex((l, i) => i >= run.end && l.t !== "=");
    return `gap:${next}:${blocks.filter((b) => b.kind === "gap" && b.run.end > run.end && (next < 0 || b.run.end <= next)).length}`;
  };
  const more = (side: "above" | "below", n: number) => setExtra({ ...grow, [side]: grow[side] + n });
  const openKey = (key: string) => {
    setOpened((s) => new Set(s).add(key));
    if (quiet.has(key)) setQuiet(new Set([...quiet].filter((k) => k !== key)));
  };
  const open = (side: Side, no: number) => openKey(lineKey(side, no));
  const keysOn = useLineKeys(keyboard, openKey, (key) => setOpened((s) => new Set([...s].filter((k) => k !== key))));
  const uid = useId();
  // the line's number is its button, described by its code: a button around the row would hide the code from a screen reader
  const button = (side: Side, no: number) => keyboard ? {
    role: "button", tabIndex: -1, "data-line": lineKey(side, no), "aria-describedby": `${uid}${lineKey(side, no)}`,
    "aria-label": `Comment on ${side === "old" ? "removed " : ""}line ${no}`,
  } : {};
  const code = (side: Side, no: number) => (keyboard ? { id: `${uid}${lineKey(side, no)}` } : {});
  const plus = <span className="plus" aria-hidden={keyboard || undefined}>＋ comment</span>;

  return (
    <div className="bd-code" {...keysOn}>
      {win.start > 0 && (
        <div className="bd-more-lines">
          <FoldButton icon="up" label={`Show ${Math.min(WINDOW, win.start)} more lines above`} onClick={() => more("above", WINDOW)} />
          <FoldButton icon="top" label={`Show all ${win.start} lines above`} onClick={() => more("above", Infinity)} />
          <span>{win.start} lines above</span>
        </div>
      )}
      {/* one flat list, each item keyed by what it is, not where: a comment box keeps its draft and focus as boxes and folds open
          and shut above it. A thread's key holds its file and CL: a draft must not move to another's line */}
      {blocks.flatMap((blk) => blk.kind === "gap" ? [
        <div key={gapKey(blk.run)} className="bd-gap">
          <FoldButton icon="down" label={`Show ${Math.min(STEP, blk.run.end - blk.run.start)} more lines, downward`} onClick={() => onExpand?.(blk.run, "down")} />
          <FoldButton icon="all" label={`Show all ${blk.run.end - blk.run.start} hidden lines`} onClick={() => onExpand?.(blk.run, "all")} />
          <FoldButton icon="up" label={`Show ${Math.min(STEP, blk.run.end - blk.run.start)} more lines, upward`} onClick={() => onExpand?.(blk.run, "up")} />
          <span>{blk.run.end - blk.run.start} lines hidden</span>
        </div>,
      ] : blk.items.map((it, j) => {
        if (it.kind === "ann")
          return (
            <div key={`ann:${lineKey(it.ann.side, it.ann.line)}:${blk.items.slice(0, j).filter((x) => x.kind === "ann" && x.ann.side === it.ann.side && x.ann.line === it.ann.line).length}`}
                 className={`bd-ann ${it.ann.severity}`}>
              <span className="k">{ICON[it.ann.severity]}{it.ann.title}</span>{it.ann.text}
              {it.ann.field && <> <SinkMark label={it.ann.field} /></>}
            </div>
          );
        if (it.kind === "thread") {
          const text = lines.find((l) => (it.side === "new" ? l.n : l.o) === it.no)?.text, anchor = lineAnchor(path, it.side, it.no, cl);
          return (
            <div key={`thread:${path}:${cl}:${lineKey(it.side, it.no)}`} className="bd-thread" data-thread={keyboard ? lineKey(it.side, it.no) : undefined} onPointerDown={(e) => e.stopPropagation()}>
              {it.beside && <p className="cm-about">on old line {it.no}</p>}
              <Comments reviewId={reviewId} comments={comments} kind="line" anchor={kept && text !== undefined ? { ...anchor, text: cut(text) } : anchor}
                        match={(c) => onLine(c, path, it.side, it.no, cl, cls)} onChange={onComments}
                        autoFocus={opened.has(lineKey(it.side, it.no)) && !quiet.has(lineKey(it.side, it.no))}
                        about={(c) => writtenAbout(c, text)} />
            </div>
          );
        }
        if (it.kind === "line") {
          const l = it.line, tag = tags?.get(lineKey(it.side, it.no));
          return (
            <div key={`line:${lineKey(it.side, it.no)}`} data-n={l.n ?? undefined} onClick={() => open(it.side, it.no)}
                 className={`bd-ln${l.t === "+" ? " a" : l.t === "-" ? " d" : ""}${it.hot ? " hot" : ""}${focus && l.n === focus ? " focus" : ""}${tag?.grey ? " rw" : ""}`}>
              <span className="no" {...button(it.side, it.no)}>{l.n ?? l.o}</span><span className="sg">{l.t === "=" ? "" : l.t}</span>
              <span className="src" {...code(it.side, it.no)}><Src text={l.text} /><Chip tag={tag} onTag={onTag} />{plus}</span>
            </div>
          );
        }
        const { l, r } = it;
        const lt = l?.t === "-" ? tags?.get(lineKey("old", l.o!)) : undefined, rt = r ? tags?.get(lineKey("new", r.n!)) : undefined;
        return (
          <Fragment key={`pair:${lineKey(it.side, it.no)}`}>
            <div data-n={r?.n ?? undefined} onClick={() => open(it.side, it.no)}
                 className={`bd-sbs${it.hot ? " hot" : ""}${focus && r?.n === focus ? " focus" : ""}${rt?.grey ? " rw" : ""}`}>
              {l ? <><span className={`no l${l.t === "-" ? " d" : ""}`} {...(r ? {} : button(it.side, it.no))}>{l.o}</span><span className={`src l${l.t === "-" ? " d" : ""}`} {...(r ? {} : code(it.side, it.no))}><Src text={l.text} /><Chip tag={lt} onTag={onTag} /></span></>
                 : <><span className="no empty" /><span className="src empty" /></>}
              {r ? <><span className={`no r${r.t === "+" ? " a" : ""}`} {...button(it.side, it.no)}>{r.n}</span><span className={`src r${r.t === "+" ? " a" : ""}`} {...code(it.side, it.no)}><Src text={r.text} /><Chip tag={rt} onTag={onTag} />{plus}</span></>
                 : <><span className="no empty" /><span className="src empty">{plus}</span></>}
            </div>
          </Fragment>
        );
      }))}
      {win.end < lines.length && (
        <div className="bd-more-lines">
          <FoldButton icon="down" label={`Show ${Math.min(WINDOW, lines.length - win.end)} more lines below`} onClick={() => more("below", WINDOW)} />
          <FoldButton icon="bottom" label={`Show all ${lines.length - win.end} lines below`} onClick={() => more("below", Infinity)} />
          <span>{lines.length - win.end} lines below</span>
        </div>
      )}
    </div>
  );
}

export default memo(CodeView);
