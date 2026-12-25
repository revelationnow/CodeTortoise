import { useEffect, useMemo, useRef, useState } from "react";
import CodeView from "../board/CodeView";
import { lineDiff, plainLines, WINDOW, windowAround } from "../board/codeRows";
import DiffModes, { type DiffMode } from "../board/DiffModes";
import { expandRange, foldRuns, type Range, revealRange } from "../board/fold";
import { loadViewerView, type ViewerView } from "../board/prefs";
import type { Annotation } from "../board/types";
import { isChange, useEnsureSource } from "../board/useSources";
import Comments from "../components/Comments";
import Explain, { FileSummaryView } from "../components/Explain";
import { OffDiff } from "../components/ListedThreads";
import { useAi } from "../lib/ai";
import { chipsAll, chipsOne } from "../reading/sequence";
import { useWs } from "./context";
import { fileThreads, othersText } from "./fileThreads";

const NO_CLS: number[] = [];

interface Props {
  path: string;
  /** A line to show (and open if it is folded). */
  line: number | null;
  anns: Annotation[];
  /** The changelist to show first (a CL page's files); null: all together. */
  cl?: number | null;
  wide: boolean;
}

/** One file in the detail panel (spec 2026-10-04-review-workspace §3.7; was the stacked file viewer): its diff, changes
 * only or the full file, per changelist, with folding, notes and line comments. */
export default function FileDiff({ path, line, anns, cl: firstCl = null, wide }: Props) {
  const ws = useWs(), d = ws.data;
  const src = useEnsureSource(path, ws.sources);
  const change = isChange(src) ? src : null;
  const cls = useMemo(() => [...new Set(d.files?.find((f) => f.depot === path)?.cls ?? [])], [d.files, path]);   // from the list: known before the text
  // the CL shown: the reader's pick; until they pick, the page's CL, once the list says the file has it
  const [picked, setCl] = useState<number | null | undefined>(undefined);
  const cl = picked !== undefined ? picked : firstCl !== null && cls.includes(firstCl) ? firstCl : null;
  const [view, setView] = useState<ViewerView>(loadViewerView);
  const [chosen, setMode] = useState<DiffMode | null>(null);      // until the reader picks, the panel's width does
  const mode = !change ? "unified" : chosen ?? (wide ? "split" : "unified");
  const [shown, setShown] = useState<Range[]>([]);
  const box = useRef<HTMLDivElement>(null), picker = useRef<HTMLSelectElement>(null);
  const step = change && cl !== null ? change.per_cl.find((x) => x.cl === cl) ?? null : null;
  const lines = useMemo(() => {
    if (change) return step ? lineDiff(step.before, step.after) : lineDiff(change.before, change.after);
    if (src && "status" in src && src.status === "ok") return plainLines(src.file.text);
    return null;
  }, [src, change, step]);
  const tags = useMemo(() => {                      // which CL wrote each row (spec 2026-10-07-review-reading-phase2 §5)
    if (!lines || !change?.lines) return undefined;
    return cl === null ? chipsAll(lines, change.lines) : chipsOne(lines, change.lines, cl);
  }, [lines, change, cl]);
  const mine = useMemo(() => anns.filter((x) => x.path === path && x.side === "new"), [anns, path]);
  const views = change ? cls : NO_CLS;             // the CLs the picker offers: none without a change to show
  const threads = useMemo(() => fileThreads(d.comments, path, views, cl, lines ?? [], mode), [d.comments, path, views, cl, lines, mode]);
  const keep = useMemo(() => {                      // lines with notes or comment threads stay in the changes view
    const ns = new Set(mine.map((x) => x.line));
    return new Set([...threads.rows, ...(lines ?? []).flatMap((l, i) => (l.n !== null && ns.has(l.n) ? [i] : []))]);
  }, [lines, mine, threads]);
  useEffect(() => setShown([]), [cl]);
  useEffect(() => {                                 // a folded line asked for opens the lines around it
    if (line && lines) { const r = revealRange(lines, line); if (r) setShown((s) => [...s, r]); }
  }, [line, lines]);
  useEffect(() => {                                 // and is scrolled to once drawn
    if (!line || !lines) return;
    const id = window.requestAnimationFrame(() => box.current?.querySelector(`[data-n="${line}"]`)?.scrollIntoView({ block: "center" }));
    return () => window.cancelAnimationFrame(id);
  }, [line, lines, view]);
  const folding = !!change && view === "changes";
  const runs = useMemo(() => {
    if (!lines) return null;
    if (folding) return foldRuns(lines, shown, keep);
    if (lines.length <= 2 * WINDOW) return null;
    const win = windowAround(lines, mine, line, { above: 0, below: 0 });    // a big file whole is a window of it: with a thread outside, that shows too
    return [...threads.rows].some((i) => i < win.start || i >= win.end) ? foldRuns(lines, [[win.start, win.end], ...shown], threads.rows) : null;
  }, [folding, lines, mine, line, shown, keep, threads]);
  const counts = lines && change ? [lines.filter((l) => l.t === "+").length, lines.filter((l) => l.t === "-").length] : null;
  const summarised = useAi()?.view?.file_summaries[path]?.summary;
  return (
    <div className="ws-file" ref={box}>
      <div className="ws-file-tools">
        {change ? <span className="act">{change.action}</span> : src && "status" in src && src.status === "ok"
          ? <span className="muted small">unchanged · {src.file.depot}{src.file.rev.startsWith("#") ? src.file.rev : ""}</span> : null}
        {change?.base_rev && <span className="muted small">base {change.base_rev}</span>}
        {counts && <span className="cnt"><span className="p">+{counts[0]}</span> <span className="m">−{counts[1]}</span></span>}
        <span className="sp" />
        {change && <Explain kind="file" target={path} label="Summarise" has={!!summarised} ask={{ kind: "file", anchor: { path }, onAsked: d.loadComments }} />}
        {change && cls.length > 0 && (
          <select ref={picker} aria-label="Changelist" value={cl === null ? "all" : String(cl)}
                  onChange={(e) => setCl(e.target.value === "all" ? null : Number(e.target.value))}>
            <option value="all">All CLs</option>
            {cls.map((c) => <option key={c} value={String(c)}>CL {c}</option>)}
          </select>
        )}
        {runs && shown.length > 0 && (
          <button className="bd-ibtn" title="Fold the lines you opened" onClick={() => setShown([])}>Fold again</button>
        )}
        {change && <DiffModes view={view} onView={setView} mode={mode} onMode={setMode} />}
      </div>
      {threads.others.length > 0 && (
        <p className="ws-file-others small">
          {threads.others.map((o) => (                       // the button goes as its diff comes: the picker, which now says so, takes focus
            <button key={o.cl ?? "all"} className="link" onClick={() => { setCl(o.cl); picker.current?.focus(); }}>{othersText(o)}</button>
          ))}
        </p>
      )}
      {change && <FileSummaryView path={path} />}
      <div className="ws-file-talk">
        <Comments reviewId={d.id} comments={d.comments} kind="file" anchor={{ path }} onChange={d.loadComments} compact />
      </div>
      {lines ? (
        <CodeView reviewId={d.id} path={path} lines={lines} mode={mode} anns={anns} comments={d.comments}
                  onComments={d.loadComments} focus={line} windowed cl={cl} cls={views} runs={runs} tags={tags} onTag={setCl}
                  onExpand={(run, how) => setShown((s) => [...s, expandRange(run, how)])} />
      ) : src && "status" in src && src.status === "error" ? (
        <div className="bd-note error"><span role="alert">{src.error}</span> <button className="bd-ibtn" onClick={() => ws.sources.reload(path)}>Retry</button></div>
      ) : <div className="bd-note">Fetching {path}…</div>}
      {(lines || (src && "status" in src && src.status === "error")) && (
        <OffDiff threads={threads.off} comments={d.comments} reviewId={d.id} onChange={d.loadComments} />
      )}
    </div>
  );
}
