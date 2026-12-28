/** The picture of an animated scene at a moment (spec 2026-12-25-animated-scenes §3), without a control: whoever shows it says which
 * moment. Its styles are in scenes.css. */
import { type CSSProperties, useMemo } from "react";
import { place, type Plan, planOf, planWide, type Shape } from "./layout";
import { LINE, reckon } from "./words";
import { type Act, at, running, type Scene, upTo } from "./scene";

export type Side = "before" | "now";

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

/** `t`: seconds into the act `side`. `step`: only what is told up to the end of this step counts, from 0; none: the whole act. Both acts of a
 * scene are drawn as high as each other, and what is in both stands in one place. `aspect`: of a room that is low and wide;
 * `drawn`: the plan, where whoever shows it has made one. */
export function Picture({ scene, side, t, step, aspect, drawn, style }:
  { scene: Scene; side: Side; t: number; step?: number; aspect?: number; drawn?: Plan | null; style?: CSSProperties }) {
  const plan = useMemo(() => {
    if (drawn) return drawn;
    const acts = [scene.before, scene.now].filter((a): a is Act => !!a);
    return aspect ? planWide(scene.layout, acts, aspect) : planOf(scene.layout, acts);
  }, [scene, aspect, drawn]);
  const act = scene[side]!, told = step === undefined ? act : upTo(act, step);
  const hot = new Set(running(told, t).filter((r) => r.line !== null).map((r) => r.thing));
  return (
    <svg className={`sc-stage sc-${scene.layout.kind}`} viewBox={`0 0 400 ${plan.height}`} aria-hidden="true" style={style}>
      {place(scene.layout, act, at(told, t), t, plan).map((s) =>
        <Drawn key={`${s.type} ${"kind" in s ? s.kind : ""} ${s.id}`} s={s} hot={hot.has(s.id) && (s.type === "thing" || s.type === "line")} />)}
    </svg>
  );
}
