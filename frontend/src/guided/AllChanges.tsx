import type { ReactNode } from "react";
import Code from "./Code";
import Fold from "./Fold";
import { BatchLinks } from "./links";
import { count, spell } from "./text";
import type { ChapterView, FileRow } from "./types";

/** Files and lines that are drawn at once when the row is opened; past that each file is a row of its own. */
const FILES = 4, LINES = 300;

/** Every line a batch changes, by file (§5.3 item 8): folded, but open where nothing explains the batch. */
export default function AllChanges({ ch }: { ch: ChapterView }) {
  return (
    <Fold className="gd-changes" open={ch.source === "none"}
          summary={<><h3>All changes in this batch</h3> <span>{count(ch.changes.length, "file")}, +{ch.added} −{ch.removed}</span></>}>
      <Files files={ch.changes} />
    </Fold>
  );
}

export function Files({ files }: { files: FileRow[] }) {
  const lines = files.reduce((n, f) => n + f.hunks.reduce((m, h) => m + h.rows.length, 0), 0);
  const all = files.length <= FILES && lines <= LINES;
  return <>{files.map((f) => (all ? <File key={f.path} file={f} /> : (
    <Fold key={f.path} className="gd-file" summary={<code>{spell(f.path)}</code>}><File file={f} named /></Fold>)))}</>;
}

/** A file's changed lines, each stretch under the changelist that wrote it. `named`: the row it is in has its name. */
function File({ file: f, named = false }: { file: FileRow; named?: boolean }) {
  const rows = f.hunks.flatMap((h) => h.rows), heads = new Map<number, ReactNode>();
  let at = 0;
  for (const h of f.hunks) {
    heads.set(at, h.cl === null ? "Changelist not known" : `CL ${h.cl}`);
    at += h.rows.length;
  }
  return (
    <div className="gd-snip">
      {(!named || f.also.length > 0) && <header>{!named && <h4>{spell(f.path)}</h4>}{f.also.length > 0 && <span>also changed in <BatchLinks ns={f.also} /></span>}</header>}
      {rows.length ? <Code rows={rows} side={null} heads={heads} label={`Changes to ${f.path}`} />
        : <p className="gd-from">No changed lines to show.</p>}
    </div>
  );
}
