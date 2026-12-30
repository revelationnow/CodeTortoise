import { type CSSProperties, Fragment, type KeyboardEvent, type PointerEvent, type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { keys, load, save } from "../board/prefs";
import { flushSync } from "react-dom";
import { Link } from "react-router-dom";
import { count, spell } from "../guided/text";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { type Called, known, useCallers } from "./callers";
import type { Reach } from "./reach";
import { FrameBox, type Places } from "./WhoCalls";

const SOURCES = /\.(c|cc|cpp|cxx|c\+\+|h|hh|hpp|hxx|inl|inc|m|mm)$/i;
const PHONE = "(max-width: 820px)", LOW = 49, KEY = 16;
/** As many letters of callers' names as the one row has room for beside the line, on a phone too. */
const ROW = 34;
/** As many as have room in boxes on one line at 1280 pixels, with those of the function itself: a second line would be out of sight. */
const BOXES = 45;
/** Heights that are kept: beyond this is none. */
const HIGHEST = 4000;
const base = (path: string) => path.split("/").at(-1)!;

const callersOf = (f: Called | null | undefined): string => (!f ? "callers not known" : known(f) ? count(known(f), "known caller") : "no known caller outside tests");

/** So few callers are named, if their names have room; more are a number, which opens their list. `letters`: how many there is room for. */
const few = (f: Called | null | undefined, letters: number): f is Called => !!f && !f.more && f.callers.length > 0 && f.callers.length <= 3
  && f.callers.map((c) => c.name || "outside functions").join().length <= letters;
/** What stands before their names: nobody says that these are all. */
const knownAs = (f: Called) => (f.callers.length === 1 ? "known caller:" : "known callers:");

const sentence = (s: string) => s[0]!.toUpperCase() + s.slice(1);
const FOUND = "Worked out from calls that were found in the code. There may be others.";

/** Whether "Who calls it?" can be asked there of what `r` shows. */
export const offersWho = (r: Reach | null | undefined, loading: boolean): boolean => !!r && (!!r.called || loading) && SOURCES.test(r.at.path);

/** How the line that is lit was reached, the first caller first, in a split under the code; `reach` null: no line runs yet. It says where
 * nobody knows. What it is called, which moment it is of and "Who calls it?" stand left of it, in the same place whatever it shows.
 * `before`: the old code. `line`: no line of the topic has a known path, so one row is all it takes. `onWho` answers who calls the function
 * of the line; `asked`: that stands open. `ways`: all that it gets to show, for which it keeps the room, and no more; null: that isn't known in time, or never, and it has one row, in which a longer path scrolls, as on a small window. `none`: what it says without a `reach`. */
export default function CallStack({ reach: r, ways = null, line, before, asked, onWho, none = "No line runs yet.", ...places }: { none?: string; ways?: Reach[] | null; reach: Reach | null; line: boolean; before: boolean; asked: boolean; onWho: () => void } & Places) {
  const loading = useCallers() === undefined;
  const who = offersWho(r, loading) ? <button type="button" className="link sl-whob" aria-expanded={asked} onClick={onWho}>Who calls it?</button> : null;
  const { need, sizes } = useNeed(line ? null : ways);
  if (line) return <OneLine r={r} who={who} loading={loading} {...places} />;
  return (
    <Split at={r} need={need}>{(ref, high, up) => (<>
      <section className={`sl-stack${!r || r.when === "now" ? "" : " dim"}`} ref={ref} tabIndex={-1} aria-label="Call stack" data-row={need === null || undefined} style={{ ...(high !== null && { height: high }), ...(need !== null && { "--need": `${need}px` }) } as CSSProperties}>
        <div>
          <h3>Call stack</h3>
          <small title={r?.found ? FOUND : undefined}>{r?.still ? (r.found ? "found in the code" : r.at.side === "before" ? "old code" : "new code") : r?.when === "last" ? "last ran" : r?.when === "first" ? "comes next" : r?.found ? "found in the code" : before ? "old code" : "new code"}</small>
          {who}
          {up}
        </div>
        {r ? <Path r={r} onWho={onWho} loading={loading} {...places} /> : <p>{none}</p>}
      </section>
      {sizes && <div className="sl-sizes" ref={sizes} aria-hidden>{ways!.map((w, i) => <div key={i} className="sl-stack"><div><h3>Call stack</h3><small>now</small>{who}</div><Path r={w} onWho={onWho} loading={loading} {...places} /></div>)}</div>}
    </>)}
    </Split>
  );
}

/** How high the highest of `ways` is: they are drawn for it, out of sight, and are gone (`sizes` null) before anybody sees the page; again for another
 * width of the window. On a phone the code may be out of sight itself: then once it is shown, before that is drawn. */
function useNeed(ways: Reach[] | null): { need: number | null; sizes: React.RefObject<HTMLDivElement | null> | null } {
  const [width, setWidth] = useState(window.innerWidth), [got, setGot] = useState<{ ways: Reach[]; width: number; need: number } | null>(null), sizes = useRef<HTMLDivElement>(null);
  const known = got !== null && got.ways === ways && got.width === width;
  useEffect(() => {
    const look = () => setWidth(window.innerWidth);
    window.addEventListener("resize", look);
    return () => window.removeEventListener("resize", look);
  }, []);
  useLayoutEffect(() => {
    const el = sizes.current;
    if (!ways?.length || known || !el) return;
    const look = () => setGot({ ways, width, need: Math.max(...[...el.children].map((e) => e.scrollHeight)) });
    if (el.offsetWidth) { look(); return; }
    const shown = new ResizeObserver(() => { if (el.offsetWidth) flushSync(look); });
    shown.observe(el);
    return () => shown.disconnect();
  }, [ways, width, known]);
  return { need: ways?.length && got ? got.need : null, sizes: ways?.length && !known ? sizes : null };
}

function Path({ r, onWho, loading, ...places }: { r: Reach; onWho: () => void; loading: boolean } & Places) {
  const { stack: s, called: f, at } = r, code = SOURCES.test(at.path);
  const frames = s?.frames ?? [{ name: f?.name ?? base(at.path), path: at.path, line: null }];
  const lone = frames.length === 1 && !s?.included_by, more = !lone && !!s?.goes_on, asks = lone && (!!f || loading || !!r.still) && f?.entry !== "main";
  if (!code) return <ol><li><FrameBox frame={{ name: base(at.path), path: at.path, line: at.line }} side={at.side} here {...places} /></li><li className="sl-also">not C or C++ code</li></ol>;
  return (
    <ol>
      {asks && few(f, BOXES - (f?.name.length ?? 0)) ? <li className="sl-few" title={FOUND}><span>{knownAs(f)}</span><Few f={f} {...places} /></li> : asks && <li>{f && known(f) ? <button type="button" className="sl-frame out sl-unknown" onClick={onWho}><b>{callersOf(f)}</b></button>
        : <span className="sl-frame out sl-unknown"><b>{loading ? "looking for callers" : callersOf(f)}</b></span>}</li>}
      {more && <li title={!r.found ? "The search for callers stopped here" : f!.cut ? `Another call leads here. Only the last ${f!.way.length} are shown.` : "No single way is known from here up"}>…</li>}
      {frames.map((x, i) => {
        const last = i === frames.length - 1;
        return (
          <li key={i} aria-current={last && r.when === "now" ? "true" : undefined}>
            {(i > 0 || more || asks) && <i aria-hidden>→</i>}
            <FrameBox frame={x} side={at.side} line={last ? at.line : x.line} here={last} {...places} />
          </li>
        );
      })}
      {lone && f?.entry === "main" && <li className="sl-also">the program starts here</li>}
      {s?.included_by && <li className="sl-also">in a header</li>}
    </ol>
  );
}

/** The callers of a function by name, any of which may have called. Each leads to where it calls: beside the topic where the code has that, else in
 * Explore, which has the new code only. `inline`: in a sentence. */
function Few({ f, inline = false, ...places }: { f: Called; inline?: boolean } & Places) {
  const ws = useWs(), last = f.callers.length - 1;
  return f.callers.map((c, i) => {
    const at = c.line === null || !c.path ? null : { path: c.path, side: f.side, line: c.line }, here = !!at && places.canShow(at);
    const to = at && !here && f.side === "after" ? ws.link(place({ kind: "whole" }, { open: { file: at.path, line: at.line } })) : null;
    const name = spell(c.name || "outside functions"), says = at ? `${at.path}, line ${at.line}` : c.path;
    return (
      <Fragment key={i}>{i > 0 && <span>{i === last ? " or " : ", "}</span>}
        {!inline ? <FrameBox frame={c} side={f.side} to={to} {...places} />
          : to ? <Link to={to} title={`${says}, in Explore`}>{name}</Link>
          : here ? <button type="button" className="link" title={says} onClick={() => places.onPick(at)}>{name}</button> : <span title={says}>{name}</span>}</Fragment>);
  });
}

/** The same in one row, for a topic none of whose lines has a known path. */
function OneLine({ r, who, loading, canShow, onPick }: { r: Reach | null; who: ReactNode; loading: boolean } & Places) {
  const f = r?.called, words = r && `${spell(base(r.at.path))}:${r.at.line}`;
  const nowhere = !!r?.stack?.included_by && !f && !r.stack.frames.at(-1)!.name;           // a header's line in no function
  return (
    <section className="sl-stack line" aria-label="Call stack">
      <div><h3>Call stack</h3>{who}</div>
      {!r ? <p>No line runs yet.</p> : (
        <p>{(r.when === "last" || f) && <span>{r.when === "last" && "Last ran: "}{f && <>In <b title={`${f.name}()`}>{spell(f.name)}()</b> </>}</span>}<span>
          {canShow(r.at) ? <button type="button" className="link" title={`${r.at.path}, line ${r.at.line}`} onClick={() => onPick(r.at)}>{words}</button> : <span title={r.at.path}>{words}</span>}
          {!SOURCES.test(r.at.path) ? ", not C or C++ code." : nowhere ? ", in a header. No function here." : f?.entry === "main" ? ". The program starts here." : loading ? "." : few(f, ROW) ? <>. {sentence(knownAs(f))} <Few f={f} inline canShow={canShow} onPick={onPick} />.</> : `. ${sentence(callersOf(f))}.`}</span></p>)}
    </section>
  );
}

/** What stands under the code, as high as the reader made it, as far as the code keeps the lines it needs (slides.css). `at`: what it shows, and `need` the height for it.
 * `up` says how many calls are above what is in sight, and leads there: to the first, or on a phone, which shows few at once, to those just before. */
function Split({ at, need, children }: { at: unknown; need: number | null; children: (ref: React.RefObject<HTMLElement | null>, high: number | null, up: ReactNode) => ReactNode }) {
  const [above, setAbove] = useState(0);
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
  useLayoutEffect(() => {                                  // where it is now is in sight, its callers above it; so too when it gets another size, or is shown
    const el = box.current!, tell = () => {
      const top = el.getBoundingClientRect().top - 1;
      setAbove([...el.querySelectorAll(".sl-frame")].filter((f) => f.getBoundingClientRect().top < top).length);
    }, look = () => {
      el.classList.remove("tall");                         // the words of `up` take room beside the path: from the start, or it would wrap anew under them
      el.classList.toggle("tall", el.scrollHeight > el.clientHeight + 1);
      const here = [...el.querySelectorAll(".sl-frame")].at(-1);
      el.scrollTop = here ? el.scrollTop + here.getBoundingClientRect().bottom - el.getBoundingClientRect().bottom + 7 : 0;
      tell();
    };
    look();
    const seen = new ResizeObserver(look);
    seen.observe(el);
    el.addEventListener("scroll", tell, { passive: true });
    return () => { seen.disconnect(); el.removeEventListener("scroll", tell); };
  }, [at, need]);
  const first = () => {                                    // the first of them whole, also where what stands before it takes a row
    const el = box.current!, end = (f: Element) => f.getBoundingClientRect().bottom - el.getBoundingClientRect().bottom;
    if (need !== null && matchMedia(PHONE).matches) el.scrollTop += end([...el.querySelectorAll(".sl-frame")][above - 1]) + 2;                      // with the room under it
    else {
      el.scrollTop = 0;
      el.scrollTop = end(el.querySelector(".sl-frame")!) + 7;
    }
    el.focus({ preventScroll: true });
  };
  const up = above > 0 && <button type="button" className="link sl-up" onClick={first}>{above} more above</button>;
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
      {children(box, high, up)}
    </>
  );
}
