import { useEffect, useRef, useState } from "react";
import type { ClRow } from "../api";
import { PostSummary } from "../components/SwarmPanel";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";

const NAME = "Post review to Swarm";

/** The owner's way to post their review to Swarm (§4): the headline, what they marked and their open comments, read before it goes. With more than
 * one Swarm review it asks which. */
export default function PostReview() {
  const { data } = useWs(), me = useViewer(), { cls } = data.detail!, [to, setTo] = useState<number | null>(null), [asks, setAsks] = useState(false);
  const button = useRef<HTMLButtonElement>(null), box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (asks) box.current?.focus(); }, [asks]);
  const reviews = new Map<number, ClRow[]>();
  for (const c of cls) if (c.swarm) reviews.set(c.swarm.id, [...(reviews.get(c.swarm.id) ?? []), c]);
  const several = reviews.size > 1, first = [...reviews.values()][0]?.[0];
  // the one it was opened for stays when its changelist lost its Swarm review meanwhile: it says so
  const [last, setLast] = useState(first?.cl);
  if (last === undefined && first) setLast(first.cl);
  if (!me?.is_owner || last === undefined) return null;
  const row = cls.find((c) => c.cl === (several ? to : last));
  const posts = row && <PostSummary key={row.cl} reviewId={data.id} cl={row.cl} swarm={row.swarm ?? null} onPosted={() => void data.loadDetail()} name={NAME} note={data.detail!.review.shared_at === null ? "You haven’t shared this review. Its link opens for others only once you do." : undefined} begins={several} onClose={() => { if (several) button.current?.focus(); }} />;
  if (!several) return <div className="sl-post">{posts}</div>;
  return (
    <div className="sl-post">
      <button type="button" ref={button} aria-expanded={asks} onClick={() => { setTo(null); setAsks(!asks); }}>{NAME}</button>
      {asks && (
        <div className="sw-row" role="group" aria-label="To which Swarm review?" ref={box} tabIndex={-1}>
          <span>To which Swarm review?</span>
          {[...reviews].map(([id, of]) => <button key={id} type="button" onClick={() => { setAsks(false); setTo(of[0].cl); }}>#{id}, for {of.map((c) => `CL ${c.cl}`).join(" and ")}</button>)}
        </div>)}
      {posts}
    </div>
  );
}
