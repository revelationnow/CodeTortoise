import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { colorOf, lead, lineSegments } from "./text";
import type { CodeFold, CodeRow, Side } from "./types";

const SIGN = { add: ["+", " a", "added"], del: ["−", " d", "removed"], other: ["~", " o", "changed in another batch"], "": ["", "", ""] } as const;
/** Rows drawn at once: a file of many thousand changed lines opens as quickly as a small one. */
const STEP = 400;

/** An effect's number, as it stands at a change and at every place the change reaches. */
export function Num({ n }: { n: number }) {
  return n ? <b className={`gd-num ${colorOf(n)}`}><span className="vh">change </span>{n}</b> : null;
}

/** Lines of code in a box that scrolls sideways, without the indentation they share, numbered as in the version `side`; null: each
 * as in its own. `heads`: what stands above a row. The expressions an effect starts from, or meets, carry its number. */
export default function Code({ rows, side = "after", folds = [], heads, label }:
  { rows: CodeRow[]; side?: Side | null; folds?: CodeFold[]; heads?: ReadonlyMap<number, ReactNode>; label: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  const [open, setOpen] = useState<ReadonlySet<number>>(() => new Set());
  const [upTo, setUpTo] = useState(STEP);
  const cut = useMemo(() => lead(rows), [rows]);
  useEffect(() => {                                        // a box that scrolls is reached with the keyboard; one that doesn't is no stop
    const el = box.current!, look = () => setWide(el.scrollWidth > el.clientWidth);
    const seen = new ResizeObserver(look);
    seen.observe(el);
    if (el.firstElementChild) seen.observe(el.firstElementChild);
    return () => seen.disconnect();
  }, []);
  const out: ReactNode[] = [];
  const last = Math.min(upTo, rows.length);
  for (let i = 0; i < last; i++) {
    const f = folds.find((x) => x.first === i);
    if (f && !open.has(i)) {
      out.push(
        <button key={`fold${i}`} type="button" className="gd-lines" onClick={() => setOpen((s) => new Set(s).add(i))}>{f.text}</button>);
      i = f.last - 1;
      continue;
    }
    if (heads?.has(i)) out.push(<div key={`head${i}`} className="gd-head">{heads.get(i)}</div>);
    out.push(<Row key={i} row={rows[i]} side={side} cut={cut} />);
  }
  return (
    <div className="gd-code" ref={box} {...(wide ? { tabIndex: 0, role: "group", "aria-label": label } : {})}>
      <div>{out}</div>
      {last < rows.length && (
        <button type="button" className="gd-lines" onClick={() => setUpTo(last + STEP)}>
          Show {Math.min(STEP, rows.length - last)} more of {rows.length - last} lines
        </button>
      )}
    </div>
  );
}

function Row({ row, side, cut }: { row: CodeRow; side: Side | null; cut: number }) {
  const [sign, cls, said] = SIGN[row.mark];
  const no = side === "before" ? row.old : side ? row.new : row.new ?? row.old;
  return (
    <div className={`gd-line${cls}`} data-old={row.old ?? undefined} data-new={row.new ?? undefined}>
      <span className="no" aria-hidden>{no}</span><span className="sg" aria-hidden>{sign}</span>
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
