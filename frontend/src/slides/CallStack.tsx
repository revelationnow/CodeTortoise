import { type KeyboardEvent, type PointerEvent, type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { keys, load, save } from "../board/prefs";
import { count, spell } from "../guided/text";
import { type Called, known, useCallers } from "./callers";
import type { Reach } from "./reach";
import { FrameBox, type Places } from "./WhoCalls";

const SOURCES = /\.(c|cc|cpp|cxx|c\+\+|h|hh|hpp|hxx|inl|inc|m|mm)$/i;
const LOW = 46, KEY = 16;
/** Heights that are kept: beyond this is none. */
const HIGHEST = 4000;
const base = (path: string) => path.split("/").at(-1)!;

const callersOf = (f: Called | null): string => (f && known(f) ? count(known(f), "known caller") : "callers not known");

/** How the line that is lit was reached, the first caller first, in a split under the code; `reach` null: no line runs yet. It says where
 * nobody knows. `before`: the old code. `line`: no line of the topic has a known path, so one row is all it takes. `onWho` answers who calls
 * the function of the line; `asked`: that stands open. */
export default function CallStack({ reach: r, line, before, asked, onWho, ...places }: { reach: Reach | null; line: boolean; before: boolean; asked: boolean; onWho: () => void } & Places) {
  const loading = useCallers() === undefined;
  const who = r?.called && !r.called.entry && !(r.stack && r.stack.frames.length > 1 && !r.found)
    ? <button type="button" className="link sl-whob" aria-expanded={asked} onClick={onWho}>Who calls it?</button> : null;
  const title = r?.when === "last" ? "Last ran" : r?.when === "first" ? "Coming up" : r?.found ? "Known calls" : `Call stack${before ? ", before" : ""}`;
  if (line) return <OneLine r={r} who={who} loading={loading} {...places} />;
  return (
    <Split at={r}>{(ref, high) => (
      <section className={`sl-stack${!r || r.when === "now" ? "" : " dim"}`} ref={ref} aria-label="Call stack" style={high === null ? undefined : { height: high }}>
        <h3 title={r?.found ? "Worked out from the only calls that were found in the code" : undefined}>{title}</h3>
        {r ? <Path r={r} who={who} loading={loading} {...places} /> : <p>No line runs yet.</p>}
      </section>)}
    </Split>
  );
}

function Path({ r, who, loading, ...places }: { r: Reach; who: ReactNode; loading: boolean } & Places) {
  const { stack: s, called: f, at } = r, code = SOURCES.test(at.path);
  const frames = s?.frames ?? [{ name: f?.name ?? "", path: at.path, line: null }];
  const lone = frames.length === 1 && !s?.included_by, more = !lone && !!s?.goes_on;
  if (!code) return <ol><li><FrameBox frame={{ name: base(at.path), path: at.path, line: at.line }} side={at.side} here {...places} /></li><li className="sl-also">a build file, no calls</li></ol>;
  return (
    <ol>
      {lone && !f?.entry && <li><span className="sl-frame out sl-unknown"><b>{loading ? "looking for callers" : callersOf(f)}</b></span></li>}
      {more && <li title={r.found ? "More than one place calls it, or nobody knows who does" : "The search for callers stopped here"}>…</li>}
      {frames.map((x, i) => {
        const last = i === frames.length - 1;
        return (
          <li key={i} aria-current={last && r.when === "now" ? "true" : undefined}>
            {(i > 0 || more || (lone && !f?.entry)) && <i aria-hidden>→</i>}
            <FrameBox frame={x} side={at.side} line={last ? at.line : x.line} here={last} {...places} />
          </li>
        );
      })}
      {lone && f?.entry && <li className="sl-also">the program starts here</li>}
      {s?.included_by && <li className="sl-also">a header, as {spell(base(s.included_by))} includes it</li>}
      {who && <li className="sl-also">{who}</li>}
    </ol>
  );
}

/** The same in one row, for a topic none of whose lines has a known path. */
function OneLine({ r, who, loading, canShow, onPick }: { r: Reach | null; who: ReactNode; loading: boolean } & Places) {
  const f = r?.called, by = r?.stack?.included_by, words = r && `${spell(base(r.at.path))}:${r.at.line}`;
  return (
    <section className="sl-stack line" aria-label="Call stack">
      {!r ? <p>No line runs yet.</p> : (
        <p>{r.when === "last" && "Last ran: "}{f ? <>In <b>{spell(f.name)}()</b> </> : "At "}
          {canShow(r.at) ? <button type="button" className="link" title={`${r.at.path}, line ${r.at.line}`} onClick={() => onPick(r.at)}>{words}</button> : <span title={r.at.path}>{words}</span>}
          {!SOURCES.test(r.at.path) ? ", a build file." : by ? `, a header, as ${spell(base(by))} includes it.` : f?.entry ? ". The program starts here." : loading ? "." : f && known(f) ? `. ${count(known(f), "known caller")}.` : ". Callers not known."}</p>)}
      {who}
    </section>
  );
}

/** What stands under the code, as high as the reader made it, as far as the code keeps the lines it needs (slides.css). `at`: what it shows. */
function Split({ at, children }: { at: unknown; children: (ref: React.RefObject<HTMLElement | null>, high: number | null) => ReactNode }) {
  const [high, setHigh] = useState<number | null>(() => { const v = load<unknown>(keys.stackH, null); return typeof v === "number" && v >= LOW && v < HIGHEST ? v : null; });
  const box = useRef<HTMLElement>(null), bar = useRef<HTMLDivElement>(null);
  const now = () => box.current!.offsetHeight;
  const most = () => {
    const code = box.current!.parentElement!.querySelector<HTMLElement>(".sl-scroll")!;
    return Math.max(LOW, now() + code.offsetHeight - (parseFloat(getComputedStyle(code).minHeight) || 0));
  };
  const to = (h: number) => { const v = Math.round(Math.max(LOW, Math.min(most(), h))); setHigh(v); return v; };
  useLayoutEffect(() => {                                  // what a screen reader hears of the split
    bar.current!.setAttribute("aria-valuemax", String(most()));
    bar.current!.setAttribute("aria-valuenow", String(now()));
  });
  useLayoutEffect(() => {                                  // where it is now is in sight, its callers above it
    const el = box.current!, here = [...el.querySelectorAll(".sl-frame")].at(-1);
    el.scrollTop = here ? el.scrollTop + here.getBoundingClientRect().bottom - el.getBoundingClientRect().bottom + 7 : 0;
  }, [at]);
  const drag = (e: PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const el = e.currentTarget, y = e.clientY, was = now();
    let v: number | null = null;
    el.setPointerCapture(e.pointerId);
    const move = (ev: globalThis.PointerEvent) => { v = to(was + y - ev.clientY); };
    const end = () => {
      el.removeEventListener("pointermove", move);
      for (const how of ["pointerup", "pointercancel"] as const) el.removeEventListener(how, end);
      if (v !== null) save(keys.stackH, v);
    };
    el.addEventListener("pointermove", move);
    for (const how of ["pointerup", "pointercancel"] as const) el.addEventListener(how, end);
  };
  const press = (e: KeyboardEvent) => {
    const by = { ArrowUp: KEY, ArrowDown: -KEY }[e.key];
    if (!by) return;
    e.preventDefault();
    save(keys.stackH, to(now() + by));
  };
  return (
    <>
      <div className="sl-split" ref={bar} role="separator" aria-orientation="horizontal" aria-label="Height of the call stack" aria-valuemin={LOW} tabIndex={0}
           title="Drag to resize" onPointerDown={drag} onKeyDown={press} />
      {children(box, high)}
    </>
  );
}
