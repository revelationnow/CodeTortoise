import { Fragment, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { Comment } from "../api";
import { errorText } from "../api";
import { nextUnread } from "../reading/plan";
import { useWs } from "../workspace/context";
import { batchAnchor, spoken } from "./anchors";
import { useBatchLink } from "./links";
import { Threads, useBoxes, useRead, useTalk } from "./talk";
import { spell } from "./text";
import type { ChapterView } from "./types";

/** The end of a chapter (§5.3): Mark as read, which is the reader's own and goes to the next batch they haven't read, and what was said
 * on the batch as a whole, or on words of it that the page has no place for any more, which stand above it then. */
export default function Foot({ ch }: { ch: ChapterView }) {
  const { data } = useWs(), view = useRead(), { drafts } = useTalk(), navigate = useNavigate(), to = useBatchLink();
  const [busy, setBusy] = useState(false), [refused, setRefused] = useState("");
  const [ended, setEnded] = useState(0);                   // counts the times it was the last to be read
  useEffect(() => {                                        // once the end is drawn that knows of it
    if (!ended) return;
    const last = document.querySelector<HTMLElement>(".gd-end :is(h2, p)[tabindex]");
    last?.scrollIntoView({ block: "start" });
    last?.focus({ preventScroll: true });
  }, [ended]);
  const batches = data.ticks?.batches, read = !!batches?.includes(ch.key);
  const mark = () => {
    if (busy) return;
    setBusy(true);
    setRefused("");
    data.tick("batch", ch.key, !read).then(() => {
      if (read) return;
      const next = nextUnread(view.chapters.map((c) => c.key), new Set([...batches!, ch.key]), ch.key);
      if (next) navigate(to(view.chapters.find((c) => c.key === next)!.n));
      else setEnded((n) => n + 1);
    }, (e) => setRefused(errorText(e, "The server did not keep that."))).finally(() => setBusy(false));
  };
  const { boxes } = useBoxes(useMemo(() => [`${ch.key}|`], [ch.key])), own = useMemo(() => spoken(ch), [ch]);
  const roots = data.comments.filter((c: Comment) => c.parent_id === null && c.anchor_kind === "batch" && c.anchor.key === ch.key && !own.has(String(c.anchor.text)));
  return (
    <div className="gd-foot">
      <div className="gd-asks">
        {batches && read && <span className="ok">Read</span>}
        {batches && <button type="button" className={read ? "link" : ""} onClick={mark}>{read ? "Mark as unread" : "Mark as read"}</button>}
        <button type="button" className="link" onClick={(e) => drafts.open("batch", batchAnchor(ch, ""), "", undefined, e.currentTarget)}>Comment on this batch</button>
        {refused && <span className="error" role="alert">{refused}</span>}
      </div>
      {(roots.length > 0 || boxes.length > 0) && (
        <div className="gd-talk">
          {roots.map((c) => <Fragment key={c.id}>{!!c.anchor.text && <p className="cm-about">on “{spell(String(c.anchor.text))}”</p>}<Threads roots={[c]} boxes={[]} /></Fragment>)}
          <Threads roots={[]} boxes={boxes} />
        </div>
      )}
    </div>
  );
}
