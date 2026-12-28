import { useEffect, useMemo, useRef, useState } from "react";
import { DiffLayout } from "../board/DiffModes";
import { useDiffMode } from "../board/useDiffMode";
import { Diff } from "./Code";
import Fold from "./Fold";
import { hasRow } from "./Connected";
import { asBatch } from "./diff";
import { BatchLinks } from "./links";
import { type Seek, useTalk } from "./talk";
import { count, spell } from "./text";
import type { ChapterView, FileRow, FnAt } from "./types";

/** Files and lines that are drawn at once when the row is opened; past that each file is a row of its own. */
const FILES = 4, LINES = 300;
const NO_FNS: FnAt[] = [];

/** Whether a file's diff has the line looked for: one that is changed or, once the file's text is here, any. */
const useInFile = () => {
  const { whole } = useTalk();
  return (s: Seek, f: FileRow) => f.hunks.some((h) => hasRow(s, f.path, h.rows)) || (!!s.row?.startsWith(`${f.path}|`) && !!whole(f.path));
};

/** Every line a batch changes, by file (§5.3 item 8): folded, but open where nothing explains the batch. */
export default function AllChanges({ ch }: { ch: ChapterView }) {
  const inFile = useInFile();
  return (
    <Fold className="gd-changes" open={ch.source === "none"} level={2} has={(s) => ch.changes.some((f) => inFile(s, f))}
          summary={<><h3>All changes in this batch</h3> <span>{count(ch.changes.length, "file")}, +{ch.added} −{ch.removed}</span></>}>
      <Files files={ch.changes} />
    </Fold>
  );
}

export function Files({ files }: { files: FileRow[] }) {
  const inFile = useInFile(), [mode, setMode] = useDiffMode();
  const lines = files.reduce((n, f) => n + f.hunks.reduce((m, h) => m + h.rows.length, 0), 0);
  const all = files.length <= FILES && lines <= LINES;
  return (
    <>
      {lines > 0 && <p className="gd-layout"><DiffLayout mode={mode} onMode={setMode} /></p>}
      {files.map((f) => (all ? <File key={f.path} file={f} split={mode === "split"} /> : (
        <Fold key={f.path} className="gd-file" has={(s) => inFile(s, f)} summary={<code>{spell(f.path)}</code>}><File file={f} split={mode === "split"} named /></Fold>)))}
    </>
  );
}

/** A file's diff: its changed lines at once, and what is around them when its text is here, which is asked for as it comes near the window.
 * `named`: the row it is in has its name. */
function File({ file: f, split, named = false }: { file: FileRow; split: boolean; named?: boolean }) {
  const box = useRef<HTMLDivElement>(null), { of: { files }, whole, load } = useTalk(), [near, setNear] = useState(false);
  const own = useMemo(() => f.hunks.flatMap((h) => h.rows), [f]), hunks = useMemo(() => f.hunks.map((h) => h.rows.length), [f]);
  useEffect(() => {
    if (near) return;
    const seen = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) setNear(true); }, { rootMargin: "600px" });
    seen.observe(box.current!);
    return () => seen.disconnect();
  }, [near]);
  useEffect(() => { if (near && own.length) load(f.path); }, [near, own, load, f.path]);
  const text = whole(f.path), rows = useMemo(() => (text ? asBatch(text, new Set(own)) : own), [text, own]);
  return (
    <div className="gd-snip" ref={box}>
      {(!named || f.also.length > 0) && <header>{!named && <h4>{spell(f.path)}</h4>}{f.also.length > 0 && <span>also changed in <BatchLinks ns={f.also} /></span>}</header>}
      {rows.length ? <Diff path={f.path} rows={rows} whole={!!text} hunks={hunks} fns={files[f.path]?.functions ?? NO_FNS} split={split} label={`Changes to ${f.path}`} />
        : <p className="gd-from">No changed lines to show.</p>}
    </div>
  );
}
