import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import type { Comment } from "../api";
import { useLineKeys } from "../board/useLineKeys";
import type { Box } from "../lib/drafts";
import { rowKey } from "./anchors";
import { Offer } from "./Settle";
import { Threads, useBoxes, useLineBox, useTalk, useWanted } from "./talk";
import { colorOf, lead, lineSegments } from "./text";
import type { CodeFold, CodeRow, Side } from "./types";

const SIGN = { add: ["+", " a", "added"], del: ["−", " d", "removed"], other: ["~", " o", "changed in another batch"], "": ["", "", ""] } as const;
/** Rows drawn at once: a file of many thousand changed lines opens as quickly as a small one. */
const STEP = 400;
const NO_FOLDS: CodeFold[] = [], NONE: Comment[] = [];

/** An effect's number, as it stands at a change and at every place the change reaches. */
export function Num({ n }: { n: number }) {
  return n ? <b className={`gd-num ${colorOf(n)}`}><span className="vh">change </span>{n}</b> : null;
}

/** Lines of code in a box that scrolls sideways, without the indentation they share, numbered as in the version `side`; null: each
 * as in its own. `heads`: what stands above a row. The expressions an effect starts from, or meets, carry its number. Any line takes
 * a comment, and what was said on a line stands under it. */
export default function Code({ path, rows, side = "after", folds = NO_FOLDS, heads, label }:
  { path: string; rows: CodeRow[]; side?: Side | null; folds?: CodeFold[]; heads?: ReadonlyMap<number, ReactNode>; label: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  const [open, setOpen] = useState<ReadonlySet<number>>(() => new Set());
  const [upTo, setUpTo] = useState(STEP);
  const cut = useMemo(() => lead(rows), [rows]);
  const keys = useMemo(() => rows.map((r) => rowKey(path, r)), [path, rows]);
  const last = Math.min(upTo, rows.length), drawn = useMemo(() => keys.slice(0, last), [keys, last]);
  const { lines, seek, placeOf } = useTalk(), { holder, boxes } = useBoxes(drawn), own = useLineBox(path, holder);
  const row = (key: string) => rows[keys.indexOf(key)];
  const byLine = useLineKeys(true, (key) => own.toggle(row(key), null, true), own.shut);
  const wanted = useWanted((s) => !!s.row && keys.includes(s.row)) ? keys.indexOf(seek!.row!) : -1;
  if (wanted >= upTo) setUpTo(wanted + 1);
  const talked = useMemo(() => new Set([...lines.keys(), ...boxes.map(placeOf)]), [lines, boxes, placeOf]);
  const shut = (f: CodeFold) => !open.has(f.first) && !keys.slice(f.first, f.last).some((k) => talked.has(k));       // a comment never folds away
  const inFold = wanted < 0 ? undefined : folds.find((f) => f.first <= wanted && wanted < f.last);
  if (inFold && !open.has(inFold.first)) setOpen(new Set(open).add(inFold.first));
  useEffect(() => {                                        // a box that scrolls is reached with the keyboard; one that doesn't is no stop
    const el = box.current!, look = () => setWide(el.scrollWidth > el.clientWidth);
    const seen = new ResizeObserver(look);
    seen.observe(el);
    if (el.firstElementChild) seen.observe(el.firstElementChild);
    return () => seen.disconnect();
  }, []);
  const out: ReactNode[] = [];
  for (let i = 0; i < last; i++) {
    const f = folds.find((x) => x.first === i);
    if (f && shut(f)) {
      out.push(
        <button key={`fold${i}`} type="button" className="gd-lines" onClick={() => setOpen((s) => new Set(s).add(i))}>{f.text}</button>);
      i = f.last - 1;
      continue;
    }
    if (heads?.has(i)) out.push(<div key={`head${i}`} className="gd-head">{heads.get(i)}</div>);
    const key = keys[i], roots = lines.get(key) ?? NONE, here = boxes.filter((b) => placeOf(b) === key);
    out.push(<Row key={i} row={rows[i]} side={side} cut={cut} at={key} onPress={(from) => own.toggle(rows[i], from)} />);
    if (roots.length || here.length) out.push(<Said key={`said${i}`} at={key} roots={roots} boxes={here} />);
  }
  return (
    <div className="gd-code" ref={box} data-holder={holder} {...(wide ? { tabIndex: 0, role: "group", "aria-label": label } : {})}>
      <div {...byLine}>{out}</div>
      {last < rows.length && (
        <button type="button" className="gd-lines" onClick={() => setUpTo(last + STEP)}>
          Show {Math.min(STEP, rows.length - last)} more of {rows.length - last} lines
        </button>
      )}
    </div>
  );
}

/** What was said on a line, as wide as the box the code scrolls in. */
function Said({ at, roots, boxes }: { at: string; roots: Comment[]; boxes: Box[] }) {
  return <div className="gd-thread" data-thread={at}><Threads roots={roots} boxes={boxes} after={(root) => <Offer root={root} />} /></div>;
}

/** `at`: the line's key; `onPress` opens its box, given what had the focus. */
function Row({ row, side, cut, at, onPress }:
  { row: CodeRow; side: Side | null; cut: number; at: string; onPress: (from: HTMLElement) => void }) {
  const [sign, cls, said] = SIGN[row.mark];
  const no = side === "before" ? row.old : side ? row.new : row.new ?? row.old;
  return (
    <div className={`gd-line${cls}`} data-key={at} data-old={row.old ?? undefined} data-new={row.new ?? undefined}
         onClick={(e) => { if (!window.getSelection()?.toString()) onPress(e.currentTarget.querySelector<HTMLElement>("[data-line]")!); }}>
      <span className="no" role="button" tabIndex={-1} data-line={at} aria-label={`Comment on line ${no ?? row.old ?? row.new}`}>{no}</span><span className="sg" aria-hidden>{sign}</span>
      {said && <span className="vh">{said}: </span>}
      {lineSegments(row, cut).map((s, i) => (
        <span key={i}>
          {s.starts.map((n) => <Num key={n} n={n} />)}
          {s.n === null ? s.text : <mark className={colorOf(s.n)} data-ns={s.starts.join(" ") || undefined}>{s.text}</mark>}
        </span>
      ))}
    </div>
  );
}
