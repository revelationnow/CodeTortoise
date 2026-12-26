/** The one player for animated scenes (spec 2026-12-25-animated-scenes §3, §6). Everything it shows is worked out from the
 * scene and the moment (scene.ts, layout.ts); all text of a scene is put on the page as text. Its styles are in
 * scenes.css, which whoever shows a player has to load. */
import { type CSSProperties, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { load, save } from "../board/prefs";
import { place, planOf, type Plan, type Shape } from "./layout";
import { LINE, reckon } from "./words";
import { type Act, at, goesOn, type Layout, length, NEAR, type Row, running, runs, type Scene, shownCode, SOURCE, starts, stepAt, upTo, values, whereOf } from "./scene";

export type Side = "before" | "now";
type View = Side | "both";
const TITLE: Record<View, string> = { before: "Before", now: "Now", both: "Both" };
const HOW = "ct.scene.code";                    // the storage key for how the code is laid out

function useReducedMotion(): boolean {
  const query = useMemo(() => window.matchMedia("(prefers-reduced-motion: reduce)"), []);
  const [on, setOn] = useState(query.matches);
  useEffect(() => {
    const change = () => setOn(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, [query]);
  return on;
}

/** Calls `each` with the seconds since the last frame, for as long as `on`. */
function useFrames(on: boolean, each: (seconds: number) => void) {
  const now = useRef(each);
  useEffect(() => { now.current = each; });
  useEffect(() => {
    if (!on) return;
    let last = performance.now(), id = requestAnimationFrame(function frame(t) {
      now.current(Math.max(0, Math.min(0.1, (t - last) / 1000)));     // a page that was hidden goes on where it was
      last = t;
      id = requestAnimationFrame(frame);
    });
    return () => cancelAnimationFrame(id);
  }, [on]);
}

const actsOf = (scene: Scene) => [scene.before, scene.now].filter((a): a is Act => !!a);
const usePlan = (scene: Scene) => useMemo(() => planOf(scene.layout, actsOf(scene)), [scene]);

// ------------------------------------------------------------------ the picture
const drawnAs = new Map<string, number>();      // how wide this browser draws a line, in its own font
let pen: CanvasRenderingContext2D | null | undefined;

/** A line that this browser's font makes wider than the layout reckoned is squeezed into the room it has. */
function squeezed(line: string, { size, bold }: { size: number; bold: boolean }) {
  const key = `${bold ? 650 : 400} ${size}px ${line}`, room = reckon(line, size, bold);
  if (!drawnAs.has(key)) {
    pen ??= document.createElement("canvas").getContext("2d");
    if (pen) pen.font = `${bold ? 650 : 400} ${size * 10}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;      // --sans, ten times as large
    drawnAs.set(key, pen ? pen.measureText(line).width / 10 : 0);
  }
  return drawnAs.get(key)! > room + 0.5 ? { textLength: room, lengthAdjust: "spacingAndGlyphs" } : {};
}

function Words({ text }: { text: NonNullable<Extract<Shape, { type: "thing" }>["text"]> }) {
  return (
    <text fontSize={text.size} textAnchor={text.middle ? "middle" : "start"} className={text.bold ? "sc-bold" : undefined}>
      {text.lines.map((line, n) => <tspan key={n} x={text.x} y={text.y + n * text.size * LINE} dy=".35em" {...squeezed(line, text)}>{line}</tspan>)}
    </text>
  );
}

function Drawn({ s, hot }: { s: Shape; hot: boolean }) {
  const cls = `sc-look-${s.look}${hot ? " sc-hot" : ""}`;
  if (s.type === "line") {
    const { x1, y1, x2, y2, bend } = s, l = Math.hypot(x2 - x1, y2 - y1) || 1;
    const mx = (x1 + x2) / 2 - ((y2 - y1) / l) * bend, my = (y1 + y2) / 2 + ((x2 - x1) / l) * bend;
    return <path className={`sc-${s.kind} ${cls}`} data-id={s.id} opacity={s.opacity} d={`M${x1} ${y1}Q${mx} ${my} ${x2} ${y2}`} />;
  }
  const kind = s.type === "thing" ? s.kind : s.type;
  return (
    <g className={`sc-${kind} ${cls}`} data-id={s.id} opacity={s.opacity}>
      {s.type !== "words" && <rect x={s.x} y={s.y} width={s.w} height={s.h} rx={kind === "dot" ? Math.min(s.w, s.h) / 2 : s.type === "area" ? 8 : 4} />}
      {s.text && <Words text={s.text} />}
    </g>
  );
}

/** The stage at a moment. `act` is the whole act, and `told` what of it counts: all, or up to the end of a step. */
function Stage({ layout, plan, act, told, t }: { layout: Layout; plan: Plan; act: Act; told: Act; t: number }) {
  const hot = new Set(running(told, t).filter((r) => r.line !== null).map((r) => r.thing));
  return (
    <svg className={`sc-stage sc-${layout.kind}`} viewBox={`0 0 400 ${plan.height}`} aria-hidden="true">
      {place(layout, act, at(told, t), t, plan).map((s) =>
        <Drawn key={`${s.type} ${"kind" in s ? s.kind : ""} ${s.id}`} s={s} hot={hot.has(s.id) && (s.type === "thing" || s.type === "line")} />)}
    </svg>
  );
}

const endOf = (act: Act, step: number) => { const told = upTo(act, step); return { told, t: length(told) }; };

/** One picture, for a page of its own: the end of a step, from 0. */
export function SceneStill({ scene, side, step }: { scene: Scene; side: Side; step: number }) {
  const plan = usePlan(scene), act = scene[side];
  if (!act?.steps[step]) throw new Error(`${scene.name} has no step ${step} in "${side}"`);
  return <div className="sc-scene sc-still"><Stage layout={scene.layout} plan={plan} act={act} {...endOf(act, step)} /></div>;
}

// ------------------------------------------------------------------ a preview that plays by itself
function Preview({ scene }: { scene: Scene }) {
  const plan = usePlan(scene), reduced = useReducedMotion(), box = useRef<HTMLDivElement>(null);
  const [t, setT] = useState(() => length(scene.before ?? scene.now)), [seen, setSeen] = useState(false);
  useEffect(() => {
    const eye = new IntersectionObserver(([e]) => setSeen(e.isIntersecting));
    eye.observe(box.current!);
    return () => eye.disconnect();
  }, []);
  const plays = seen && !reduced;
  useFrames(plays, (d) => setT((was) => was + d));
  const first = scene.before ? length(scene.before) + 1 : 0, u = t % (first + length(scene.now) + 1);
  const side: Side = u < first ? "before" : "now", act = scene[side]!;
  // standing still it shows how the act ends: how it begins may be an empty stage
  const shown = !plays ? endOf(act, act.steps.length - 1) : { told: act, t: Math.min(side === "now" ? u - first : u, length(act)) };
  return (
    <div className="sc-scene sc-small" ref={box}>
      <span className={`sc-side-name sc-${side}`}>{TITLE[side]}</span>
      <Stage layout={scene.layout} plan={plan} act={act} {...shown} />
    </div>
  );
}

// ------------------------------------------------------------------ the player
/** `stepwise`: each step is shown as it ends, without the movement to it (reduced motion). */
interface Moment { view: View; t: number; playing: boolean; slow: boolean; stepwise: boolean }
type Action = { do: "tick"; seconds: number } | { do: "play" | "pause" | "slow" } | { do: "view"; view: View; play: boolean } | { do: "step"; to: number } | { do: "go"; to: number; view?: View };

/** How long Before stands still at its end before it plays on into Now. */
const REST = 1.4;

function play(scene: Scene, reduced: boolean) {
  return (m: Moment, a: Action): Moment => {
    const len = lengthOf(scene, m.view);
    switch (a.do) {
      case "tick": {
        const t = m.t + a.seconds * (m.slow ? 0.5 : 1);
        if (m.view !== "before") return t >= len ? { ...m, t: len, playing: false } : { ...m, t };
        return t >= len + REST ? { ...m, view: "now", t: 0 } : { ...m, t };
      }
      case "play": return { ...m, playing: true, stepwise: reduced, t: m.t >= len ? 0 : m.t };
      case "pause": return { ...m, playing: false };
      case "slow": return { ...m, slow: !m.slow };
      case "view": return { ...m, view: a.view, t: 0, playing: a.play, stepwise: reduced };
      case "step": return { ...m, t: a.to, playing: false, stepwise: reduced };
      case "go": return { ...m, view: a.view ?? m.view, t: a.to, playing: false, stepwise: false };
    }
  };
}

const sidesOf = (scene: Scene, view: View): Side[] => (view === "both" ? (["before", "now"] as const).filter((s) => scene[s]) : [view]);
const lengthOf = (scene: Scene, view: View) => Math.max(...sidesOf(scene, view).map((s) => length(scene[s]!)));

/** A little way in from `start`, so that what begins there can be seen: a line that is lit has its thing on the stage. */
const into = (start: number, end: number) => start + Math.min(0.2, (end - start) / 2);

/** The moment a line is run at, the next one after `t` or else the first. */
function momentOf(act: Act, excerpt: number, line: number | null, t: number): number | null {
  const all = runs(act), hits = line === null ? [] : all.filter((r) => r.line === line && (r.excerpt ?? 0) === excerpt);
  const hit = hits.find((r) => r.start > t + 0.05) ?? hits[0];
  if (!hit) return null;
  const next = all.find((r) => r.start > hit.start + NEAR && (r.actor ?? "") === (hit.actor ?? ""));
  return into(hit.start, next?.start ?? length(act));
}

export function ScenePlayer({ scene, rows, small = false }: { scene: Scene; rows: Row[]; small?: boolean }) {
  return small ? <Preview scene={scene} /> : <Player scene={scene} rows={rows} />;
}

function Player({ scene, rows }: { scene: Scene; rows: Row[] }) {
  const plan = usePlan(scene), reduced = useReducedMotion();
  const [m, act] = useReducer(play(scene, reduced), null, (): Moment =>
    ({ view: scene.before ? "before" : "now", t: 0, playing: false, slow: false, stepwise: reduced }));
  useFrames(m.playing, (seconds) => act({ do: "tick", seconds }));

  const len = lengthOf(scene, m.view), t = Math.min(m.t, len);
  const shown = sidesOf(scene, m.view).map((side) => {
    const whole = scene[side]!, step = stepAt(whole, t);
    return { side, act: whole, step, ...(m.stepwise ? endOf(whole, step) : { told: whole, t: Math.min(t, length(whole)) }) };
  });
  const marks = [...new Set(shown.flatMap((s) => starts(s.act)))].sort((a, b) => a - b);
  const begun = marks.map((x, n) => into(x, marks[n + 1] ?? len)), now = marks.filter((x) => x <= t + NEAR).length - 1;
  const next = begun[now + 1] ?? len;
  // from well into a step back to its beginning, from there to the one before
  const back = begun[!m.stepwise && t > begun[now] + 0.05 ? now : Math.max(0, now - 1)];

  const toLine = (row: Row, side?: Side) => {
    const order: Side[] = side ? [side] : m.view === "both" ? ["now", "before"] : m.view === "now" ? ["now", "before"] : ["before", "now"];
    for (const s of order) {
      const here = m.view === "both" || m.view === s, to = scene[s] && momentOf(scene[s], row.excerpt, s === "now" ? row.new : row.old, here ? t : -1);
      if (to != null) return act({ do: "go", to, view: here ? m.view : s });
    }
  };

  return (
    <div className="sc-scene">
      <div className="sc-player">
        <div className="sc-stages">
          {shown.map((s) => (
            <figure key={s.side}>
              <span className={`sc-side-name sc-${s.side}`}>{TITLE[s.side]}</span>
              <Stage layout={scene.layout} plan={plan} act={s.act} told={s.told} t={s.t} />
              <figcaption>
                {/* the others hold the room open, so that nothing below moves when a longer sentence comes */}
                {s.act.steps.map((x, n) => <span key={n} className="sc-hold" aria-hidden="true">{x.text}<small>Step {n + 1}</small></span>)}
                <span className="sc-told" aria-live={m.playing ? "off" : "polite"}>{s.act.steps[s.step].text}
                  <small>Step {s.step + 1} of {s.act.steps.length}. {SOURCE[s.act.steps[s.step].source]}</small></span>
              </figcaption>
            </figure>
          ))}
        </div>
        <div className="sc-controls">
          <div>
            <button type="button" className="sc-play" onClick={() => act({ do: m.playing ? "pause" : "play" })}>{m.playing ? "Pause" : t >= len ? "Play again" : "Play"}</button>
            <button type="button" onClick={() => act({ do: "step", to: back })}>Back a step</button>
            <button type="button" onClick={() => act({ do: "step", to: next })}>Next step</button>
            <input type="range" min={0} max={len} step={0.01} value={t} aria-label="Moment in the scene"
              aria-valuetext={`${t.toFixed(1)} of ${len.toFixed(1)} seconds, step ${shown.at(-1)!.step + 1}`}
              onChange={(e) => act({ do: "go", to: Number(e.target.value) })}
              onKeyDown={(e) => {                // the arrows go by a quarter of a second, not by the hundredth a finger can
                const by = { ArrowRight: 0.25, ArrowUp: 0.25, ArrowLeft: -0.25, ArrowDown: -0.25 }[e.key];
                if (by) { e.preventDefault(); act({ do: "go", to: Math.max(0, Math.min(len, t + by)) }); }
              }} />
          </div>
          <div>
            {scene.before && (
              <span className="sc-choice" role="group" aria-label="Which version of the code">
                {(["before", "now", "both"] as const).map((v) =>
                  <button type="button" key={v} aria-pressed={m.view === v} onClick={() => act({ do: "view", view: v, play: !reduced })}>{TITLE[v]}</button>)}
              </span>
            )}
            <button type="button" onClick={() => act({ do: "slow" })}>{m.slow ? "Speed: half" : "Speed: normal"}</button>
          </div>
        </div>
        <div className="sc-reading">
          {rows.length > 0 && <Code scene={scene} rows={rows} shown={shown} both={m.view === "both"} toLine={toLine} />}
          <State scene={scene} shown={shown} stepwise={m.stepwise} />
        </div>
      </div>
      <details className="sc-as-list">
        <summary>All steps as a list</summary>
        {(["before", "now"] as const).map((side) => scene[side] && (
          <section key={side}>
            <h4 className={`sc-side-name sc-${side}`}>{TITLE[side]}</h4>
            <ol>{scene[side].steps.map((s, n) => <li key={n}>{s.text} <small>{SOURCE[s.source]}</small></li>)}</ol>
          </section>
        ))}
      </details>
    </div>
  );
}

/** An act that is shown: at `t`, with the steps `told` by then. */
interface Told { side: Side; act: Act; told: Act; t: number; step: number }

// ------------------------------------------------------------------ the code
type Pair = { before?: Row; now?: Row };

/** Side by side: a line that stays is in both columns, and removed lines stand beside those added in their place. */
function pairs(rows: Row[]): Pair[] {
  const out: Pair[] = [];
  let removed: Row[] = [], added: Row[] = [];
  const flush = () => {
    for (let i = 0; i < Math.max(removed.length, added.length); i++) out.push({ before: removed[i], now: added[i] });
    removed = []; added = [];
  };
  for (const r of rows) {
    if (r.new === null) { if (added.length) flush(); removed.push(r); }
    else if (r.old === null) added.push(r);
    else { flush(); out.push({ before: r, now: r }); }
  }
  flush();
  return out;
}

const depth = (text: string) => text.length - text.trimStart().length;

function Code({ scene, rows, shown, both, toLine }: { scene: Scene; rows: Row[]; shown: Told[]; both: boolean; toLine: (row: Row, side?: Side) => void }) {
  const [split, setSplit] = useState(() => load<unknown>(HOW, "stacked") === "split");
  const choose = (on: boolean) => { save(HOW, on ? "split" : "stacked"); setSplit(on); };
  const lit = shown.map((s) => ({ side: s.side, all: running(s.told, s.t) }));
  const several = new Map((["before", "now"] as const).map((side) => [side, new Set(scene[side] ? runs(scene[side]).map((r) => r.actor) : []).size > 1]));
  const ever = useMemo(() => new Set((["before", "now"] as const).flatMap((side) =>
    scene[side] ? runs(scene[side]).map((r) => `${side} ${r.excerpt ?? 0} ${r.line}`) : [])), [scene]);

  const excerpts = useMemo(() => shownCode(scene.code, rows), [scene, rows]);
  const deepest = useMemo(() => {                // how deep each file goes: a narrow box draws all of its depths closer together
    const all = new Map<string, number>();
    scene.code.forEach(({ path }, n) => all.set(path, Math.max(all.get(path) ?? 1, ...excerpts[n].map((r) => depth(r.text)))));
    return all;
  }, [scene, excerpts]);

  const line = (row: Row | undefined, key: string, side?: Side) => {
    if (!row) return <span className="sc-line sc-gap" key={key} />;
    const number = (s: Side) => (s === "now" ? row.new : row.old);
    const on = lit.filter((l) => !side || l.side === side)
      .map((l) => ({ side: l.side, all: l.all.filter((r) => r.line !== null && r.excerpt === row.excerpt && r.line === number(l.side)) })).filter((l) => l.all.length);
    const who = on.map((l) => {
      const actors = several.get(l.side) ? l.all.map((r) => r.actor).join(", ") : "";
      return both && !side ? TITLE[l.side] + (actors && `: ${actors}`) : actors;
    }).filter(Boolean).join("; ");
    const off = !both && (side ? side !== shown[0].side : number(shown[0].side) === null);
    const cls = ["sc-line", row.old === null && "sc-added", row.new === null && "sc-removed", on.length && "sc-on", off && "sc-off"].filter(Boolean).join(" ");
    const deep = depth(row.text), room = { "--sc-deep": deep, "--sc-deepest": deepest.get(scene.code[row.excerpt].path) } as CSSProperties;
    const words = <><i>{row.old === null ? "+" : row.new === null ? "-" : " "}</i><code>{deep > 0 && <span style={room}>{row.text.slice(0, deep)}</span>}<span>{row.text.slice(deep) || " "}</span></code>{who && <b>{who}</b>}</>;
    return (side ? [side] : (["before", "now"] as const)).some((s) => number(s) !== null && ever.has(`${s} ${row.excerpt} ${number(s)}`))
      ? <button type="button" key={key} className={cls} aria-current={on.length ? "true" : undefined} onClick={() => toLine(row, side)}>{words}</button>
      : <span key={key} className={cls}>{words}</span>;
  };

  return (
    <section className="sc-code" aria-label="The code">
      <p>The line that runs now. Tap a line to go there.</p>
      <span className="sc-choice" role="group" aria-label="How the code is shown">
        <button type="button" aria-pressed={!split} onClick={() => choose(false)}>Stacked</button>
        <button type="button" aria-pressed={split} onClick={() => choose(true)}>Side by side</button>
      </span>
      {scene.code.map((e, n) => {
        const own = excerpts[n], last = scene.code[n - 1], same = e.path === last?.path;
        return (
          <div key={n}>
            {!same && <h3>{e.path}</h3>}
            {same && !goesOn(last, e) && <span className="sc-between" aria-hidden="true">⋮</span>}
            <p className="sc-where">{whereOf(e)}</p>
            {split
              ? <div className="sc-lines sc-split"><b>Before</b><b>Now</b>{pairs(own).flatMap((p, i) => [line(p.before, `${i}b`, "before"), line(p.now, `${i}n`, "now")])}</div>
              : <div className="sc-lines">{own.map((r, i) => line(r, `${i}`))}</div>}
          </div>
        );
      })}
    </section>
  );
}

// ------------------------------------------------------------------ the values
function State({ scene, shown, stepwise }: { scene: Scene; shown: Told[]; stepwise: boolean }) {
  // every value has its line from the start, so that none moves when another comes; an actor's stand together
  const all = [...new Map(shown.flatMap((s) => values(scene[s.side]!, Infinity)).map((v) => [`${v.actor}\n${v.name}`, v])).entries()];
  const actors = [...new Set(all.map(([, v]) => v.actor))], names = actors.flatMap((actor) => all.filter(([, v]) => v.actor === actor));
  if (!names.length) return null;
  const now = shown.map((s) => ({ ...s, all: new Map(values(s.told, s.t).map((v) => [`${v.actor}\n${v.name}`, v])) }));
  return (
    <section className="sc-state" aria-label="State">
      <h3>State</h3>
      <p>Worked out from the code, not recorded from a run</p>
      <table>
        {now.length > 1 && <thead><tr><td />{now.map((s) => <th key={s.side} scope="col">{TITLE[s.side]}</th>)}</tr></thead>}
        <tbody>
          {names.map(([key, { actor, name }]) => (
            <tr key={key}>
              <th scope="row">{actor ? `${actor}: ${name}` : name}</th>
              {now.map((s) => {
                const v = s.all.get(key), fresh = v && v.since > 0 && (stepwise ? v.since >= starts(s.act)[s.step] - NEAR : s.t - v.since < 1.3);
                return <td key={s.side} className={fresh ? "sc-fresh" : undefined}>{v ? <>{v.value}<small>{SOURCE[v.source]}</small></> : <>{" "}<small>{" "}</small></>}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
