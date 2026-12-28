import { type CSSProperties, type ReactNode, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AiName } from "../components/AiText";
import { Post } from "../guided/End";
import Prose from "../guided/Prose";
import { spell } from "../guided/text";
import { useWs } from "../workspace/context";
import { COLS, placed } from "./map";
import { allReviewed, topicsOf } from "./order";
import type { SlidesView } from "./types";

const NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
const ofCls = (cls: number[]): string => {
  const all = [...new Set(cls)].sort((a, b) => a - b), run = all.length > 2 && all.at(-1)! - all[0] === all.length - 1;
  return all.length < 2 ? `changelist ${all[0] ?? ""}` : run ? `changelists ${all[0]} to ${all.at(-1)}` : `changelists ${all.slice(0, -1).join(", ")} and ${all.at(-1)}`;
};

/** The review in one look: what it is about, where its batches land, and what was wrong or needed in each. */
export default function Overview({ view: v, done, to, nav, lost }:
  { view: SlidesView; done: (key: string) => boolean; to: (batch: number) => string; nav: ReactNode; lost: number | null }) {
  const { detail } = useWs().data, [map, setMap] = useState(false), n = v.batches.length, reviewed = v.batches.filter((b) => done(b.key)).length;
  return (
    <div tabIndex={-1} className={`sl-overview${map ? " with-map" : ""}`}>
      <div className="sl-about">
        <h1 tabIndex={-1}><AiName><Prose text={v.headline} /></AiName></h1>
        <p className="muted">{lost !== null ? <span role="status">There is no batch {lost} here. </span> : null}{spell(detail!.review.title)}, {ofCls(detail!.cls.map((c) => c.cl))}, in {NUMBERS[n] ?? n} {n === 1 ? "batch" : "batches"}. Each starts with the issue, then shows how the change solves it.</p>
      </div>
      {v.systems.length > 0 && <Map view={v} done={done} to={to} />}
      <section className="sl-list" aria-labelledby="sl-list">
        <h2 id="sl-list">{reviewed && reviewed === n ? allReviewed(n) : reviewed ? `${reviewed} of ${n} reviewed` : "What was wrong or needed"}</h2>
        <ol>
          {v.batches.map((b) => {
            const ok = done(b.key), first = topicsOf(b)[0];
            return (
              <li key={b.key} className={ok ? "done" : undefined}>
                <Link to={to(b.n)}><span className={`sl-n${ok ? " ok" : ""}`}>{ok ? <><span aria-hidden>✓</span><span className="vh">Reviewed: </span></> : b.n}</span>
                  <span className="sl-what"><Prose text={first?.title ?? b.title} /></span><small><Prose text={b.short} /></small></Link>
              </li>
            );
          })}
        </ol>
        <Post />
      </section>
      <div className="sl-start">{nav}</div>
      {v.systems.length > 0 && <button type="button" className="sl-btn sl-showmap" aria-pressed={map} onClick={() => setMap(!map)}>{map ? "Show the list" : "Show the map"}</button>}
    </div>
  );
}

/** The parts of the code, with the batches that land in each, and what passes between neighbours. */
function Map({ view: v, done, to }: { view: SlidesView; done: (key: string) => boolean; to: (batch: number) => string }) {
  const { cells, joins, rest } = useMemo(() => placed(v.systems, v.passes), [v]);
  const cell = (i: number): CSSProperties => ({ gridColumn: (i % COLS) * 2 + 1, gridRow: Math.floor(i / COLS) * 2 + 1 });
  const box = useRef<HTMLElement>(null);
  useLayoutEffect(() => {                                  // what a system does has as many lines as the map has room for, all of them the same
    const el = box.current!, fit = () => {
      for (let lines = 4; lines > 0; lines--) {
        el.style.setProperty("--does", String(lines));
        if (el.scrollHeight <= el.clientHeight) break;
      }
    };
    fit();
    const seen = new ResizeObserver(fit);
    seen.observe(el);
    return () => seen.disconnect();
  }, [v]);
  return (
    <section ref={box} className={`sl-map${v.systems.length > 4 ? " many" : ""}`} aria-label="Where the batches land">
      <div className="sl-grid" style={{ gridTemplateRows: Array.from({ length: Math.ceil(cells.length / COLS) }, () => "auto").join(" minmax(12px, auto) ") }}>
        {cells.map((c, i) => (
          <div key={c.name} className="sl-sys" style={cell(i)}>
            <b>{spell(c.name)}</b>
            {c.batches.map((n) => {
              const b = v.batches.find((x) => x.n === n);
              return b && <Link key={n} to={to(n)}><i aria-hidden className={done(b.key) ? "ok" : ""} />{done(b.key) && <span className="vh">Reviewed: </span>}<Prose text={b.short} /></Link>;
            })}
            <small title={spell(c.does)}><Prose text={c.does} /></small>
          </div>
        ))}
        {joins.map((j) => {
          const a = Math.min(j.from, j.to), b = Math.max(j.from, j.to), down = b - a === COLS, back = j.from > j.to;
          return (
            <div key={`${j.from} ${j.to}`} className={`sl-join${down ? " down" : ""}${back ? " back" : ""}`}
                 style={down ? { gridColumn: (a % COLS) * 2 + 1, gridRow: Math.floor(a / COLS) * 2 + 2 } : { gridColumn: 2, gridRow: Math.floor(a / COLS) * 2 + 1 }}>
              <span className="vh">{spell(j.src)} to {spell(j.dst)}: </span><span><Prose text={j.text} /></span>
            </div>
          );
        })}
      </div>
      <p>{rest.map((p, i) => <span key={i}>{spell(p.src)} → {spell(p.dst)}: <Prose text={p.text} />. </span>)}Green: you have reviewed it.</p>
    </section>
  );
}
