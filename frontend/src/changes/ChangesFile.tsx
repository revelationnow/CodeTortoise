import { useContext, useEffect, useMemo, useRef, useState } from "react";
import { type Comment, errorText, type PerCl } from "../api";
import CodeView from "../board/CodeView";
import { type Line, lineKey, type Side, WINDOW, windowAround } from "../board/codeRows";
import DiffModes, { type DiffMode } from "../board/DiffModes";
import { expandRange, foldRuns, type Range } from "../board/fold";
import { loadViewerView, type ViewerView } from "../board/prefs";
import type { Annotation } from "../board/types";
import { useDiffMode } from "../board/useDiffMode";
import { isChange, useEnsureSource, useSources } from "../board/useSources";
import Comments from "../components/Comments";
import { OffDiff } from "../components/ListedThreads";
import { sameLine } from "../lib/about";
import { DraftsContext } from "../lib/drafts";
import type { ReviewData } from "../workspace/useReview";
import { actionOf, clDiff, commentsAt, type FileAt, offDiff, sharedFolder, threadRows, tickKey } from "./changes";
import Unsent from "./Unsent";

const NO_ANNS: Annotation[] = [];                          // one array, so the code view is not drawn again for it

/** One file as one changelist changed it: Viewed, which goes on to the next file (`onNext`; null after the last), how the
 * diff is shown, the diff and its comments. */
export default function ChangesFile({ data, at, onNext }: { data: ReviewData; at: FileAt; onNext: (() => void) | null }) {
  const files = data.files ?? [], file = files.find((f) => f.depot === at.depot)!;
  const sources = useSources(data.id, data.files);
  const src = useEnsureSource(at.depot, sources);
  const step = isChange(src) ? src.per_cl.find((p) => p.cl === at.cl) : undefined;
  const error = src && "status" in src && src.status === "error" ? src.error
    : isChange(src) && !step ? `CL ${at.cl}'s change to this file could not be found.` : null;
  const [view, setView] = useState<ViewerView>(loadViewerView);          // this and the layout stay as picked from file to file
  const [mode, setMode] = useDiffMode();
  const comments = useMemo(() => commentsAt(data.comments, data.files ?? [], at), [data.comments, data.files, at.depot, at.cl]);
  const name = at.depot.slice(sharedFolder(files).length), key = tickKey(at);
  return (
    <section className="ch-file" aria-label={`${name} in CL ${at.cl}`}>
      <header className="ch-file-head">
        <h2 title={at.depot}>{name}</h2>
        <span className="muted small">CL {at.cl} · {step ? actionOf(file, step) : file.action}</span>
        <span className="ch-modes"><DiffModes view={view} onView={setView} mode={mode} onMode={setMode} /></span>
        <Viewed data={data} tick={key} onNext={onNext} />
      </header>
      <div key={`talk:${key}`} className="ch-file-talk">
        <Comments reviewId={data.id} comments={comments} kind="file" anchor={{ path: at.depot, cl: at.cl }} match={(c) => c.anchor_kind === "file"}
                  onChange={data.loadComments} compact add="Comment on this file" />
      </div>
      {step ? <Diff key={key} data={data} at={at} step={step} comments={comments} view={view} mode={mode} />
        : error ? (
          <>
            <div className="bd-note error"><span role="alert">{error}</span>{" "}
              <button className="bd-ibtn" onClick={() => sources.reload(at.depot)}>Retry</button></div>
            <Unsent data={data} lost={(b) => b.kind === "line" && onFile(b.anchor, at)} />
            <OffDiff threads={offDiff(comments, [], mode)} comments={comments} reviewId={data.id} onChange={data.loadComments} />
          </>
        ) : <div className="bd-note" role="status">Fetching {name}…</div>}
    </section>
  );
}

/** The reader's own Viewed tick on the file. Ticked, it goes on to the next file once the server has it, unless the reader has
 * gone elsewhere meanwhile; the box is the same one from file to file, so the keyboard stays on it. */
function Viewed({ data, tick, onNext }: { data: ReviewData; tick: string; onNext: (() => void) | null }) {
  const [saving, setSaving] = useState<{ tick: string; on: boolean } | null>(null);      // what was asked for, until the server has it
  const [failure, setFailure] = useState<{ tick: string; said: string } | null>(null);
  const here = useRef("");
  useEffect(() => { here.current = tick; return () => { here.current = ""; }; }, [tick]);
  const asked = saving?.tick === tick ? saving.on : null;
  const set = (on: boolean) => {
    if (asked !== null) return;
    setSaving({ tick, on });
    setFailure(null);
    data.tick("file", tick, on).then(() => { if (on && here.current === tick) onNext?.(); },
                                     (e) => setFailure({ tick, said: errorText(e, "Viewed could not be saved.") }))
      .finally(() => setSaving((s) => (s?.tick === tick ? null : s)));
  };
  return (
    <>
      <label className="ch-check">
        <input type="checkbox" checked={asked ?? !!data.ticks?.files?.includes(tick)} onChange={(e) => set(e.target.checked)} /> Viewed
      </label>
      {failure?.tick === tick && <span className="ch-refused error small" role="alert">{failure.said}</span>}
    </>
  );
}

function Diff({ data, at, step, comments, view, mode }:
  { data: ReviewData; at: FileAt; step: PerCl; comments: Comment[]; view: ViewerView; mode: DiffMode }) {
  const [shown, setShown] = useState<Range[]>([]), drafts = useContext(DraftsContext);
  const { lines, note } = useMemo(() => clDiff(step.before, step.after), [step]);
  const [kept] = useState(() => new Set(drafts?.here("line").filter((a) => onFile(a, at) && onItsLine(a, lines))
    .map((a) => lineKey(a.side as Side, a.line as number))));
  const keep = useMemo(() => threadRows(comments, lines, kept), [comments, lines, kept]);
  const runs = useMemo(() => {
    if (view === "changes") return foldRuns(lines, shown, keep);
    if (lines.length <= 2 * WINDOW) return null;
    const win = windowAround(lines, NO_ANNS, null, { above: 0, below: 0 });    // a big file whole: a window of it, the changes and the threads
    return foldRuns(lines, [[win.start, win.end], ...shown], keep);
  }, [view, lines, shown, keep]);
  const off = useMemo(() => offDiff(comments, lines, mode), [comments, lines, mode]);
  return (
    <>
      {note && <div className="bd-note">{note}</div>}
      {lines.length > 0 && (
        <CodeView reviewId={data.id} path={at.depot} lines={lines} mode={mode} anns={NO_ANNS} comments={comments} onComments={data.loadComments}
                  cl={at.cl} keyboard kept={kept} runs={runs} onExpand={(run, how) => setShown((s) => [...s, expandRange(run, how)])} />
      )}
      <Unsent data={data} lost={(b) => b.kind === "line" && onFile(b.anchor, at) && !onItsLine(b.anchor, lines)} />
      <OffDiff threads={off} comments={comments} reviewId={data.id} onChange={data.loadComments} />
    </>
  );
}

type Anchor = Record<string, unknown>;
const onFile = (a: Anchor, at: FileAt) => a.path === at.depot && a.cl === at.cl;
/** Whether the line a draft was written on is still that line. */
const onItsLine = (a: Anchor, lines: Line[]) => sameLine(a.text, lines.find((l) => (a.side === "old" ? l.o : l.n) === a.line)?.text);
