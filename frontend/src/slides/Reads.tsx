import { Link } from "react-router-dom";
import Prose from "../guided/Prose";
import Press from "../lib/Press";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { type OwnText, useOwnText } from "./useScenes";
import type { ReadOf, Slide, TopicName } from "./types";

/** What the creator can do with the text that a sentence at a point is of. */
export const useTextOf = (s: Slide, topic: TopicName | null): OwnText | null => { const tag = (topic && s[topic]?.tag) || ""; return useOwnText(tag ? { slide: s.key, topic: topic! } : null, tag); };

/** What reviewers read, or see at an animation's end, of what a point tells, for they aren't told of the point. Beside it the way to have it made again: a text here, by `onAgain`;
 * an animation where it stands. */
export default function Reads({ slide: s, reads, onAgain }: { slide: Slide; reads: ReadOf[]; onAgain: (topic: TopicName) => void }) {
  const ws = useWs();
  return reads.map((r, i) => (
    <p key={i} className="sl-reads">
      <span className="muted">{r.of === "animation" ? "The animation reviewers see ends with:" : "Reviewers read:"}</span> “<Prose text={r.text} />”{" "}
      {r.of === "animation" ? <Link to={ws.link(place({ kind: "guided", batch: s.n, side: "reviewers", spot: "solution" }))} state={{ film: true }}>Go to it</Link>
        // a text has one button, after the last of its sentences here
        : reads.slice(i + 1).every((x) => x.of !== r.of) && <Text slide={s} topic={r.of} onAgain={onAgain} />}
    </p>));
}

function Text({ slide, topic, onAgain }: { slide: Slide; topic: TopicName; onAgain: (topic: TopicName) => void }) {
  const own = useTextOf(slide, topic);
  if (!own) return null;
  const can = own.menu.includes("again") && !own.off;
  return (
    <>
      {can && <button type="button" className="link" disabled={own.busy} onClick={() => onAgain(topic)}>Write it again…</button>}
      {own.text && <small className="muted" role="status">{own.text}{own.first.map((x) => <Press key={x} what={`${x} ${own.text}`} className="link" disabled={own.busy} onClick={() => { if (x !== "again") void own.run(x); }}>{x === "show" ? "Show it" : "Update"}</Press>)}</small>}
    </>
  );
}
