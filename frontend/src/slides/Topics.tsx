import AiText from "../components/AiText";
import { useAi } from "../lib/ai";
import { aboutBatch, topicIn } from "../guided/anchors";
import Again, { useAct } from "../guided/Again";
import Prose from "../guided/Prose";
import { Under, useAsk } from "../guided/talk";
import { clName, spell } from "../guided/text";
import type { Comment } from "../api";
import Press from "../lib/Press";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { OTHER, topicsOf } from "./order";
import { notSent, type Unsent } from "./places";
import { wordsOf } from "./talked";
import TextLine from "./TextLine";
import { topicAt } from "./texts";
import type { Quote, Slide, TopicView } from "./types";
import { useOnce } from "./useOnce";
import { useOwnText } from "./useScenes";

const LOOK: Record<string, string> = { "The issue": "issue", "The need": "need", "The solution": "solution" };

/** The left of a slide: the batch's name, and its topics, of which one is open. `read`: whether the reader has had a topic open; `unsent`:
 * what they have written there and not sent. */
export default function Topics({ slide: s, at, read, unsent, onTopic }: { unsent: (topic: number) => Unsent[]; slide: Slide; at: number; read: (topic: number) => boolean; onTopic: (topic: number, byMouse: boolean) => void }) {
  const all = topicsOf(s), { comments, detail } = useWs().data, act = useAct(), again = detail!.guided.why ? null : act;    // else the line above offers it
  const names = new Set(all.map((t) => t.name));
  /** What was said on the batch under a name that none of its topics has any more stands with the last of them. */
  const roots = (t: TopicView, i: number) => comments.filter((c: Comment) => c.parent_id === null && (aboutBatch(s, wordsOf(t))(c)
    || (i === all.length - 1 && c.anchor_kind === "batch" && c.anchor.key === s.key && !names.has(topicIn(c.anchor.text)))));
  return (
    <div className="sl-left">
      <h1 title={s.title}><Prose text={s.short} /></h1>
      {all.map((t, i) => (
        <article key={t.name} className={`sl-topic${i === at ? " open" : ""}`}>
          <button type="button" aria-expanded={i === at} onClick={(e) => onTopic(i, e.detail > 0)}>
            <span className={`sl-tag ${LOOK[t.name] ?? "solution"}`}>{t.name}</span><b><Prose text={t.title} /></b>
            <small>{i !== at && unsent(i).length > 0 ? <span className="sl-mark unsent" title={notSent(unsent(i))}><span aria-hidden>✎</span><span className="vh">{notSent(unsent(i))}</span></span> : i !== at && !read(i) ? "Unread" : ""}</small>
          </button>
          {i === at && <Topic key={`${s.key}${i}`} slide={s} topic={t} asks={i > 0 ? all[0] : null} last={i === all.length - 1} roots={roots(t, i)} />}
        </article>
      ))}
      {!all.length && (
        <div className="sl-bare">
          <p>{s.n === OTHER ? "These changed lines are in no batch, and nothing explains them. They are here to read." : "Nothing explains this batch yet. Its code is here to read."}</p>
          {s.changelists.filter((c) => c.author_text).map((c) => <blockquote key={c.cl}>{spell(c.author_text)}<small>From the description of {clName(c)}</small></blockquote>)}
          {s.n !== OTHER && <div className="sl-acts"><Good slide={s} /><Again act={again} /></div>}
        </div>
      )}
    </div>
  );
}

/** What a creator was asked, where their answer alone doesn't tell. */
const ASKED: Record<Quote["kind"], string> = { "": "", trigger: "", noticed: " when asked who noticed it", origin: " when asked how it came about", problem: " when asked what went wrong before" };
const whose = (q: Quote) => !q.by ? `From the description of CL ${q.cl}`
  : `Written by ${spell(q.by)}${ASKED[q.kind]}, on ${q.about ? `“${spell(q.about)}” in the description of ` : ""}CL ${q.cl}`;

function Topic({ slide: s, topic: t, asks: first, last, roots }: { slide: Slide; topic: TopicView; asks: TopicView | null; last: boolean; roots: Comment[] }) {
  const talk = useAsk(s, wordsOf(t)), ai = useAi()?.view?.llm, which = topicAt(s, topicsOf(s).indexOf(t)), own = useOwnText(which && t.tag ? { slide: s.key, topic: which } : null, t.tag);
  const acts = (
    <>
      <button type="button" className="sl-btn" onClick={() => talk.ask("")}>Comment</button>
      {ai && <button type="button" className="sl-btn" onClick={() => talk.ask("", true)}>Ask AI</button>}
      {last && <Good slide={s} />}
    </>);
  return (
    <div className="sl-told">
      {t.what && <AiText as="div"><p><Prose text={t.what} /></p>{t.hit && <p><Prose text={t.hit} /></p>}</AiText>}
      {t.inferred && <p className="muted">Read from the code. The description gives no reason for this part.</p>}
      {t.quotes.map((q, i) => <blockquote key={i}>{spell(q.text)}<small>{whose(q)}</small></blockquote>)}
      {first && <p className="sl-does"><b>{first.name === "The need" ? "Does this meet the need?" : "Does this solve the issue?"}</b></p>}
      {own ? <TextLine own={own}>{acts}</TextLine> : <div className="sl-acts">{acts}</div>}
      <Under roots={roots} of={talk} />
    </div>
  );
}

/** "Looks good": the reader is through with the batch. */
function Good({ slide: s }: { slide: Slide }) {
  const { data } = useWs(), me = useViewer()?.user, { busy, refused, run } = useOnce(`good:${s.key}`);
  const on = !!data.ticks?.batches?.includes(s.key), others = s.reviewed_by.filter((u) => u !== me);
  const set = (to: boolean) => void run(() => data.tick("batch", s.key, to), "It could not be saved. Try again.");
  return (
    <>
      {on ? <><b className="ok">Looks good</b><Press what="undo" className="sl-btn" disabled={busy} onClick={() => set(false)}>Undo</Press></>
        : <Press what="good" className="sl-btn" disabled={busy || !data.ticks} onClick={() => set(true)}>Looks good</Press>}
      {others.length > 0 && <span className="muted">{on ? "Also" : "Looks good"} to {others.join(", ")}</span>}
      {refused && <span className="error" role="alert">{refused}</span>}
    </>
  );
}
