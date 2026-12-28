import { memo, type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { CONTEXT, expandRange, type Range, type Run } from "../board/fold";
import GapBar from "../board/GapBar";
import { tokens } from "../board/highlight";
import { useLineKeys } from "../board/useLineKeys";
import type { Comment } from "../api";
import type { Box } from "../lib/drafts";
import { rowKey } from "./anchors";
import { fnsOf, gapNames, type Head, headsOf, pairs, stretches } from "./diff";
import { Offer } from "./Settle";
import { Threads, useBoxes, useLineBox, useTalk, useWanted } from "./talk";
import { colorOf, lead, lineSegments, spell } from "./text";
import type { CodeFold, CodeRow, FnAt, Side } from "./types";

const SIGN = { add: ["+", " a", "added"], del: ["−", " d", "removed"], other: ["~", " o", "changed, but not in this batch"], "": ["", "", ""] } as const;
/** Rows drawn at once: a file of many thousand changed lines opens as quickly as a small one. */
const STEP = 400, MANY = 4000;
const NO_FOLDS: CodeFold[] = [], NONE: Comment[] = [], NO_HEADS = (_upTo: number): ReadonlyMap<number, Head> => EMPTY, EMPTY = new Map<number, Head>();

/** What the slides add to lines of code: both numbers, the colours of the language, and lines that stand out. `lit`: the keys of those
 * that run; `marked`: of those that are only pointed out; `tip`: what is said under a line, by its key. */
export interface Look { lit: ReadonlySet<string>; marked?: ReadonlySet<string>; tip: (key: string) => ReactNode }

/** An effect's number, as it stands at a change and at every place the change reaches. */
export function Num({ n }: { n: number }) {
  return n ? <b className={`gd-num ${colorOf(n)}`}><span className="vh">change </span>{n}</b> : null;
}

/** Rows of a file with what stands on them: `said`, those with a comment or a box, which never fold away, and `wanted`, the one that is
 * looked for; -1: none here. */
export function useRows(path: string, rows: CodeRow[]) {
  const keys = useMemo(() => rows.map((r) => rowKey(path, r)), [path, rows]);
  const at = useMemo(() => new Map(keys.map((k, i) => [k, i] as const).reverse()), [keys]);
  const { lines, seek, placeOf } = useTalk(), { holder, boxes } = useBoxes(keys);
  const wanted = useWanted((s) => !!s.row && at.has(s.row)) ? at.get(seek!.row!)! : -1;
  const said = useMemo(() => new Set([...lines.keys(), ...boxes.map((b) => placeOf(b)!)].flatMap((k) => at.get(k) ?? [])), [lines, boxes, placeOf, at]);
  return { path, rows, keys, holder, boxes, wanted, said };
}

/** Lines of code in a box that scrolls sideways, without the indentation they share, numbered as in the version `side`. The expressions an
 * effect starts from, or meets, carry its number. Any line takes a comment, and what was said on a line stands under it. */
export default function Code({ path, rows, side = "after", folds = NO_FOLDS, label, look }:
  { path: string; rows: CodeRow[]; side?: Side | null; folds?: CodeFold[]; label: string; look?: Look }) {
  const of = useRows(path, rows), { wanted, said } = of;
  const [open, setOpen] = useState<ReadonlySet<number>>(() => new Set());
  const inFold = folds.find((f) => f.first <= wanted && wanted < f.last);
  if (inFold && !open.has(inFold.first)) setOpen(new Set(open).add(inFold.first));
  const runs = useMemo(() => {
    const out: Run[] = [];
    let from = 0;
    for (const f of [...folds].sort((a, b) => a.first - b.first)) {
      if (open.has(f.first) || [...said].some((i) => f.first <= i && i < f.last)) continue;
      if (from < f.first) out.push({ kind: "show", start: from, end: f.first });
      out.push({ kind: "gap", start: f.first, end: f.last });
      from = f.last;
    }
    return from < rows.length ? [...out, { kind: "show" as const, start: from, end: rows.length }] : out;
  }, [folds, open, said, rows]);
  return (
    <Lines of={of} runs={runs} side={side} label={label} look={look} gap={(run, then) => (
      <button key={`fold${run.start}`} type="button" className="gd-lines" onClick={() => { then(run.start); setOpen(new Set(open).add(run.start)); }}>
        {folds.find((f) => f.first === run.start)!.text}
      </button>)} />
  );
}

/** A file's diff (§5.3 item 8), stacked or side by side (`split`). `whole`: the rows are all of the file's, so what is unchanged between two
 * stretches folds and can be opened; else they are the changed lines alone, `hunks` of so many. */
export function Diff({ path, rows, whole, hunks, fns, split, label }:
  { path: string; rows: CodeRow[]; whole: boolean; hunks: number[]; fns: FnAt[]; split: boolean; label: string }) {
  const of = useRows(path, rows), { wanted, said } = of, [shown, setShown] = useState<Range[]>([]);
  const runs = useMemo(() => {
    if (whole) return stretches(rows, shown, said);
    let at = 0;
    return hunks.map((n): Run => ({ kind: "show", start: at, end: (at += n) }));
  }, [whole, rows, shown, said, hunks]);
  if (runs.some((r) => r.kind === "gap" && r.start <= wanted && wanted < r.end)) setShown([...shown, [wanted - CONTEXT, wanted + CONTEXT + 1]]);
  const nameAt = useMemo(() => fnsOf(rows, fns), [rows, fns]);          // once for the file, whatever opens in it
  const heads = useCallback((upTo: number) => headsOf(rows, runs, nameAt, !whole, upTo), [rows, runs, nameAt, whole]);
  const names = useMemo(() => gapNames(rows, runs), [rows, runs]);         // its buttons keep the focus as it opens
  return (
    <Lines of={of} runs={runs} side={null} split={split} heads={heads} label={label} gap={(run, then) => (
      <GapBar key={names.get(run.start)} hidden={run.end - run.start} onOpen={(how) => {
        const range = expandRange(run, how);
        then(range[0]);
        setShown([...shown, range]);
      }} />)} />
  );
}

/** The box itself: the rows of the runs shown, and a control for each that is folded. `side`: null: each row is numbered as in its own
 * version. `need`: a row that has to be drawn, however far down. `gap`: draws that control, which says where it opens (`then`) before it does. */
export function Lines({ of: { path, rows, keys, holder, boxes, wanted, said: talked }, runs, side, split = false, heads: headsUpTo = NO_HEADS, label, look, need: asked = -1, gap }:
  { of: ReturnType<typeof useRows>; runs: Run[]; side: Side | null; split?: boolean; heads?: (upTo: number) => ReadonlyMap<number, Head>; label: string;
    look?: Look; need?: number; gap: (run: Run, then: (row: number) => void) => ReactNode }) {
  const box = useRef<HTMLDivElement>(null), goTo = useRef<string | null>(null);
  const [wide, setWide] = useState(false), step = look ? MANY : STEP, [upTo, setUpTo] = useState(step);
  const cut = useMemo(() => lead(rows), [rows]), { lines, placeOf } = useTalk(), own = useLineBox(path, holder);
  const byLine = useLineKeys(true, (key) => own.toggle(rows[keys.indexOf(key)], null, true), own.shut);
  const all = runs.reduce((n, r) => n + (r.kind === "gap" ? 0 : r.end - r.start), 0);
  const must = [wanted, asked, ...(look ? talked : []), ...boxes.map((b) => keys.indexOf(placeOf(b)!))];               // drawn, however far down they are
  const need = Math.max(...must.map((i) => (i < 0 ? 0 : runs.reduce((n, r) => n + (r.kind === "gap" ? 0 : Math.max(0, Math.min(r.end, i + 1) - r.start)), 0))));
  if (need > upTo) setUpTo(need);
  const heads = useMemo(() => headsUpTo(upTo), [headsUpTo, upTo]);
  useEffect(() => {                                        // a box that scrolls is reached with the keyboard; one that doesn't is no stop
    const el = box.current!, look = () => setWide(el.scrollWidth > el.clientWidth);
    const seen = new ResizeObserver(look);
    seen.observe(el);
    if (el.firstElementChild) seen.observe(el.firstElementChild);
    return () => seen.disconnect();
  }, []);
  useLayoutEffect(() => {                                  // a control that opened all it had is gone: the focus goes to the first line it opened
    const key = goTo.current, at = document.activeElement;
    goTo.current = null;
    if (key !== null && (!at || at === document.body)) box.current!.querySelector<HTMLElement>(`[data-line="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });
  });
  const then = (row: number) => { goTo.current = keys[row]; };
  const out: ReactNode[] = [];
  const said = (i: number, right = false) => {
    const key = keys[i], roots = lines.get(key) ?? NONE, here = boxes.filter((b) => placeOf(b) === key);
    const tip = look?.tip(key);
    if (tip) out.push(<div key={`tip${key}`} className={`gd-tip${right ? " right" : ""}`}>{tip}</div>);
    if (roots.length || here.length) out.push(<Said key={`said${key}`} at={key} roots={roots} boxes={here} />);
  };
  const press = useRef((_i: number, _from: HTMLElement) => { /* set below */ });
  press.current = (i, from) => own.toggle(rows[i], from);
  const onPress = useCallback((i: number, from: HTMLElement) => press.current(i, from), []);        // a line is drawn again for itself alone
  const line = (i: number, of: Side | null = side, twin = false) => (
    <Row key={`${keys[i]}${twin ? "twin" : ""}`} row={rows[i]} side={of} cut={cut} at={keys[i]} i={i} twin={twin} look={!!look} lit={!!look?.lit.has(keys[i])} marked={!!look?.marked?.has(keys[i])} onPress={onPress} />);
  let left = upTo, next = -1;                              // the first row that isn't drawn yet, and is in no fold
  for (const run of runs) {
    if (!left && upTo < all) {                             // with every line drawn, a last fold still has its place
      if (next < 0 && run.kind === "show") next = run.start;
      if (next >= 0) break;
      continue;
    }
    if (run.kind === "gap") { out.push(gap(run, then)); continue; }
    const end = Math.min(run.end, run.start + left);
    left -= end - run.start;
    if (end < run.end) next = end;
    for (let i = run.start; i < end;) {
      const head = heads.get(i);
      if (head) out.push(<HeadRow key={`head${keys[i]}`} head={head} />);
      let to = i + 1;
      while (split && to < end && !heads.has(to)) to++;
      if (split)
        for (const [l, r] of pairs(rows, i, to)) {
          const same = l !== null && l === r;
          out.push(<div key={`two${keys[(r ?? l)!]}`} className="gd-two">
            {l === null ? <div className="none" /> : line(l, "before", same)}{r === null ? <div className="none" /> : line(r, "after")}</div>);
          if (l !== null && !same) said(l);
          if (r !== null) said(r, !same);
        }
      else { out.push(line(i)); said(i); }
      i = to;
    }
  }
  const digits = useMemo(() => String(rows.reduce((n, r) => Math.max(n, r.old ?? 0, r.new ?? 0), 0)).length, [rows]);
  return (
    <div className={`gd-code${split ? " split" : ""}${look ? " look" : ""}`} ref={box} data-holder={holder} style={{ "--no": `${Math.max(4, digits + 1)}ch` } as React.CSSProperties}
         {...(wide ? { tabIndex: 0, role: "group", "aria-label": label } : {})}>
      <div {...byLine}>{out}</div>
      {upTo < all && (
        <button type="button" className="gd-lines" onClick={() => { then(next); setUpTo(upTo + step); }}>
          Show {Math.min(step, all - upTo)} more of {all - upTo} lines
        </button>
      )}
    </div>
  );
}

const NAMES = 2;
function HeadRow({ head: { fns, cl } }: { head: Head }) {
  const more = fns.length - NAMES;
  return (
    <div className="gd-head">
      {fns.slice(0, NAMES).map((f, i) => <span key={f}>{i > 0 && ", "}<code>{spell(f)}</code></span>)}{more > 0 && ` and ${more} more`}
      {cl !== undefined && <span className="cl">{fns.length > 0 && " · "}{cl === null ? "Changelist not known" : `CL ${cl}`}</span>}
    </div>
  );
}

/** What was said on a line, as wide as the box the code scrolls in. */
function Said({ at, roots, boxes }: { at: string; roots: Comment[]; boxes: Box[] }) {
  const { read } = useTalk().of;
  return <div className="gd-thread" data-thread={at}><Threads roots={roots} boxes={boxes} after={read ? (root) => <Offer root={root} /> : undefined} /></div>;
}

/** A line in the colours of the language. What goes on a comment begun above is known by its star. */
function Tinted({ text }: { text: string }) {
  if (/^\s*\*(\s|\/|$)/.test(text)) return <span className="hl-cm">{text}</span>;
  return <>{tokens(text).map((t, i) => (t.cls ? <span key={i} className={`hl-${t.cls}`}>{t.text}</span> : t.text))}</>;
}

/** `at`: the line's key; `onPress` opens its box, given what had the focus. `twin`: the left half of an unchanged line, whose right half says
 * the same and is the one that is reached. `look`: as the slides show it. */
const Row = memo(function Row({ row, side, cut, at, i: index, twin, look, lit, marked, onPress }:
  { row: CodeRow; side: Side | null; cut: number; at: string; i: number; twin: boolean; look: boolean; lit: boolean; marked: boolean; onPress: (i: number, from: HTMLElement) => void }) {
  const [sign, cls, said] = SIGN[row.mark], gone = row.mark === "other" && row.new === null, both = look && side === null;
  const no = side === "before" ? row.old : side ? row.new : row.new ?? row.old;
  const press = (el: HTMLElement) => onPress(index, (twin ? el.nextElementSibling! : el).querySelector<HTMLElement>("[data-line]")!);
  const words = lineSegments(row, cut).map((s, i) => (
    <span key={i}>
      {s.starts.map((n) => <Num key={n} n={n} />)}
      {s.n !== null ? <mark className={colorOf(s.n)} data-ns={s.starts.join(" ") || undefined}>{s.text}</mark> : look ? <Tinted text={s.text} /> : s.text}
    </span>
  ));
  return (
    <div className={`gd-line${cls}${lit ? " lit" : marked ? " marked" : ""}`} {...(twin ? { "aria-hidden": true } : { "data-key": at, "data-old": row.old ?? undefined, "data-new": row.new ?? undefined })}
         {...(lit && !twin ? { "aria-current": true } : {})} onClick={(e) => { if (!window.getSelection()?.toString()) press(e.currentTarget); }}>
      {both && <span className="was" aria-hidden>{row.old}</span>}
      <span className={`no${both && row.new === null ? " gone" : ""}`} {...(twin ? {} : { role: "button", tabIndex: -1, "data-line": at, "aria-label": `Comment on line ${no ?? row.old ?? row.new}` })}>{no}</span><span className="sg" aria-hidden>{sign}{gone && side === null && "−"}</span>
      {said && <span className="vh">{said}{gone && ", removed"}: </span>}
      {look ? <span className="tx">{words}</span> : words}
    </div>
  );
});
