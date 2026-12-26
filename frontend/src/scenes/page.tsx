/** A page of animated scenes by itself, made from data (built by vite.scenes.config.ts into one script, scenes.js). The
 * page that loads it holds `<script type="application/json" id="data">`, in which "<" is written as \u003c. */
import { StrictMode, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { load, save } from "../board/prefs";
import baseStyles from "../styles.css?inline";
import { useTheme } from "../theme";
import { type Answer, type Answers, type Asked, asText, CHOICES, countOf, readAnswers } from "./answers";
import type { Row, Scene } from "./scene";
import { ScenePlayer, SceneStill, type Side } from "./ScenePlayer";
import sceneStyles from "./scenes.css?inline";

interface Drawing { scene: Scene; rows: Row[]; notes: string[]; marked: boolean }      // marked: the one suggested
interface Wish { wish: string; changed: string; status?: string; notes: string[]; first: Drawing; again: Drawing | null }
type Words = string | { code: string };           // a paragraph, or code
interface Item {
  heading: string; paragraphs: string[]; scenes: Drawing[];
  // what lab/scene_trial.py tells of a change
  id?: string; project?: string; link?: string;
  shown?: string;                                // stands for the text and scenes shown: an answer belongs to these
  mark?: string;                                 // how it came to be here, for a spare
  message?: Words[];                             // the author's words
  told?: { name: string; text: string }[];       // the text the scenes are compared with
  status?: string;                               // why it isn't whole
  none?: string;                                 // why there is no scene
  left?: string[];                               // the scenes that were left out, each with the reason
  more?: string[];                               // what else was noted while they were made
  wishes?: Wish[];
}
interface Data { title: string; items: Item[]; about?: string[]; key?: string }        // key: for the answers; without one, none are asked for

const KEPT = "ct.scenes.answers.";              // the storage key for the answers of a page

declare global {
  interface Window {
    /** Leaves nothing on the page but the end of a step, 800 wide, drawn by the time it returns. All counted from 0. */
    sceneStill: (item: number, scene: number, act: Side, step: number) => void;
  }
}

function Page({ data }: { data: Data }) {
  useTheme();
  const { key } = data, [answers, setAnswers] = useState<Answers>(() => (key ? readAnswers(load<unknown>(KEPT + key, {})) : {}));
  const under = (i: Item) => `${i.id ?? ""} ${i.shown ?? ""}`;
  const answer = (id: string, a: Answer) => {
    const all = { ...answers, [id]: { ...answers[id], ...a } };
    setAnswers(all);
    save(KEPT + key, all);
  };
  const asked = data.items.map((i): Asked => ({ id: i.id ?? "", key: under(i), heading: i.heading, none: !i.scenes.length }));
  return (
    <main className="sc-page">
      <h1>{data.title}</h1>
      {data.about?.map((p, n) => <p key={n} className="sc-about">{p}</p>)}
      {key && <Contents items={asked} answers={answers} />}
      {data.items.map((item, n) => <Chapter key={n} at={key ? placeOf(n) : undefined} item={item} answer={key && item.id ? answers[under(item)] ?? {} : null} onAnswer={(a) => answer(under(item), a)} />)}
      {key && <Copy text={asText(data.title, asked, answers)}
        kept={readAnswers(load<unknown>(KEPT + key, {}))} answers={answers} count={countOf(asked, answers)} />}
    </main>
  );
}

const LIST = "changes", placeOf = (n: number) => `change-${n + 1}`;       // where the links lead

/** What the page holds, with the answers given so far. A link leads to a heading, which takes the focus along. */
function Contents({ items, answers }: { items: Asked[]; answers: Answers }) {
  return (
    <nav aria-labelledby={LIST}>
      <h2 id={LIST} tabIndex={-1}>The changes</h2>
      <p>{countOf(items, answers)}</p>
      <ul role="list">
        {items.map(({ key, heading, none }, n) => (
          <li key={n}><a href={`#${placeOf(n)}`}><span>{heading}</span>
            {none ? <>{" "}<small>no scene</small></> : answers[key]?.clearer && <>{" "}<b>{answers[key].clearer}</b></>}</a></li>
        ))}
      </ul>
    </nav>
  );
}

/** Text in which code stands between backticks. */
const Coded = ({ text }: { text: string }) => <>{text.split(/`([^`]+)`/).map((s, n) => (n % 2 ? <code key={n}>{s}</code> : s))}</>;

const SHOWN = 700;                               // letters of an author's message shown at once

/** The author's words. A long message is folded, but never before its first real paragraph: a title or an address is none. */
function Message({ all }: { all: Words[] }) {
  let size = 0;
  const real = all.findIndex((p) => typeof p === "string" && p.split(/\s+/).length > 11);
  const first = Math.max(1, real + 1, all.filter((p) => (size += (typeof p === "string" ? p : p.code).length) <= SHOWN).length);
  const put = (p: Words, n: number) => (typeof p === "string" ? <p key={n}>{p}</p> : <pre key={n}>{p.code}</pre>);
  return (
    <blockquote>
      {all.slice(0, first).map(put)}
      {first < all.length && <details><summary>The rest of the message</summary>{all.slice(first).map(put)}</details>}
    </blockquote>
  );
}

function Chapter({ item, at, answer, onAnswer }: { item: Item; at?: string; answer: Answer | null; onAnswer: (a: Answer) => void }) {
  const [open, setOpen] = useState(() => Math.max(0, item.scenes.findIndex((s) => s.marked)));
  const drawing = item.scenes[open], heading = useRef<HTMLHeadingElement>(null), chosen = useRef(false);
  useEffect(() => {                              // the one opened takes the place of the one above, which may be out of sight
    if (!chosen.current) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "start", behavior: still ? "auto" : "smooth" });
  }, [open]);
  const { left = [], more = [] } = item;
  return (
    <article>
      <h2 id={at} tabIndex={at ? -1 : undefined}>{item.heading}</h2>
      {item.link && <p className="sc-from">{item.project}, <a href={item.link} target="_blank" rel="noreferrer">the change itself</a></p>}
      {item.mark && <p className="sc-from">{item.mark}</p>}
      {item.status && <p className="sc-status">{item.status}</p>}
      {item.paragraphs.map((p, n) => <p key={n}>{p}</p>)}
      {!!item.message?.length && <><h3>What it fixes, in the author’s words</h3><Message all={item.message} /></>}
      {!!item.told?.length && (
        <section aria-label="The text">
          <h3>The text</h3>
          <dl>{item.told.map((t, n) => <div key={n}><dt>{t.name}</dt><dd><Coded text={t.text} /></dd></div>)}</dl>
        </section>
      )}
      {item.none && <section aria-label="No scene"><h3>No scene for this one</h3><p>{item.none}</p></section>}
      {drawing && (
        <section className="sc-open" aria-label={drawing.scene.name}>
          {item.told && <p className="sc-from">Animated scene{drawing.marked && item.scenes.length > 1 ? ", the one the AI suggests" : ""}</p>}
          <h3 ref={heading} tabIndex={-1}>{drawing.scene.name}</h3>
          <p>{drawing.scene.pitch}</p>
          {drawing.notes.map((note, n) => <p key={n}><Coded text={note} /></p>)}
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
      {answer && <Question id={item.id!} answer={answer} onAnswer={onAnswer} />}
      {item.wishes?.map((w, n) => <Redrawn key={n} {...w} />)}
      {[[left, `Left out: ${left.length} ${left.length === 1 ? "scene" : "scenes"}`] as const, [more, "Notes from making these"] as const].map(([all, name]) =>
        all.length > 0 && <details key={name}><summary>{name}</summary><ul>{all.map((t, n) => <li key={n}><Coded text={t} /></li>)}</ul></details>)}
      {at && <p className="sc-back"><a href={`#${LIST}`}>Back to the list</a></p>}
    </article>
  );
}

/** A wish for a scene, with the scene before and after it. */
function Redrawn({ wish, changed, status, notes, first, again }: Wish) {
  return (
    <section className="sc-wish" aria-label="Drawn again">
      <h3>Drawn again, as somebody asked</h3>
      <p>They asked: “{wish}”</p>
      {changed && <p>What the AI says it changed: {changed}</p>}
      {status ? <p className="sc-status">{status}</p> : !again && <p>No new drawing came of it.</p>}
      {notes.length > 0 && <ul>{notes.map((t, n) => <li key={n}><Coded text={t} /></li>)}</ul>}
      {again && (
        <div>
          {([["The first drawing", first], ["The new drawing", again]] as const).map(([name, d]) =>
            <section key={name} aria-label={name}><h4>{name}: {d.scene.name}</h4><ScenePlayer scene={d.scene} rows={d.rows} /></section>)}
        </div>
      )}
    </section>
  );
}

function Question({ id, answer, onAnswer }: { id: string; answer: Answer; onAnswer: (a: Answer) => void }) {
  return (
    <div className="sc-question">
      <fieldset>
        <legend>Clearer than the text?</legend>
        {CHOICES.map((c) => <label key={c}><input type="radio" name={`clearer ${id}`} checked={answer.clearer === c} onChange={() => onAnswer({ clearer: c })} />{c}</label>)}
      </fieldset>
      <label>A note<textarea rows={3} value={answer.note ?? ""} onChange={(e) => onAnswer({ note: e.target.value })} /></label>
    </div>
  );
}

/** Copies all answers. Where the clipboard can't be used, as in a file opened on some phones, the text is shown to be copied by hand. */
function Copy({ text, answers, kept, count }: { text: string; answers: Answers; kept: Answers; count: string }) {
  const [state, setState] = useState<"" | "copied" | "by hand">(""), box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => setState((s) => (s === "copied" ? "" : s)), [text]);
  useEffect(() => { if (state === "by hand") { box.current?.focus(); box.current?.select(); } }, [state]);
  const copy = () => {
    const done = navigator.clipboard?.writeText(text);
    if (done) done.then(() => setState("copied"), () => setState("by hand"));
    else setState("by hand");
  };
  const forgets = JSON.stringify(kept) !== JSON.stringify(readAnswers(answers));
  return (
    <section className="sc-copy" aria-label="Your answers">
      <h2>Your answers</h2>
      <p>{count}. {forgets ? "This browser doesn’t keep them: copy them before you close the page." : "They are kept in this browser."}</p>
      <button type="button" onClick={copy}>Copy all answers</button>
      <p role="status">{state === "copied" ? "Copied." : state === "by hand" ? "This browser won’t copy by itself. Select the text below and copy it." : ""}</p>
      {state === "by hand" && <textarea ref={box} readOnly rows={12} value={text} aria-label="All answers as text" />}
    </section>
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
