import { useContext, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import Prose from "../guided/Prose";
import Press from "../lib/Press";
import { focusSoon } from "../lib/undo";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { sameBatch } from "./points";
import { TEXT_NAMES, textPlace, TOPICS } from "./texts";
import type { ReadOf, Slide, TopicName } from "./types";
import { type OwnText, ScenesContext, useOwnText } from "./useScenes";
import { wishedAt } from "./wished";

/** What the creator can do with the text that a sentence at a point is of. */
export const useTextOf = (s: Slide, topic: TopicName | null): OwnText | null => { const tag = (topic && s[topic]?.tag) || ""; return useOwnText(tag ? { slide: s.key, topic: topic! } : null, tag); };

interface Of { slide: Slide; point: string; onAgain?: (topic: TopicName) => void }
/** What reviewers read, or see at an animation's end, of what a point tells. `told`: whether they may know of the point itself, since its creator asked
 * them. Beside it the way to have it made again: a text here, by `onAgain`; an animation where it stands. Without `onAgain` only what they read. */
export default function Reads({ reads, told, ...of }: Of & { reads: ReadOf[]; told: boolean }) {
  const ws = useWs(), { slide: s, onAgain } = of;
  return reads.map((r, i) => (
    <p key={i} className="sl-reads">
      <span className="muted">{!told && i === 0 && "Reviewers aren’t told of this. "}{r.of === "animation" ? `The animation ${told ? "reviewers" : "they"} see ends with:` : `${told ? "Reviewers" : "They"} read:`}</span> “<Prose text={r.text} />”{" "}
      {r.of === "animation" ? <Link to={ws.link(place({ kind: "guided", batch: s.n, side: "reviewers", spot: "solution" }))} state={{ film: true }}>Go to it</Link>
        // a text has one button, after the last of its sentences here
        : onAgain && reads.slice(i + 1).every((x) => x.of !== r.of) && <Text {...of} topic={r.of} onAgain={onAgain} />}
    </p>));
}

/** Nothing is put in place here, where the new text can't be read whole: the way leads to it. Why a wish brought nothing stands where it was made. */
function Text({ slide, point, topic, onAgain }: Of & { topic: TopicName; onAgain: (topic: TopicName) => void }) {
  const own = useTextOf(slide, topic), ws = useWs();
  if (!own) return null;
  const text = own.first.includes("show") ? "A new text is ready." : !own.refused ? own.text : wishedAt(ws.data.id, own.at, own.asked) === point ? own.refused : "";
  return (
    <>
      {own.menu.includes("again") && !own.off && <button type="button" className="link" disabled={own.busy} onClick={() => onAgain(topic)}>Write it again…</button>}
      {text && <small className="muted" role="status">{text}{own.first.length > 0 && <> <Link to={ws.link(textPlace(slide.n, topic))} state={{ told: true }}>Go to it</Link></>}</small>}
    </>
  );
}

/** The batches whose issue was written with a reason that the creator took back, which nothing could write anew since: at one of its points, or on the
 * overview (`each`), where each is named. */
export function TakenBack({ slides, each = false }: { slides: Slide[]; each?: boolean }) {
  const ws = useWs(), all = useContext(ScenesContext), rowOf = (s: Slide) => { const key = all?.latest ? sameBatch(all.latest, s)?.key : s.key; return all?.how?.texts.find((r) => r.slide === key && r.taken_back); };
  if (["waiting", "making"].includes(ws.data.detail!.guided.state)) return null;             // it is being written anew
  /** What one they edited themselves needs: no run replaces it. */
  const way = (s: Slide) => (rowOf(s)!.ready ? "Show the new text, or edit yours once more." : "Edit it once more to have it without that reason.");
  return slides.filter(rowOf).map((s) => (
    <p key={s.key} className="sl-reads" role={each ? undefined : "status"}>
      {each ? `Batch ${s.n}: its` : "Its"} issue was written with a reason that you took back. Reviewers still read that text{s.issue?.by ? `, which you edited. ${way(s)}` : ". Try again, or run the review again, to have it written without it."}{" "}
      <Link to={ws.link(textPlace(s.n, "issue"))} state={{ told: true }}>Go to it</Link>
    </p>));
}

/** Of each text that the creator wrote by hand and that the explanation of the changed code has no place for: that it went, with the way to put it back.
 * On the overview (`each`) with its batch; in a batch under what stands there, so nothing moves when it comes. */
export const Lost = ({ slides, each = false }: { slides: Slide[]; each?: boolean }) => slides.flatMap((s) => TOPICS.filter((t) => s[t] === null).map((t) => <LostText key={`${s.key} ${t}`} slide={s} topic={t} each={each} />));
function LostText({ slide: s, topic, each }: { slide: Slide; topic: TopicName; each: boolean }) {
  const own = useOwnText({ slide: s.key, topic }, ""), ws = useWs(), pressed = useRef(false);
  useEffect(() => () => { if (pressed.current) focusSoon(() => document.querySelector<HTMLElement>(".sl-slide, .sl-overview")); }, []);          // the button goes with the line
  if (!own?.first.includes("mine")) return null;
  const name = topic === "solution" ? "solution" : s.kind === "new" ? "need" : "issue";
  const back = <Press what="mine" className={each ? "link" : "sl-btn first"} disabled={own.busy} onClick={() => { pressed.current = true; void own.run("mine").then((done) => { pressed.current = done; }); }}>{TEXT_NAMES.mine}</Press>;
  return each ? <p className="sl-reads sl-lost">Batch {s.n}, the {name}: {own.text} {back} <Link to={ws.link(textPlace(s.n, topic))} state={{ told: true }}>Go to it</Link></p>
    : <article className="sl-topic sl-lost"><span className={`sl-tag ${name}`}>The {name}</span><div className="sl-anew"><p role="status">{own.text}</p>{back}</div></article>;
}
