import { useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import AiText from "../components/AiText";
import Prose from "../guided/Prose";
import { Under, useAskPoint, useTalk } from "../guided/talk";
import { plain, spell } from "../guided/text";
import { Asked, DidContext, NewerContext } from "../guided/useGuided";
import { useAi } from "../lib/ai";
import { hereKey } from "../lib/drafts";
import Press from "../lib/Press";
import { useMenu } from "../lib/useMenu";
import { useWs } from "../workspace/context";
import { Lines } from "./Lines";
import type { At } from "./moment";
import { hasAnswer, WORD } from "./points";
import type { Became, Point, PointState, Slide } from "./types";
import { useOnce } from "./useOnce";
import Words from "./Words";

/** What became of a point, in a word or two. */
export const BECAME: Record<Exclude<PointState, "open">, string> = { fixing: "You’ll fix it", fine: "Fine as it is", asked: "You asked the reviewers", answered: "Reason added" };

type Form = "reason" | "why" | "ask";
/** The keys that the creator's words on a point are kept under. A reason goes by what is asked, as while the explanation is being made. */
export const reasonKey = (cl: number, about: string, point?: string) => hereKey("point", about ? { cl, about } : { cl, about, point });
const keysOf = (p: Point): Record<Form, string> => ({ reason: reasonKey(p.cl ?? 0, p.about, p.key), why: hereKey("point", { key: p.key, on: "fine" }), ask: hereKey("point", { key: p.key, on: "ask" }) });
/** Everywhere that words on a point may be kept. */
export const keysOn = (p: Point): string[] => Object.values(keysOf(p));
/** What a form begins with: the words that the server has already. */
const startOf = (p: Point, f: Form) => (f === "reason" ? (p.state === "answered" ? p.said : "") : f === "why" ? (p.state === "fine" ? p.said : "") : "");
type Texts = (key: string) => string | undefined;
/** The form that somebody left with words of theirs in it, or cleared. */
const leftOpen = (p: Point, text: Texts): Form | null => (Object.entries(keysOf(p)) as [Form, string][]).find(([f, k]) => text(k) !== undefined && text(k) !== startOf(p, f))?.[0] ?? null;
/** What is written on a point and not sent. */
export function unsentOn(p: Point, text: Texts): { key: string; text: string; noun: "reason" | "sentence" }[] {
  return (Object.entries(keysOf(p)) as [Form, string][]).flatMap(([f, key]) => {
    const t = text(key);
    return t?.trim() && t !== startOf(p, f) ? [{ key, text: t, noun: f === "reason" ? "reason" as const : "sentence" as const }] : [];
  });
}

/** One point, open: what happens, whom it hurts, where, and what the creator does with it. Its buttons stand at the bottom of a card that is as high
 * for every point, so they are in one place. `onLine`: to a line in the code beside it. */
export default function PointCard({ slide: s, point: p, onLine }: { slide: Slide; point: Point; onLine: (at: At) => void }) {
  const { data } = useWs(), { drafts } = useTalk(), ai = useAi()?.view?.llm, did = useContext(DidContext), asked = useContext(Asked), newer = useContext(NewerContext), { busy, refused, run, clear } = useOnce(`point:${p.key}`);
  const keys = useMemo(() => keysOf(p), [p.key, p.cl, p.about]), talk = useAskPoint(s, p.key, p.title);      // eslint-disable-line react-hooks/exhaustive-deps
  const [form, setForm] = useState<Form | null>(() => leftOpen(p, (k) => drafts.text(k))), [pressed, setPressed] = useState(false);
  const foot = useRef<HTMLElement>(null), body = useRef<HTMLDivElement>(null), held = useRef<string | null>(null), stands = [p.state, p.by, p.said].join("|");
  const elsewhere = p.state === "fine" && !p.by;           // its checks were marked at another place, which is no word on the point
  const roots = data.comments.filter((c) => c.parent_id === null && c.anchor_kind === "point" && c.anchor.key === p.key);
  useEffect(() => {                                        // the button that was pressed is gone: the keyboard stays with the point
    if (held.current === null || busy || (held.current === stands && !refused)) return;                  // what became of it may be drawn after the lock is gone
    held.current = null;
    if (hasFocus()) return;
    // what is offered now may undo more than what was pressed, so it isn't under the reader's finger
    (elsewhere ? body.current : foot.current!.querySelector<HTMLElement>(".sl-acts button:not([disabled])"))?.focus({ preventScroll: true });
  });
  const act = (go: () => Promise<unknown>, failed: string) => { held.current = stands; return run(go, failed); };
  const done = (b: Became) => { did.point(b); void data.refreshMarks(); };       // Explore shows the marks of its checks, which may stand with another point
  const settle = (state: "fixing" | "fine" | "asked", text = "") => api.settlePoint(data.id, p.key, state, text).then((b) => { done(b); if (b.comment) void data.loadComments().catch(() => { /* with the next */ }); });
  const undo = () => act(() => api.reopenPoint(data.id, p.key).then(done), "It could not be undone.");
  const answer = (text: string) => api.giveReason(data.id, p.cl!, { text, ...(p.about === "trigger" ? {} : { point: p.key }) })
    .then((r) => { did.point({ key: p.key, state: "answered", by: r.by, said: r.text, again: false }); return data.loadDetail().catch(() => { /* it is told with the next */ }); }).then(asked);
  const write = (f: Form) => { clear(); setPressed(true); setForm(f); };
  const shut = (sent: boolean) => { if (!sent) drafts.drop(keys[form!]); held.current = ""; setForm(null); };
  const line = p.lines[0], coming = ["waiting", "making"].includes(data.detail!.guided.state), can = p.kind === "reason" ? p.cl !== null : p.kind !== "note";
  const FORMS = {
    reason: { label: p.ask || "Why was it made?", hint: "It goes into the issue as you write it, under your name.", send: "Post the reason", most: 1000, start: startOf(p, "reason"), post: answer },
    why: { label: "Why is it fine?", hint: "Reviewers don’t get this.", send: "Save", most: 4000, start: startOf(p, "why"), post: (t: string) => settle("fine", t) },
    ask: { label: "What do you want to ask?", hint: `Your comment on ${line ? `${line.path.split("/").at(-1)}, line ${line.line}` : "the code"}, for everybody in this review.`, send: "Ask the reviewers", most: 4000, start: "",
      post: (t: string) => settle("asked", t) },
  };
  const question = p.ask && <p className="sl-does"><b><Prose text={p.ask} /></b></p>;
  return (
    <section className="sl-card" aria-label={`${WORD[p.kind]}: ${plain(p.title)}`}>
      <header><span className={`sl-tag ${p.kind}`}>{WORD[p.kind]}</span><b><Prose text={p.title} /></b></header>
      <div className="sl-cardin" ref={body} tabIndex={0} role="group" aria-label="What it is about">
        {p.again && p.state === "open" && <p className="sl-again">Still there after your last change.</p>}
        {(p.what || p.hit) && <AiText as="div" ai={p.about === ""}>{p.what && <p><Prose text={p.what} /></p>}{p.hit && <p><Prose text={p.hit} /></p>}</AiText>}
        {form && form !== "reason" && question}
        {p.known.map((k, i) => <p key={i} className="muted"><Prose text={k} /></p>)}
        <Lines lines={p.lines} onLine={onLine} />
        {p.said && p.state !== "open" && <blockquote>{spell(p.said)}<small>{p.by}{p.state === "answered" ? (coming ? ". An explanation with this is being written." : newer && hasAnswer(newer, p) ? ". It is in the new explanation." : ". It is in the issue once the explanation is made again.") : ""}{p.state === "fine" && p.by && !form && <> <button type="button" className="link" onClick={() => write("why")}>Change why</button></>}</small></blockquote>}
        {elsewhere && <p className="muted">Its checks were marked at another place, here or in Explore.</p>}
        {p.kind === "reason" && p.cl === null && <p className="muted">Nobody can be asked about it here.</p>}
        <Under roots={roots} of={talk} />
      </div>
      {!form && question && <div className="sl-ask1">{question}</div>}
      <footer ref={foot}>
        {!form && refused && <p className="error" role="alert">{refused}</p>}
        {!form && !refused && p.state === "fine" && p.by && !p.said && <p className="muted"><button type="button" className="link" onClick={() => write("why")}>Say why</button> it is fine, for yourself.</p>}
        {!form && !refused && p.state === "asked" && line && <p className="muted">If you undo this, <button type="button" className="link" onClick={() => onLine(line)}>your comment</button> stays.</p>}
        {form ? <Words key={form} draft={keys[form]} {...FORMS[form]} focus={pressed} onDone={shut} /> : (
          <div className="sl-acts">
            {p.state !== "open" ? <>
              <b className="sl-became">{elsewhere ? "Settled" : BECAME[p.state]}</b>
              {p.state === "answered" ? <button type="button" className="sl-btn" onClick={() => write("reason")}>Change it</button>
                : <Press what={elsewhere ? "reopen" : "undo"} className="sl-btn" disabled={busy} onClick={() => void undo()}>{elsewhere ? "Reopen its checks" : "Undo"}</Press>}
            </> : <>
              {p.kind === "reason" ? can && <button type="button" className="sl-btn first" onClick={() => write("reason")}>Write the reason</button>
                : can ? <Press what="fixing" className="sl-btn first" disabled={busy} onClick={() => void act(() => settle("fixing"), "It could not be saved.")}>I’ll fix it</Press> : null}
              {(p.kind !== "reason" || !can) && <Press what="fine" className="sl-btn" disabled={busy} onClick={() => void act(() => settle("fine"), "It could not be saved.")}>Fine as it is</Press>}
            </>}
            {ai && <button type="button" className="sl-btn" onClick={() => talk.ask("", true)}>Ask AI</button>}
            {line && p.kind !== "reason" && p.state !== "asked" && <Others onAsk={() => write("ask")} />}
          </div>)}
      </footer>
    </section>
  );
}

/** Whether something that can still take a key has the focus. */
export function hasFocus(): boolean {
  const at = document.activeElement;
  return !!at && at !== document.body && at.isConnected && !at.matches(":disabled");
}

/** What is rarely wanted of a point. */
function Others({ onAsk }: { onAsk: () => void }) {
  const [open, setOpen] = useState(false), { button, menu } = useMenu<HTMLUListElement>(open, () => setOpen(false));
  return (
    <span className="sl-others">
      <button ref={button} type="button" className="sl-btn" aria-label="More for this point" title="More for this point" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>⋯</button>
      {open && <ul ref={menu} className="rm-menu" role="menu" aria-label="More for this point"><li role="none"><button type="button" role="menuitem" onClick={() => { setOpen(false); onAsk(); }}>Ask the reviewers</button></li></ul>}
    </span>
  );
}
