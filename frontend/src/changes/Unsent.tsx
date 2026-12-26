import { useContext, useId, useMemo, useState, useSyncExternalStore } from "react";
import type { Comment } from "../api";
import { NewComment } from "../components/Comments";
import { writtenOn } from "../lib/about";
import { type Box, DraftsContext, hereKey } from "../lib/drafts";
import type { ReviewData } from "../workspace/useReview";
import { aboutOf } from "./changes";

const none = () => () => { /* nothing to hear of */ };

/** Comments the reader is writing on lines or files that are `lost`: not there any more, or saying something else now. Each says what it was
 * written about; none stands under another line. One that is here stays until it is sent or discarded, also when it is cleared. */
export default function Unsent({ data, lost }: { data: ReviewData; lost: (box: Box) => boolean }) {
  const drafts = useContext(DraftsContext), id = useId(), [held, setHeld] = useState<Box[]>([]);
  const kept = () => (["line", "file"] as const).flatMap((kind) => (drafts?.here(kind) ?? []).map((anchor): Box => ({ key: hereKey(kind, anchor), kind, anchor, start: "" })));
  const keys = useSyncExternalStore(drafts?.subscribe ?? none, () => kept().map((b) => b.key).join("\n"));
  const now = useMemo(kept, [drafts, keys]);               // eslint-disable-line react-hooks/exhaustive-deps
  const more = now.filter((b) => lost(b) && !held.some((h) => h.key === b.key));
  if (more.length) setHeld([...held, ...more]);
  const rows = held.filter(lost);
  if (!drafts || !rows.length) return null;
  const close = (b: Box) => { drafts.write(b.key, ""); setHeld((all) => all.filter((h) => h.key !== b.key)); };
  return (
    <section className="cm-off" aria-labelledby={id}>
      <h3 id={id}>Comments you haven't sent</h3>
      {rows.map((b) => (
        <div key={b.key}>
          <p className="cm-about">{about(b)}</p>
          <NewComment reviewId={data.id} box={b} onChange={data.loadComments} onClose={() => close(b)} own={() => drafts.own(b)} />
        </div>
      ))}
    </section>
  );
}

function about({ kind, anchor: { text, ...place } }: Box): string {
  const where = aboutOf({ anchor_kind: kind, anchor: place } as unknown as Comment);
  return typeof text === "string" && text.trim() ? `${writtenOn(text)}, ${where}` : where;
}
