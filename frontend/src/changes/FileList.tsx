import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import Markdown from "../components/Markdown";
import SwarmPanel from "../components/SwarmPanel";
import { descriptionParts, plainTitle } from "../lib/markdown";
import { useViewer } from "../viewer";
import type { ReviewData } from "../workspace/useReview";
import { type ClGroup, type FileAt, type Talk, talkText, tickKey } from "./changes";

interface Props {
  data: ReviewData;
  groups: ClGroup[];
  /** The folder every file is under, left out of their names. */
  folder: string;
  at: FileAt | null;
  viewed: ReadonlySet<string>;
  /** The threads each file shows, by its `tickKey`. */
  talks: ReadonlyMap<string, Talk>;
  to: (at: FileAt) => string;
}

/** The changelists in order, each with its author, its status and its description, its files (how many comments each has, and a
 * tick on those the reader viewed) and its Swarm review. */
export default function FileList({ data, groups, folder, at, viewed, talks, to }: Props) {
  const me = useViewer();
  const box = useRef<HTMLElement>(null), here = at && tickKey(at);
  useEffect(() => {                                        // the file shown stays in view in the list's own scroll, without moving the page
    const el = box.current, row = el?.querySelector("[aria-current]");
    if (!el || !row) return;
    const list = el.getBoundingClientRect(), r = row.getBoundingClientRect();
    if (r.top < list.top) el.scrollTop -= list.top - r.top + 8;
    else if (r.bottom > list.bottom) el.scrollTop += r.bottom - list.bottom + 8;
  }, [here]);
  return (
    <section className="ch-files" aria-label="Changed files" ref={box}>
      <ol>
        {groups.map(({ cl, files }) => {
          const { title, body } = descriptionParts(cl.description ?? "");
          return (
            <li key={cl.cl} aria-labelledby={`ch-cl-${cl.cl}`}>
              <div className="ch-cl">
                <h2 id={`ch-cl-${cl.cl}`}>CL {cl.cl}</h2>
                <span className="ch-by">{[cl.user, cl.status].filter(Boolean).join(" · ")}</span>
              </div>
              <p className="ch-title">{plainTitle(title) || "(no description)"}</p>
              {body && <Description text={body} />}
              <ul>
                {files.map((f) => {
                  const key = tickKey(f.at), said = talks.get(key);
                  return (
                    <li key={key}>
                      <Link to={to(f.at)} aria-current={key === here ? "true" : undefined} title={f.at.depot}>
                        <span className="ch-name">{f.at.depot.slice(folder.length)}</span>{" "}
                        {f.add !== null && f.rem !== null && <span className="ch-count">+{f.add} −{f.rem}</span>}
                        {said && <>{" "}<span className="ch-said">{talkText(said)}</span></>}
                        {viewed.has(key) && <span className="ch-tick" role="img" aria-label="viewed">✓</span>}
                      </Link>
                    </li>
                  );
                })}
              </ul>
              <details className="ch-swarm">
                <summary>Swarm</summary>
                <SwarmPanel reviewId={data.id} row={cl} isOwner={!!me?.is_owner} onChange={data.loadDetail} />
              </details>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/** What follows a description's first line: about four lines of it (.ch-desc), with "more" when there is more. */
function Description({ text }: { text: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false), [long, setLong] = useState(false);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || open) return;                               // opened, nothing is cut off to measure: "less" stays
    const look = () => setLong(el.scrollHeight > el.clientHeight + 1);
    look();
    const seen = new ResizeObserver(look);
    seen.observe(el);
    return () => seen.disconnect();
  }, [text, open]);
  return (
    <>
      <div className={`ch-desc${open ? "" : " cut"}`} ref={box}><Markdown className="ws-desc" text={text} /></div>
      {long && <button className="link small ch-more" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "less" : "more"}</button>}
    </>
  );
}
