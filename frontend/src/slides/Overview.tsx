import { type CSSProperties, type ReactNode, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AiName } from "../components/AiText";
import Prose from "../guided/Prose";
import { count, spell } from "../guided/text";
import { useWs } from "../workspace/context";
import { at as place } from "../workspace/address";
import CommentsPanel from "./CommentsPanel";
import { toDraft } from "./draft";
import { COLS, placed as inCells } from "./map";
import { allReviewed, OTHER, topicsOf } from "./order";
import { unsureSaid } from "./lacks";
import Missing from "./Missing";
import type { Placed } from "./places";
import PostReview from "./PostReview";
import Share, { Shared } from "./Share";
import type { Slide, SlidesView } from "./types";

const NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
const ofCls = (cls: number[]): string => {
  const all = [...new Set(cls)].sort((a, b) => a - b), run = all.length > 2 && all.at(-1)! - all[0] === all.length - 1;
  return all.length < 2 ? `changelist ${all[0] ?? ""}` : run ? `changelists ${all[0]} to ${all.at(-1)}` : `changelists ${all.slice(0, -1).join(", ")} and ${all.at(-1)}`;
};

/** Whether a title says already which changelists it is about. */
const names = (title: string, cls: number[]) => cls.every((cl) => cl !== Math.min(...cls) && cl !== Math.max(...cls) || new RegExp(`(?<!\\d)${cl}(?!\\d)`).test(title));

/** The review in one look: what it is about, where its batches land, and what was wrong or needed in each. `comments`: what was said stands in
 * the place of the list, `comment` the one that was asked for, `draft` what is written and was gone to. `lost`: what the address names and isn't here. `shared`: its creator
 * has just shared it. */
export default function Overview({ view: v, done, to, nav, lost, placed, comments, comment, draft, shared }:
  { shared: boolean; view: SlidesView; done: (key: string) => boolean; to: (batch: number) => string; nav: ReactNode; lost: string; placed: Placed; comments: boolean; comment: number | null; draft: string | null }) {
  const ws = useWs(), { detail } = ws.data, unsent = placed.drafts.filter((d) => d.text).length, box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = comment === null ? null : box.current!.querySelector<HTMLElement>(`[data-comment="${comment}"]`);
    el?.scrollIntoView({ block: "nearest" });
    el?.focus({ preventScroll: true });
  }, [comment]);
  useLayoutEffect(() => { if (draft !== null) toDraft(box.current!, draft); }, [draft, comment]);
  const [map, setMap] = useState(false), n = v.batches.length, reviewed = v.batches.filter((b) => done(b.key)).length;
  return (
    <div ref={box} tabIndex={-1} className={`sl-overview${map ? " with-map" : ""}`}>
      <div className="sl-about">
        <h1 tabIndex={-1}><AiName><Prose text={v.headline} /></AiName></h1>
        {shared && <Shared />}
        <p className="muted">{lost && <span role="status">{lost} </span>}{spell(detail!.review.title)}{!names(detail!.review.title, detail!.cls.map((c) => c.cl)) && `, ${ofCls(detail!.cls.map((c) => c.cl))}`}, in {NUMBERS[n] ?? n} {n === 1 ? "batch" : "batches"}. Each starts with the issue, then shows how the change solves it.{ws.side && detail!.review.shared_at === null && " Reviewers see this once you share it."}</p>
      </div>
      {v.systems.length > 0 && <Map view={v} look={(b) => (done(b.key) ? { cls: "ok", says: "Reviewed: " } : { cls: "", says: "" })} to={to} legend={ws.side ? "" : "Green: you have reviewed it."} />}
      <section className="sl-list" aria-labelledby="sl-list">
        <div className="sl-listhead">
          <h2 id="sl-list">{comments ? "Comments" : reviewed && reviewed === n ? allReviewed(n) : reviewed ? `${reviewed} of ${n} reviewed` : "What was wrong or needed"}</h2>
          <Link className="sl-btn" title={comments ? undefined : "All that was said in this review"} to={ws.link(place({ kind: "guided", ...(comments ? {} : { spot: "comments" }) }))}>
            {comments ? "Back to the issues" : <>Comments{placed.roots.length > 0 && ` ${placed.roots.length}`}{unsent > 0 && <>, <b>{unsent} not sent</b></>}</>}</Link>
        </div>
        {comments ? <CommentsPanel view={v} placed={placed} /> : <><ol>
          {v.batches.map((b) => {
            const ok = done(b.key), first = topicsOf(b)[0];
            return (
              <li key={b.key} className={ok ? "done" : undefined}>
                <Link to={to(b.n)}><span className={`sl-n${ok ? " ok" : ""}`}>{ok ? <><span aria-hidden>✓</span><span className="vh">Reviewed: </span></> : b.n}</span>
                  <span className="sl-what"><Prose text={first?.title ?? b.title} /></span><small><Prose text={b.short} /></small></Link>
              </li>
            );
          })}
          {v.stray.length > 0 && <li><Link to={to(OTHER)}><span className="sl-n" aria-hidden>+</span><span className="sl-what">Changed code that is in no batch</span><small>{count(v.stray.length, "file")}</small></Link></li>}
        </ol>
        {ws.side && <div className="sl-post"><Missing /><Share lands unsure={unsureSaid(v)} /></div>}<PostReview /></>}
      </section>
      <div className="sl-start">{nav}</div>
      {v.systems.length > 0 && <button type="button" className="sl-btn sl-showmap" aria-pressed={map} onClick={() => setMap(!map)}>{map ? "Show the list" : "Show the map"}</button>}
    </div>
  );
}

/** The parts of the code, with the batches that land in each, and what passes between neighbours. `look`: the colour of a batch and what it says,
 * `legend` in words. */
export function Map({ view: v, look, to, legend }: { view: SlidesView; look: (b: Slide) => { cls: string; says: string }; to: (batch: number) => string; legend: string }) {
  const { cells, joins, rest } = useMemo(() => inCells(v.systems, v.passes), [v]);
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
              return b && <Link key={n} to={to(n)}><i aria-hidden className={look(b).cls} />{look(b).says && <span className="vh">{look(b).says}</span>}<Prose text={b.short} /></Link>;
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
      <p>{rest.map((p, i) => <span key={i}>{spell(p.src)} → {spell(p.dst)}: <Prose text={p.text} />. </span>)}{legend}</p>
    </section>
  );
}
