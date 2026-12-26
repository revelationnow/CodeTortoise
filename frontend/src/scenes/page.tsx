/** A page of animated scenes by itself, made from data (built by vite.scenes.config.ts into one script, scenes.js). The
 * page that loads it holds `<script type="application/json" id="data">`, in which "<" is written as \u003c. */
import { StrictMode, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import baseStyles from "../styles.css?inline";
import { useTheme } from "../theme";
import type { Row, Scene } from "./scene";
import { ScenePlayer, SceneStill, type Side } from "./ScenePlayer";
import sceneStyles from "./scenes.css?inline";

interface Drawing { scene: Scene; rows: Row[]; notes: string[]; marked: boolean }      // marked: the one suggested
interface Item { heading: string; paragraphs: string[]; scenes: Drawing[] }
interface Data { title: string; items: Item[] }

declare global {
  interface Window {
    /** Leaves nothing on the page but the end of a step, 800 wide, drawn by the time it returns. All counted from 0. */
    sceneStill: (item: number, scene: number, act: Side, step: number) => void;
  }
}

function Page({ data }: { data: Data }) {
  useTheme();
  return (
    <main className="sc-page">
      <h1>{data.title}</h1>
      {data.items.map((item, n) => <Chapter key={n} item={item} />)}
    </main>
  );
}

function Chapter({ item }: { item: Item }) {
  const [open, setOpen] = useState(() => Math.max(0, item.scenes.findIndex((s) => s.marked)));
  const drawing = item.scenes[open], heading = useRef<HTMLHeadingElement>(null), chosen = useRef(false);
  useEffect(() => {                              // the one opened takes the place of the one above, which may be out of sight
    if (!chosen.current) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "start", behavior: still ? "auto" : "smooth" });
  }, [open]);
  return (
    <article>
      <h2>{item.heading}</h2>
      {item.paragraphs.map((p, n) => <p key={n}>{p}</p>)}
      {drawing && (
        <section className="sc-open" aria-label={drawing.scene.name}>
          <h3 ref={heading} tabIndex={-1}>{drawing.scene.name}</h3>
          <p>{drawing.scene.pitch}</p>
          {drawing.notes.map((note, n) => <p key={n}>{note}</p>)}
          <ScenePlayer key={open} scene={drawing.scene} rows={drawing.rows} />
          <h3>Is this right? The code doesn’t say</h3>
          <ul>{drawing.scene.confirm.map((said, n) => <li key={n}>{said}</li>)}</ul>
        </section>
      )}
      {item.scenes.length > 1 && (
        <div className="sc-others">
          {item.scenes.map((s, n) => n !== open && (
            <section key={n} aria-label={s.scene.name}>
              <ScenePlayer scene={s.scene} rows={s.rows} small />
              <h3>{s.scene.name}</h3>
              <p>{s.scene.pitch}</p>
              <button type="button" onClick={() => { chosen.current = true; setOpen(n); }} aria-label={`Open ${s.scene.name}`}>Open</button>
            </section>
          ))}
        </div>
      )}
    </article>
  );
}

const data = JSON.parse(document.getElementById("data")!.textContent!) as Data;
const style = document.createElement("style"), box = document.createElement("div");
style.textContent = baseStyles + sceneStyles;
document.head.append(style);
document.body.append(box);
document.title = data.title;
const root = createRoot(box);
flushSync(() => root.render(<StrictMode><Page data={data} /></StrictMode>));

window.sceneStill = (item, scene, act, step) => {
  const drawing = data.items[item]?.scenes[scene];
  if (!drawing?.scene[act]?.steps[step]) throw new Error(`there is no step ${step} in ${act} of scene ${scene} of item ${item}`);
  flushSync(() => root.render(<SceneStill scene={drawing.scene} side={act} step={step} />));
};
