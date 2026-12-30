import { useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, meanwhile } from "../api";
import AiText from "../components/AiText";
import Prose from "../guided/Prose";
import { Under, useAskPoint, useTalk } from "../guided/talk";
import { plain, spell } from "../guided/text";
import { Asked, DidContext } from "../guided/useGuided";
import { hereKey } from "../lib/drafts";
import Press from "../lib/Press";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { answerHint, MOST_ANSWER, reasonKey, STANDS, stands, TAKE_BACK, takenBack, TAKING } from "./answers";
import { Lines } from "./Lines";
import type { At } from "./moment";
import { WORD } from "./points";
import { textWishKey } from "./places";
import { Rare } from "./Rare";
import Reads, { TakenBack, useTextOf } from "./Reads";
import { MOST_WISH } from "./scenes";
import type { Became, Point, PointState, Slide, TopicName } from "./types";
import { useOnce } from "./useOnce";
import Words from "./Words";
import { useModel } from "./useModel";
import { wished, wishedAt } from "./wished";

/** What became of a point, in a word or two. */
const BECAME: Record<Exclude<PointState, "open">, string> = { fixing: "You’ll fix it", fine: "Fine as it is", asked: "You asked the reviewers", answered: "Reason added" };
const NOTHING = "Nothing to add";
/** "": it still waits. */
export const becameOf = (p: Point): string => (p.state === "open" ? "" : p.state === "fine" && p.kind === "reason" ? NOTHING : p.state === "answered" && p.kind !== "reason" ? "Answered" : BECAME[p.state]);

type Form = "reason" | "why" | "ask";
const keysOf = (p: Point): Record<Form, string> => ({ reason: reasonKey(p.cl ?? 0, p.about, p.key), why: hereKey("point", { key: p.key, on: "fine" }), ask: hereKey("point", { key: p.key, on: "ask" }) });
/** Everywhere that words on a point may be kept. */
export const keysOn = (p: Point): string[] => Object.values(keysOf(p));
/** What a form begins with: the words that the server has already. */
const startOf = (p: Point, f: Form) => (f === "reason" ? (p.state === "answered" ? p.said : "") : f === "why" ? (p.state === "fine" ? p.said : p.note) : "");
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
  const { data } = useWs(), me = useViewer()?.user, { drafts, lines: commented } = useTalk(), ai = useModel(), did = useContext(DidContext), asked = useContext(Asked), { busy, refused, run, clear } = useOnce(`point:${p.key}`);
  const keys = useMemo(() => keysOf(p), [p.key, p.cl, p.about]), talk = useAskPoint(s, p.key, p.title);      // eslint-disable-line react-hooks/exhaustive-deps
  const [form, setForm] = useState<Form | null>(() => leftOpen(p, (k) => drafts.text(k))), [again, setAgain] = useState<TopicName | null>(null), own = useTextOf(s, again), [pressed, setPressed] = useState(false);
  const foot = useRef<HTMLElement>(null), body = useRef<HTMLDivElement>(null), held = useRef<string | null>(null), became = [p.state, p.by, p.said].join("|");
  const elsewhere = p.state === "fine" && !p.by;           // its checks were marked at another place, which is no word on the point
  const roots = data.comments.filter((c) => c.parent_id === null && c.anchor_kind === "point" && c.anchor.key === p.key);
  useEffect(() => {                                        // the button that was pressed is gone: the keyboard stays with the point
    if (held.current === null || busy || form || (again !== null && own !== null) || (held.current === became && !refused)) return;          // what became of it may be drawn after the lock is gone, and so may the end of a form
    held.current = null;
    if (hasFocus()) return;
    // what is offered now may undo more than what was pressed, so it isn't under the reader's finger
    (elsewhere ? body.current : foot.current!.querySelector<HTMLElement>(".sl-acts button:not([disabled])"))?.focus({ preventScroll: true });
  });
  const act = (go: () => Promise<unknown>, failed: string) => { held.current = became; return run(go, failed); };
  const done = (b: Became) => { did.point(b); void data.refreshMarks(); };       // Explore shows the marks of its checks, which may stand with another point
  /** Something else was done here in another window: it stands on the card, above what is being written, and they decide again. */
  const other = (e: unknown): never => { const now = meanwhile(e); if (now) did.point({ ...now, key: p.key }); throw e; };
  const settle = (state: "fixing" | "fine" | "asked", text = "") => api.settlePoint(data.id, p.key, state, text, p.sign).catch(other).then((b) => { done(b); if (b.comment) void data.loadComments().catch(() => { /* with the next */ }); });
  const undo = () => act(() => api.reopenPoint(data.id, p.key, p.sign).catch(other).then(done), "It could not be undone.");
  const answer = (text: string, arrived: () => void) => api.giveReason(data.id, p.cl!, { text, was: p.sign, ...(p.about === "trigger" ? {} : { point: p.key }) }).catch(other)
    .then((r) => { arrived(); did.point({ key: p.key, state: "answered", by: r.by, said: r.text, again: false, sign: r.sign, note: p.note }); return data.loadDetail().catch(() => { /* it is told with the next */ }); }).then(asked);
  const takeBack = () => act(() => takenBack(data, { cl: p.cl!, text: p.said, sign: p.sign, which: { point: p.key }, again: p.about === "trigger" ? {} : { point: p.key } }, (again) => {
    did.point({ key: p.key, state: again ? "answered" : "open", by: again?.by ?? "", said: again?.text ?? "", again: false, sign: again?.sign ?? "", note: p.note });
    return data.loadDetail().catch(() => { /* it is told with the next */ });
  }, () => foot.current?.querySelector<HTMLElement>(".sl-became + button")).catch(other).then(asked), "It could not be taken back.");
  const write = (f: Form) => { clear(); setPressed(true); setAgain(null); setForm(f); };
  const shut = (sent: boolean) => { if (!sent) drafts.drop(keys[form!]); held.current = ""; setForm(null); };
  const line = p.lines[0], coming = ["waiting", "making"].includes(data.detail!.guided.state), can = p.kind === "reason" ? p.cl !== null : p.kind !== "note";
  const says = p.kind === "check" && p.cl !== null;         // what the message says that the code contradicts, which stays to be read
  const FORMS = {
    reason: { label: p.ask || "Why was it made?", hint: answerHint(p.ask, p.shown), send: says ? "Post the answer" : "Post the reason", most: MOST_ANSWER, start: startOf(p, "reason"), post: answer },
    why: { label: "Why is it fine?", hint: "Reviewers don’t get this.", send: "Save", most: 4000, start: startOf(p, "why"), post: (t: string) => settle("fine", t) },
    ask: { label: "What do you want to ask?", hint: `Your comment on ${line ? `${line.path.split("/").at(-1)}, line ${line.line}` : "the code"}, for everybody in this review.`, send: "Ask the reviewers", most: 4000, start: "",
      post: (t: string) => settle("asked", t) },
  };
  const more: [Form | "back", string][] = [...(says && p.state === "open" ? [["reason", "Write an answer"] as [Form, string]] : []), ...(line && p.kind !== "reason" && p.state !== "asked" ? [["ask", "Ask the reviewers"] as [Form, string]] : []), ...(p.state === "answered" ? [["back", TAKE_BACK] as ["back", string]] : [])];
  const taking = busy && p.state === "answered";            // there is nothing else to press then
  const told = p.state === "answered" && p.said !== "";     // the question stands with its answer then, and nothing says any more that there is none
  // reviewers read what they were asked, and an answer; a question stays with them after "Undo", as a comment of the creator's on the line
  const known = p.state === "asked" || p.state === "answered" || (!!line && !!commented.get(`${line.path}|${line.side === "before" ? "old" : "new"}|${line.line}`)?.some((c) => c.author === me));
  const writes = again !== null && own !== null;           // the box for a text is open: the sentence stands above it, in the place of the question
  const reads = p.state === "fine" ? [] : p.reads;
  const question = p.ask && <p className="sl-does"><b><Prose text={p.ask} /></b></p>;
  return (
    <section className="sl-card" aria-label={`${WORD[p.kind]}: ${plain(p.title)}`}>
      <header><span className={`sl-tag ${p.kind}`}>{WORD[p.kind]}</span><b><Prose text={p.title} /></b></header>
      <div className="sl-cardin" ref={body} tabIndex={0} role="group" aria-label="What it is about">
        {p.again && p.state === "open" && <p className="sl-again">Still there after your last change.</p>}
        {((p.what && (!told || says)) || p.hit) && <AiText as="div" ai={p.about === ""}>{p.what && (!told || says) && <p><Prose text={p.what} /></p>}{p.hit && <p><Prose text={p.hit} /></p>}</AiText>}
        {((form && form !== "reason") || writes || (!form && told)) && question}
        {p.known.map((k, i) => <p key={i} className="muted"><Prose text={k} /></p>)}
        {!writes && <Reads slide={s} point={p.key} told={known} reads={reads} onAgain={(topic) => { clear(); setForm(null); setAgain(topic); }} />}
        <Lines slide={s} scene={p.scene ?? s.scene} lines={p.lines} onLine={onLine} />
        {p.said && p.state !== "open" && <blockquote>{spell(p.said)}<small role={taking ? "status" : undefined}>{taking ? TAKING : p.by}{!taking && p.state === "answered" ? `.${stands(s, p) ? ` ${STANDS}` : ""}${coming ? " The texts are being written again with it." : ""}` : ""}{p.state === "fine" && p.by && !form && <> <button type="button" className="link" onClick={() => write("why")}>Change why</button></>}</small></blockquote>}
        {form && !p.said && p.by && p.state !== "open" && <p className="muted">{becameOf(p)}.</p>}
        {elsewhere && <p className="muted">Its checks were marked at another place, here or in Explore.</p>}
        {p.kind === "reason" && !writes && <TakenBack slides={[s]} />}
        {p.kind === "reason" && p.cl === null && <p className="muted">Nobody can be asked about it here.</p>}
        <Under roots={roots} of={talk} />
      </div>
      {writes ? <div className="sl-ask1 quoted"><Reads slide={s} point={p.key} told={known} reads={reads.filter((r) => r.of === again)} /></div> : !form && !told && question && <div className="sl-ask1">{question}</div>}
      <footer ref={foot}>
        {!form && refused && <p className="error" role="alert">{refused}</p>}
        {!form && !refused && p.state === "fine" && p.by && !p.said && p.kind !== "reason" && <p className="muted"><button type="button" className="link" onClick={() => write("why")}>Say why</button> it is fine, for yourself.</p>}
        {!form && !refused && p.state === "asked" && line && <p className="muted">If you undo this, <button type="button" className="link" onClick={() => onLine(line)}>your comment</button> stays.</p>}
        {writes ? <Words key={again} draft={textWishKey(own.at)} label={`What should the ${again} say instead?`} hint={`${known ? "Reviewers" : "Reviewers aren’t told of this point. They"} keep their text until you show the new one.`}
          start={wishedAt(data.id, own.at, own.asked) === p.key ? own.asked : ""} send="Write it again" most={MOST_WISH} focus post={(wish) => own.ask(wish).then(() => { wished(data.id, own.at, p.key, wish); })}
          onDone={(sent) => { if (!sent) drafts.drop(textWishKey(own.at)); held.current = ""; setAgain(null); }} /> : form ? <Words key={form} draft={keys[form]} {...FORMS[form]} focus={pressed} onDone={shut} /> : (
          <div className="sl-acts">
            {p.state !== "open" ? <>
              <b className="sl-became">{elsewhere ? "Settled" : becameOf(p)}</b>
              {p.state === "answered" ? <button type="button" className="sl-btn" onClick={() => write("reason")}>Change it</button>
                : <Press what={elsewhere ? "reopen" : "undo"} className="sl-btn" disabled={busy} onClick={() => void undo()}>{elsewhere ? "Reopen its checks" : "Undo"}</Press>}
            </> : <>
              {p.kind === "reason" ? can && <button type="button" className="sl-btn first" onClick={() => write("reason")}>Write the reason</button>
                : can ? <Press what="fixing" className="sl-btn first" disabled={busy} onClick={() => void act(() => settle("fixing"), "It could not be saved.")}>I’ll fix it</Press> : null}
              {(p.kind !== "reason" || !can) && <Press what="fine" className="sl-btn" disabled={busy} onClick={() => { if (p.note) write("why"); else void act(() => settle("fine"), "It could not be saved."); }}>Fine as it is</Press>}
              {p.kind === "reason" && can && <Press what="fine" className="sl-btn" title="Settles the point. Reviewers read nothing of it." disabled={busy} onClick={() => void act(() => settle("fine"), "It could not be saved.")}>{NOTHING}</Press>}
            </>}
            {ai && <button type="button" className="sl-btn" onClick={() => talk.ask("", true)}>Ask AI</button>}
            {more.length > 0 && <Rare name={more[0][0] === "back" ? "More for this answer" : "More for this point"} items={more.map(([what, name]) => ({ what, name, off: false }))} off="" busy={busy} onAct={(what) => { if (what === "back") void takeBack(); else write(what); }} />}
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
