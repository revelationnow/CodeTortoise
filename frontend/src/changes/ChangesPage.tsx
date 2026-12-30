import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, errorText, type Stage } from "../api";
import Comments from "../components/Comments";
import ListedThreads from "../components/ListedThreads";
import { DraftsContext, draftsOf } from "../lib/drafts";
import { useHeard } from "../lib/useHeard";
import { useViewer } from "../viewer";
import type { ReviewData } from "../workspace/useReview";
import { clGroups, elsewhere, type FileAt, firstFile, namedFile, nextFile, sharedFolder, talk, talkAt, tickKey, viewedText } from "./changes";
import ChangesFile from "./ChangesFile";
import FileList from "./FileList";
import Unsent from "./Unsent";
import "./changes.css";

const count = (n: number, what: string) => `${n} ${what}${n === 1 ? "" : "s"}`;

/** A review read without AI (spec 2026-12-24-guided-read §4): its changelists and their files, the diff of the file the
 * address names (else the first), and the comments. Nothing on it comes from an analysis, also when an earlier run made one. A
 * review with AI shows it too, until its guided read is there. */
export default function ChangesPage({ data, above, explore, rerun = true }: {
  data: ReviewData;
  /** What stands above the page: how far the guided read is (spec §3). */
  above?: ReactNode;
  /** The address of Explore, for a review whose analysis it shows. */
  explore?: string;
  /** Whether Re-run stands in its head; `above` can hold it instead. */
  rerun?: boolean;
}) {
  const { files, comments } = data, d = data.detail!, me = useViewer();
  const [q] = useSearchParams(), path = `/${useParams()["*"] ?? ""}`, location = useLocation(), navigate = useNavigate();
  const groups = useMemo(() => clGroups(d.cls, files ?? []), [d.cls, files]);
  const viewed = useMemo(() => new Set(data.ticks?.files), [data.ticks]);
  const folder = useMemo(() => sharedFolder(files ?? []), [files]);
  const off = useMemo(() => (files ? elsewhere(comments, files) : []), [comments, files]);   // until the list is in, any line comment would look lost
  const talks = useMemo(() => talkAt(comments, files ?? []), [comments, files]), said = useMemo(() => talk(comments), [comments]);
  const to = (at: FileAt) => `/r/${data.id}?${new URLSearchParams({ file: at.depot, cl: String(at.cl) })}`;

  // an analysis goes on long after the changelists are read
  const reading = !data.ready && (d.mode === "changes" || files === undefined);
  const named = namedFile(groups, path, q);
  const at = named ?? firstFile(groups);
  const next = at && nextFile(groups, at);
  const diff = useRef<HTMLDivElement>(null);
  const picked = named ? tickKey(named) : null;
  useEffect(() => {                                        // a file picked is brought into view: on a phone its diff is far below the list
    const el = diff.current, page = el?.closest("main");
    if (!picked || !el || !page) return;
    const top = el.getBoundingClientRect().top - page.getBoundingClientRect().top;
    if (top < 0 || top > page.clientHeight / 2) el.scrollIntoView({ block: "start" });
  }, [picked, location.key]);                              // the key: picking the same file again goes there too

  const drafts = useMemo(() => draftsOf(data.id, me?.user ?? ""), [data.id, me?.user]);
  useHeard(data, drafts, me?.user ?? "");
  return (
    <DraftsContext.Provider value={drafts}><main className="ch-page">
      {above}
      <div className="ch-in">
        <header className="ch-head">
          <h1>{d.review.title}</h1>
          <span className="ch-where" title={`Workspace ${d.workspace.name} on ${d.workspace.server}`}>{d.workspace.name}</span>
          {said.n > 0 && <span className="ch-talk">{count(said.n, "comment")}, {said.open} open</span>}
          <span className="ch-viewed">{data.ticks && viewedText(groups, data.ticks)}</span>
          {explore && <Link to={explore}>Explore all code</Link>}
          {me?.is_owner && rerun && <Rerun data={data} />}
        </header>
        {reading && <div className="banner" role="status">Reading the changelists…</div>}
        {d.review.status !== "queued" && d.stages.map((s) => <StageNote key={s.name} stage={s} />)}
        {files && files.length > 0 && (
          <p className="ch-lead muted">{count(d.cls.length, "changelist")}, {count(files.length, "file")}
            {folder && <> under <span className="mono">{folder}</span></>}. Click any line to comment.</p>
        )}
        <div className="ch-cols">
          <FileList data={data} groups={groups} folder={folder} at={at} viewed={viewed} talks={talks} to={to} />
          <div className="ch-main" ref={diff}>
            {at ? <ChangesFile data={data} at={at} onNext={next ? () => navigate(to(next)) : null} />
              : files === undefined ? !reading && <p className="muted">Loading…</p>
              : !reading && !failed(d.stages) && <p className="muted">No files changed.</p>}
            {files && <Unsent data={data} lost={(b) => !files.some((f) => f.depot === b.anchor.path && f.cls.includes(b.anchor.cl as number))} />}
            <section className="ch-whole" aria-labelledby="ch-whole">
              <h2 id="ch-whole">Comments on the whole review</h2>
              <Comments reviewId={data.id} comments={comments} kind="review" anchor={{}} onChange={data.loadComments} />
              {off.length > 0 && <h3>Comments on other things</h3>}
              <ListedThreads threads={off} comments={comments} reviewId={data.id} onChange={data.loadComments} />
            </section>
          </div>
        </div>
      </div>
    </main></DraftsContext.Provider>
  );
}

const failed = (stages: Stage[]) => stages.some((s) => s.name === "ingest" && s.status === "failed");

const READS: Record<string, string> = { ingest: "The changelists", swarm_read: "The Swarm reviews" };

/** What went wrong reading the changelists or their Swarm reviews, in the server's words; nothing for a stage that went well or
 * is an analysis's. A queued review's stages are still its last run's, so the page shows none then. */
function StageNote({ stage: s }: { stage: Stage }) {
  const what = READS[s.name];
  if (!what || (s.status !== "failed" && s.status !== "degraded")) return null;
  const bad = s.status === "failed";
  return (
    <div className={`banner ${bad ? "error" : "warn"}`} role={bad ? "alert" : undefined}>
      <strong>{what} could not be {bad ? "" : "fully "}read</strong>{s.message.trim() && `: ${s.message}`}
    </div>
  );
}

/** The owner's Re-run; when a run would now analyse the review, it says so. */
function Rerun({ data }: { data: ReviewData }) {
  const [refused, setRefused] = useState(""), { ai, model } = data.detail!.workspace;
  const run = () => {
    setRefused("");
    api.rerun(data.id).then(data.loadDetail).catch((e) => setRefused(errorText(e, "The server did not accept the re-run.")));
  };
  return (
    <>
      <button title="Read the changelists again" disabled={!data.ready} onClick={run}>Re-run</button>
      {data.ready && ai && data.detail!.mode === "changes" && (
        <p className="ch-again">{model ? "A model is configured. Re-run to analyse this review."
          : "This workspace analyses its reviews. Re-run to analyse this one."}</p>
      )}
      {refused && <div className="banner error ch-refused" role="alert">{refused}</div>}
    </>
  );
}
