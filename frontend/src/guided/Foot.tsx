import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { Comment } from "../api";
import { errorText } from "../api";
import { nextUnread } from "../reading/plan";
import { useWs } from "../workspace/context";
import { batchAnchor, cut } from "./anchors";
import { useBatchLink } from "./links";
import { Threads, useBoxes, useTalk } from "./talk";
import type { ChapterView } from "./types";
import { WHY } from "./Why";

/** The words of a chapter that carry their own comments, as those keep them. */
const words = (ch: ChapterView) => new Set([WHY, ...ch.questions.map((q) => q.text), ...ch.why.open.flatMap((g) => g.asked.map((a) => a.text)),
  ch.why.open.map((g) => g.text).filter(Boolean).join(" "), ...ch.why.disputes.map((d) => d.asks || d.text)].map((t) => cut(t)));

/** The end of a chapter (§5.3): Mark as read, which is the reader's own and goes to the next batch they haven't read, and what was said
 * on the batch as a whole. */
export default function Foot({ ch }: { ch: ChapterView }) {
  const { data } = useWs(), { view, drafts } = useTalk(), navigate = useNavigate(), to = useBatchLink();
  const [busy, setBusy] = useState(false), [refused, setRefused] = useState("");
  const batches = data.ticks?.batches, read = !!batches?.includes(ch.key);
  const mark = () => {
    if (busy) return;
    setBusy(true);
    setRefused("");
    data.tick("batch", ch.key, !read).then(() => {
      if (read) return;
      const next = nextUnread(view.chapters.map((c) => c.key), new Set([...batches!, ch.key]), ch.key);
      if (next) navigate(to(view.chapters.find((c) => c.key === next)!.n));
      else {
        const last = document.querySelector<HTMLElement>(".gd-end :is(h2, p)[tabindex]");
        last?.scrollIntoView({ block: "start" });
        last?.focus({ preventScroll: true });
      }
    }, (e) => setRefused(errorText(e, "The server did not keep that."))).finally(() => setBusy(false));
  };
  const { boxes } = useBoxes(useMemo(() => [`${ch.key}|`], [ch.key])), own = useMemo(() => words(ch), [ch]);
  const roots = data.comments.filter((c: Comment) => c.parent_id === null && c.anchor_kind === "batch" && c.anchor.key === ch.key && !own.has(String(c.anchor.text)));
  return (
    <div className="gd-foot">
      <div className="gd-asks">
        {batches && read && <span className="ok">Read</span>}
        {batches && <button type="button" className={read ? "link" : ""} onClick={mark}>{read ? "Mark as unread" : "Mark as read"}</button>}
        <button type="button" className="link" onClick={(e) => drafts.open("batch", batchAnchor(ch, ""), "", undefined, e.currentTarget)}>Comment on this batch</button>
        {refused && <span className="error" role="alert">{refused}</span>}
      </div>
      {(roots.length > 0 || boxes.length > 0) && <div className="gd-talk"><Threads roots={roots} boxes={boxes} /></div>}
    </div>
  );
}
