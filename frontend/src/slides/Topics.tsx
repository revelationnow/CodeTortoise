import { Component, type ReactNode, useContext, useEffect, useRef, useState, useSyncExternalStore } from "react";
import AiText from "../components/AiText";
import { aboutBatch, topicIn } from "../guided/anchors";
import Again, { useAct } from "../guided/Again";
import Prose from "../guided/Prose";
import { Under, useAsk } from "../guided/talk";
import { clName, count, spell } from "../guided/text";
import type { Comment } from "../api";
import { DraftsContext } from "../lib/drafts";
import Press from "../lib/Press";
import { panelOf } from "../lib/reveal";
import { focusSoon } from "../lib/undo";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import Answer from "./Answer";
import { answerKey } from "./answers";
import { editKeyAt } from "./edits";
import EditText from "./EditText";
import { OTHER, topicsOf } from "./order";
import { notSent, type Unsent } from "./places";
import { toSlide } from "./Player";
import { Lost } from "./Reads";
import { wordsOf } from "./talked";
import { type Acted, Said } from "./SceneLine";
import TextLine from "./TextLine";
import { goodTo, type TextAt, topicAt } from "./texts";
import type { Slide, TopicView } from "./types";
import { useOnce } from "./useOnce";
import { useOwnText } from "./useScenes";
import { useModel } from "./useModel";

const LOOK: Record<string, string> = { "The issue": "issue", "The need": "need", "The solution": "solution" };

/** The left of a slide: the batch's name, and its topics, of which one is open. `read`: whether the reader has had a topic open; `unsent`:
 * what they have written there and not sent; `mine`: how many comments they have on the batch, to each of which `onMine` leads in turn. */
export default function Topics({ slide: s, at, read, unsent, mine, onMine, onTopic }: { unsent: (topic: number) => Unsent[]; mine: number; onMine: () => void; slide: Slide; at: number; read: (topic: number) => boolean; onTopic: (topic: number, byMouse: boolean) => void }) {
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
          {i === at && <Topic key={`${s.key}${i}`} slide={s} topic={t} asks={i > 0 ? all[0] : null} last={i === all.length - 1} roots={roots(t, i)}><Mine n={mine} onGo={onMine} /></Topic>}
        </article>
      ))}
      {!all.length && (
        <div className="sl-bare">
          <p>{s.n === OTHER ? "These changed lines are in no batch, and nothing explains them. They are here to read." : "Nothing explains this batch yet. Its code is here to read."}</p>
          {s.changelists.filter((c) => c.author_text).map((c) => <blockquote key={c.cl}>{spell(c.author_text)}<small>From the description of {clName(c)}</small></blockquote>)}
          {s.n !== OTHER ? <Bare slide={s}><Mine n={mine} onGo={onMine} /><Again act={again} /></Bare> : mine > 0 && <div className="sl-acts"><Mine n={mine} onGo={onMine} /></div>}
        </div>
      )}
      {s.n !== OTHER && <Lost slides={[s]} />}
    </div>
  );
}

function Topic({ slide: s, topic: t, asks: first, last, roots, children }: { children: ReactNode; slide: Slide; topic: TopicView; asks: TopicView | null; last: boolean; roots: Comment[] }) {
  const mine = useWs().side !== null, talk = useAsk(s, wordsOf(t)), ai = useModel(), which = topicAt(s, topicsOf(s).indexOf(t)), found = useOwnText(which && { slide: s.key, topic: which }, t.tag), own = t.tag || found?.first.length ? found : null;       // of answers alone, only that their text went
  const good = useGood(s, own?.before ?? []), names = last && good.names, acted = useRef<Acted>(null), edit = useEdit(which && t.tag && own ? { slide: s.key, topic: which } : null, t.tag);
  useEffect(() => () => { if (acted.current) focusSoon(() => document.querySelector<HTMLElement>(".sl-slide")); }, []);          // Undo took the topic with it: none was under it
  const acts = (
    <>
      <button type="button" className="sl-btn" onClick={() => talk.ask("")}>Comment</button>
      {ai && <button type="button" className="sl-btn" onClick={() => talk.ask("", true)}>Ask AI</button>}
      {last && !mine && good.button}
      {children}
    </>);
  return (
    <div className="sl-told">
      {edit.open && own ? <EditText key={edit.draft} draft={edit.draft} own={own} topic={t} focus={edit.pressed} onDone={(byKeys) => { acted.current = byKeys ? "line" : "slide"; edit.set(false); }} />
        : t.what && <AiText as="div" ai={!t.by} className="sl-text"><p><Prose text={t.what} /></p>{t.hit && <p><Prose text={t.hit} /></p>}</AiText>}
      {t.by && !edit.open && <p className="muted sl-edited">Edited by {spell(t.by)}</p>}
      {t.inferred && !edit.open && <p className="muted">Read from the code. The description gives no reason for this part.</p>}
      <Still said={JSON.stringify([t.quotes, t.inferred])} />
      {t.quotes.map((q) => <Answer key={`${q.by && answerKey(q)}|${q.by ? "" : q.text}`} slide={s} quote={q} />)}
      {first && !mine && !edit.open && <p className="sl-does"><b>{first.name === "The need" ? "Does this meet the need?" : "Does this solve the issue?"}</b></p>}
      {edit.open ? null : own ? <TextLine own={own} names={names} acted={acted} onEdit={() => edit.set(true)}>{acts}</TextLine> : <><div className="sl-acts">{acts}</div>{names}</>}
      <Under roots={roots} of={talk} />
    </div>
  );
}

/** Whether the creator is correcting the text at a place by hand: they opened it, or have words there that aren't saved. */
function useEdit(at: TextAt | null, tag: string) {
  const drafts = useContext(DraftsContext), [opened, setOpened] = useState<string | null>(null), [pressed, setPressed] = useState(false);
  const found = useSyncExternalStore(drafts?.subscribe ?? none, () => (at && drafts ? editKeyAt(drafts.under("text:"), at, tag) : "")), written = useSyncExternalStore(drafts?.subscribe ?? none, () => !!drafts?.under(found || "-").length);
  const draft = opened ?? found;
  if (opened === null && at && written) setOpened(found);
  return { open: at !== null && opened !== null, draft, pressed, set: (on: boolean) => { setPressed(on); setOpened(on ? found : null); } };
}
const none = () => () => { /* nothing to hear of */ };

/** Keeps the box that somebody writes in where it is, when an answer of the creator's comes above it, changes or goes (`said`). */
class Still extends Component<{ said: string }> {
  private grown: HTMLElement | null = null;
  componentWillUnmount() { this.grown?.style.removeProperty("padding-bottom"); }
  getSnapshotBeforeUpdate(was: { said: string }) {
    const at = document.activeElement;
    return was.said !== this.props.said && at instanceof HTMLTextAreaElement && at.closest(".sl-topic") ? { at, top: at.getBoundingClientRect().top } : null;
  }
  componentDidUpdate(_: unknown, __: unknown, held: { at: Element; top: number } | null) {
    const box = held?.at.isConnected ? panelOf(held.at) : null, off = () => held!.at.getBoundingClientRect().top - held!.top;
    if (!box) return;
    box.scrollTop += off();
    if (off() < 1) return;                                 // else it has no room to scroll so far: what it is filled with ends above its bottom, or right there
    const pad = parseFloat(getComputedStyle(box).paddingBottom), free = Math.max(0, box.getBoundingClientRect().bottom - pad - box.lastElementChild!.getBoundingClientRect().bottom);
    box.style.paddingBottom = `${pad + free + Math.ceil(off())}px`;
    this.grown = box;
    box.scrollTop += off();
  }
  render() { return null; }
}

/** How many comments the reader has on the batch, wherever they stand: each press leads to the next. */
const Mine = ({ n, onGo }: { n: number; onGo: () => void }) => n > 0 && <button type="button" className="link sl-mine" title="Each press leads to the next" onClick={onGo}>Your {count(n, "comment")}</button>;

/** What can be done where nothing explains the batch. */
function Bare({ slide, children }: { slide: Slide; children: ReactNode }) {
  const good = useGood(slide, []), mine = useWs().side !== null;
  return <><div className="sl-acts">{!mine && good.button}{children}</div>{good.names}</>;
}

/** "Looks good": the reader is through with the batch. Whoever made the change has no such button (`mine`): they don't review it. The button is as wide when it is Undo, so what stands after it stays, and so does the focus of who pressed it by key: a button that is
 * off would lose it, so while it is sent a press only does nothing (`useOnce`). The mouse never gives it the focus, nor does the second press of two. `names`: a line of its
 * own for who said so, whoever does. `before`: those who said it of another text. */
function useGood(s: Slide, before: string[]): { button: ReactNode; names: ReactNode } {
  const { data, side } = useWs(), me = useViewer()?.user, { busy, refused, run } = useOnce(`good:${s.key}`);
  const on = side === null && !!data.ticks?.batches?.includes(s.key), named = (u: string) => (u === me ? "you" : u);
  const says = goodTo([...(on ? ["you"] : []), ...s.reviewed_by.filter((u) => u !== me)], before.map(named));
  const set = (to: boolean) => void run(() => data.tick("batch", s.key, to), "It could not be saved. Try again.");
  return {
    button: <Press what={on ? "undo" : "good"} className="sl-btn sl-good" keysSoon={600} disabled={!data.ticks} aria-disabled={busy || undefined} onMouseDown={(e) => e.preventDefault()} onClick={(e) => { set(!on); if (e.detail) toSlide(e.currentTarget); }}>{on ? "Undo" : "Looks good"}</Press>,
    names: (says.text || refused) && <div className={`sl-names${on && says.text.startsWith("Looks") ? " ok" : ""}`}>{refused ? <span className="error" role="alert">{refused}</span> : <Said {...says} lives={false} unsent="" />}</div>,
  };
}
