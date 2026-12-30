export type Severity = "info" | "low" | "medium" | "high";
export type StageStatus = "pending" | "running" | "ok" | "degraded" | "failed" | "skipped";

/** A sign-in: the session's user on one Perforce server (spec 2026-10-31 §7). */
export interface Login { server: string; user: string }
/** The session (spec 2026-10-31 §8): one sign-in per Perforce server, and the workspaces it owns. Inside a review, who the
 * session is comes from the review's `viewer` instead (viewer.ts). */
export interface Me { logins: Login[]; owner_of: number[] }
/** A Perforce server some workspace is on, and the session's user there (null: not signed in to it). */
export interface ServerRow { server: string; user: string | null }
/** The workspace a review belongs to. */
export interface WorkspaceRef { id: number; name: string; server: string }
/** A workspace's settings as its owner edits them (spec 2026-10-31 §9); `compile_commands` is "auto", a path, or one per line. */
export interface WorkspaceFields {
  name: string; vcs: "p4" | "git"; p4port: string | null; client: string | null; p4user: string; root: string;
  compile_commands: string; build_root: string | null; swarm_url: string | null; settings: string;
}
/** A workspace as the Workspaces page lists it (spec 2026-10-31 §8); `fields` only for its owner. */
export interface WorkspaceRow extends WorkspaceRef {
  client: string | null; vcs: "p4" | "git"; ready: boolean; reason: string | null; seed: boolean; is_owner: boolean;
  /** May edit or remove it: its owner, or the owner of the seed (one saved with a server or user nobody can sign in as). */
  can_manage: boolean;
  /** Its reviews are analysed; false: without AI they read their changes only. */
  ai: boolean;
  fields?: WorkspaceFields;
  /** Its checks, with `fields`: what a save answers, once its bundle has loaded in the background. */
  checks?: HealthCheck[];
}
/** A workspace's `reason` while its bundle is being built: right after a start, an add or an edit. */
export const LOADING = "loading";
/** What `codetortoise init` finds at a root (spec 2026-10-31 §8): P4CONFIG's server, client and user, the compile databases. */
export interface Detected {
  root: string; p4port: string | null; client: string | null; p4user: string | null; compile_commands: string[];
  client_root: string | null; notes: string[];
}
export interface ReviewRow {
  id: number; title: string; created_by: string; created_at: string;
  status: string; risk: "low" | "medium" | "high" | null; cls: number[];
  /** What to act on (spec 2026-10-07-review-reading §5.4); null: run before the reading existed. */
  headline?: Headline | null;
  /** Its workspace (spec 2026-10-31 §8); not on the answer to a review just created. */
  workspace?: WorkspaceRef;
  /** When its creator let the reviewers in; null: it is a draft, which nobody else can open (spec 2026-12-27-issue-then-solution §4). */
  shared_at: string | null;
  /** Last run before its findings were its creator's alone: it shows everybody what it did. */
  findings_open: boolean;
}
export interface Stage { name: string; status: StageStatus; message: string; started_at: string | null; finished_at: string | null }
export interface SwarmInfo { id: number; state: string; state_label?: string; url: string; votes: Record<string, number>; author?: string }
/** The summary for Swarm: its text, the Swarm review it goes to, and whether one went there before. */
export interface SwarmSummary { text: string; swarm: number | string; url: string; posted: boolean }
export interface ClRow { review_id: number; cl: number; status: string; user: string | null; description: string | null; swarm: SwarmInfo | null }
/** How far a review's guided read is (backend/codetortoise/guided/making.py). `read`: there is one to show, whatever `state`
 * says; it goes first. `kept`: that one is from before, a later try failed. `why`: why, or what is missing; "" for all but the review's owner. */
export interface GuidedState {
  state: "off" | "old" | "waiting" | "making" | "ready" | "failed"; why: string; scenes: "none" | "making" | "ready"; read: boolean; kept: boolean;
  missing?: MissingScenes | null;
}
/** The animations that couldn't be made, for the review's creator alone. `at`: where they belong; `can`: they can be asked for now; `drawing`:
 * they are being made, `first`: for the first time, so that none is missing yet. */
export interface MissingScenes { at: { slide: string; point: string }[]; why: string; can: boolean; drawing: boolean; first: boolean }
/** A review, its CLs and stages, its workspace, and who the session is inside it: its sign-in on the review's server
 * (spec 2026-10-31 §8). `mode` "changes": it read its changelists only, and has no analysis (spec 2026-12-24-guided-read). */
export interface ReviewDetail {
  review: ReviewRow; mode: "changes" | "full"; cls: ClRow[]; stages: Stage[];
  /** `ai`: a run would analyse the review now; `model`: with a model; `answers`: a question to the AI is answered (`llm` of `/ai`). */
  workspace: WorkspaceRef & { ai: boolean; model: boolean; answers: boolean };
  viewer: { user: string; is_owner: boolean };
  guided: GuidedState;
}

export interface Evidence { text: string; file: string | null; line: number | null; severity: Severity }
export interface Cited { text: string; cites: string[]; verified: boolean }
export interface Finding {
  id: string; kind: string; severity: Severity; title: string; nodes: string[]; evidence: Evidence[]; summary: string;
  explanation: string | null; verify_steps: string[]; hypotheses: Cited[]; state: "open" | "ack" | "dismissed";
  /** Depot paths behind the finding (null: unknown). */
  files: string[] | null;
  /** A new field write: neutral until the AI judges it; `verdict` is that judgement (null: not assessed). The strong
   * model's story review (`verdict_source` "tier1") judges any finding, citing node ids and file:line it was shown. */
  side_effect?: boolean; verdict?: "hazard" | "needs_review" | "no_hazard" | null; verdict_reason?: string | null;
  verdict_cites?: string[]; verdict_source?: "tier1" | "tier2" | null;
  /** A write to a shared sink: hidden unless the viewer shows them. */
  sink?: boolean;
}
/** The shared sink rules (spec 2026-10-09 §6): tortoise.yaml's threshold and patterns, and the owner's marks. */
export interface SinkRules { threshold: number; patterns: string[]; marked: string[] }
/** A node's name for the workspace (review workspace §4.2): the reader sees names, never node ids. */
export interface NodeName { label: string; kind: string; path: string | null; line: number | null; story: string | null }
export type Names = Record<string, NodeName>;
export interface Neighbour extends NodeName { id: string; changed: boolean; test: boolean }
export interface Neighbours { node: Neighbour; callers: { total: number; items: Neighbour[] }; callees: { total: number; items: Neighbour[] } }
export interface PerCl { cl: number; before: string; after: string }
/** A changed file as the review lists it: no text, which comes with `api.file` when the file is shown. */
export interface ChangedFile {
  depot: string; local: string; action: string; base_rev: string | null; cls: number[];
  /** The lines each CL adds and removes; absent on a list stored before the counts. */
  per_cl?: { cl: number; add: number; rem: number }[];
}
export interface FileChange {
  depot: string; local: string; action: string; before: string; after: string; base_rev: string | null; per_cl: PerCl[];
  /** Who wrote each line, for a file several CLs of the review edit (spec 2026-10-07-review-reading-phase2 §4). */
  lines?: FileLines;
  /** Where its functions are, where they were asked for. */
  functions?: FnAt[];
}
export type AnchorKind = "line" | "function" | "finding" | "chapter" | "review" | "story" | "flow" | "file" | "check" | "batch" | "scene"
  /** `hidden`: on something that only the creator sees, which the server doesn't tell a reviewer, nor whether it is resolved. */
  | "point" | "hidden";
export interface Comment {
  id: number; review_id: number; parent_id: number | null; author: string; body: string;
  anchor_kind: AnchorKind; anchor: Record<string, unknown>; resolved?: boolean; created_at: string; edited_at: string | null;
  ai_meta: AiMeta | null;
  /** Of one on a step of a drawing: the step isn't there any more. */
  gone?: boolean;
  /** For the creator: it is from before findings were theirs alone, and reviewers read it, so nobody edits it. */
  kept?: boolean;
  /** For the creator: what to say it is on when it is brought back; absent: the same as before. */
  undo?: Record<string, unknown>;
  /** On this page alone: it was deleted while the reader writes on it (lib/deleted.ts). */
  deleted?: boolean;
}
/** A tortoise reply's state (spec 2026-10-03 §5). */
export interface AiMeta { pending: boolean; round?: number; of?: number; read: string[]; files: string[]; calls: number; error: string | null }
export type AiKind = "flow" | "finding" | "file" | "story";
export interface AiJob { id: number; user: string; kind: string; target: string; status: "running" | "done" | "failed" | "refused"; error: string | null }
/** A review's design context (spec 2026-11-02 §8): what the code can't say, as its owner gave it. */
export interface ContextDoc { name: string; text: string; url: string | null }
export interface HandCondition { test: string; function: string | null }
export interface DesignContext {
  notes: string; documents: ContextDoc[]; conditions: { add: HandCondition[]; remove: string[] };
  components: { name: string; globs: string[] }[];
}
/** The context and what its panel needs: the characters the prompts read of it, the cap, whether this server reads links,
 * and whether its workspace makes the design overview (off, the context reaches only the AI's opening). */
export interface DesignContextView { context: DesignContext; chars: number; cap: number; links: boolean; design: boolean }
export interface AiCall { id: number; user: string; purpose: string; target: string | null; model: string | null;
  started_at: string; finished_at: string | null; prompt_tokens: number | null; completion_tokens: number | null;
  outcome: "ok" | "failed" | "refused" | "running" | null; error: string | null; requests: number }
export interface FileSummary { summary: string; check: string[]; files: string[] | null; by: string; at: string }
export interface AiView {
  used: number; budget: number; by_person: Record<string, number>; by_purpose: Record<string, number>;
  llm: boolean; me_today: number; me_limit: number; per_mention: number; is_owner: boolean; jobs: AiJob[];
  file_summaries: Record<string, FileSummary>;
  /** The strong model's calls on this review (stories and risk review) and its name (null: not configured). */
  tier1?: { used: number; budget: number };
  /** Calls for the explanation, by whichever model, since the review's last run started. */
  read?: { used: number; budget: number }; strong?: string | null;
}
export interface HealthCheck { name: string; ok: boolean; hard: boolean; detail: string }
export interface Health { checks: HealthCheck[]; ready: boolean; index_generation: number; libclang: string | null; strip_flags: string[]; index_building: boolean;
  p4_sources: Record<string, string>;
  ai: { limits?: { per_review: number; per_person_daily: number; per_mention: number }; calls_today?: number } }

export type { Board, Overview, SourceText, StoryDetail, StorySet } from "./board/types";
import type { Board, Overview, SourceText, StoryDetail, StorySet } from "./board/types";
import { quietBoard, quietFindings, quietStory, showSinks } from "./lib/sinks";
import type { FnAt } from "./guided/types";
import type { Callers } from "./slides/callers";
import type { About, Became, PointState, Scenes, SlidesView, Told, TextNow, TopicName } from "./slides/types";
import type { ReadTicks } from "./reading/plan";
import type { FileLines, Headline, Mark, Reading } from "./reading/types";
export type { Headline, Mark, Reading } from "./reading/types";

export class ApiError extends Error {
  /** `server`: the Perforce server to sign in to, on a 401 for a review there (spec 2026-10-31 §7). `body`: all the answer said. */
  constructor(public status: number, message: string, public server: string | null = null, public body: unknown = null) { super(message); }
}

/** What to tell the reader of a call that failed: the error's own words, or `fallback` when it has none. A refusal can come
 * without any: an `ApiError`'s message is the response's `detail`, else its status text, and over HTTP/2 there is no status text. */
export function errorText(e: unknown, fallback: string): string {
  const said = typeof e === "string" ? e : (e as { message?: unknown } | null | undefined)?.message;
  return (typeof said === "string" && said.trim()) || fallback;
}

/** What became of a point, or what was answered there, while the page showed something else, which is why the server refused; null: that isn't why. */
export const meanwhile = (e: unknown): Became | null => (e instanceof ApiError && e.status === 409 && (e.body as { now?: Became } | null)?.now) || null;

/** The same of a text that was corrected by hand. */
export const textMeanwhile = (e: unknown): TextNow | null => (e instanceof ApiError && e.status === 409 && (e.body as { now?: TextNow } | null)?.now) || null;

export const UNREACHED = "The server can’t be reached. Nothing was lost; try again.";
/** The same of something the reader did, whose words stay with them. Of a server that can't be reached a browser says only "Failed to fetch". */
export function refusal(e: unknown, fallback: string): string {
  return e instanceof TypeError && /fetch|network|load failed/i.test(e.message) ? UNREACHED : errorText(e, fallback);
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  return (await send(method, path, body)).json() as Promise<T>;
}

/** Whose answer the creator asks for: "reviewer", what one of them gets; null: their own. */
export type As = "reviewer" | null;
const seenAs = (as: As) => (as ? `?as=${as}` : "");

/** What came with a tag; the next time, `null` stands for the same (`tagged`). */
export interface Tagged<T> { value: T; tag: string | null }

/** Asks for what is dear to send. `have`: the tag of what is here already; null: that is still so. */
async function tagged<T>(path: string, have: string | null): Promise<Tagged<T> | null> {
  const res = await send("GET", path, undefined, have ? { "If-None-Match": have } : {});
  return res.status === 304 ? null : { value: (await res.json()) as T, tag: res.headers.get("ETag") };
}

/** Told of each answer that a review isn't shared (any more), whatever was asked of it: whose review it is. What was asked of another review, or of something
 * whose review its address doesn't tell, may come late and says nothing of this one. */
const closed = new Set<(path: string, creator: string) => void>();
export function onClosed(id: number, fn: (creator: string) => void) {
  const hear = (path: string, creator: string) => { if (new RegExp(`^/api/reviews/${id}(?![^/?])`).test(path)) fn(creator); };
  closed.add(hear);
  return () => { closed.delete(hear); };
}

/** Characters of a request that a browser finishes after its page is gone: it does so for 64 KB together. */
const OUTLIVES = 10_000;
async function send(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<Response> {
  const text = body === undefined ? undefined : JSON.stringify(body);
  const res = await fetch(path, {
    method,
    keepalive: text !== undefined && text.length < OUTLIVES,         // what somebody sent arrives, also when they leave at once
    credentials: "same-origin",
    headers: body === undefined ? headers : { ...headers, "Content-Type": "application/json" },
    body: text,
  });
  if (!res.ok && !(res.status === 304 && "If-None-Match" in headers)) {
    let msg = res.statusText, server: string | null = null, said: unknown = null;
    try {
      const body = await res.json();
      said = body;
      msg = body.detail ?? msg;
      if (typeof body.server === "string") server = body.server;
    } catch { /* not json */ }
    const creator = res.status === 403 && (said as { creator?: unknown } | null)?.creator;
    if (typeof creator === "string") closed.forEach((fn) => fn(path, creator));
    throw new ApiError(res.status, typeof msg === "string" ? msg : JSON.stringify(msg), server, said);
  }
  return res;
}

export const api = {
  me: () => call<Me>("GET", "/api/me"),
  /** The Perforce servers of all workspaces, with the session's user on each (the sign-in form's picker). */
  servers: () => call<ServerRow[]>("GET", "/api/servers"),
  /** Sign in to `server` (null: the only one there is), adding to the session's sign-ins. */
  login: (server: string | null, user: string, password: string) =>
    call<Login>("POST", "/api/login", { server: server ?? undefined, user, password }),
  logout: () => call("POST", "/api/logout"),
  /** The workspaces on the session's servers (spec 2026-10-31 §8). */
  workspaces: () => call<WorkspaceRow[]>("GET", "/api/workspaces"),
  /** Saved even when its checks fail; the answer carries them (spec 2026-10-31 §11). */
  addWorkspace: (body: WorkspaceFields) => call<WorkspaceRow & { checks: HealthCheck[] }>("POST", "/api/workspaces", body),
  editWorkspace: (wid: number, body: WorkspaceFields) => call<WorkspaceRow & { checks: HealthCheck[] }>("PUT", `/api/workspaces/${wid}`, body),
  removeWorkspace: (wid: number) => call("DELETE", `/api/workspaces/${wid}`),
  detect: (root: string) => call<Detected>("POST", "/api/workspaces/detect", { root }),
  health: (wid: number) => call<Health>("GET", `/api/workspaces/${wid}/health`),
  rebuildIndex: (wid: number) => call("POST", `/api/workspaces/${wid}/index/rebuild`),
  reviews: () => call<ReviewRow[]>("GET", "/api/reviews"),
  /** A review in workspace `workspace_id` (left out: the only workspace there is), with notes for its design. */
  createReview: (cls: number[], title?: string, workspace_id?: number, design_context?: string) =>
    call<ReviewRow>("POST", "/api/reviews", { workspace_id, cls, title, design_context }),
  review: (id: number) => call<ReviewDetail>("GET", `/api/reviews/${id}`),
  rerun: (id: number, fresh = false) => call("POST", `/api/reviews/${id}/rerun${fresh ? "?fresh=true" : ""}`),
  /** The same as slides: what a review opens on. `as`: for its creator, what a reviewer gets. */
  slides: (id: number, have: string | null = null, as: As = null) => tagged<SlidesView>(`/api/reviews/${id}/slides${seenAs(as)}`, have),
  /** What the creator does with a point; what became of it is in the answer. */
  /** `was`: the `sign` of what became of it, as the page shows it. The server refuses when something else did meanwhile (`meanwhile`). So with the next, and with an answer. */
  settlePoint: (id: number, key: string, state: Extract<PointState, "fixing" | "fine" | "asked">, text: string, was: string) =>
    call<Became>("PUT", `/api/reviews/${id}/points/${key}`, { state, text, was }),
  reopenPoint: (id: number, key: string, was: string) => call<Became>("DELETE", `/api/reviews/${id}/points/${key}?${new URLSearchParams({ was })}`),
  /** The animations as their creator can change them. The others answer the same. */
  scenes: (id: number) => call<Scenes>("GET", `/api/reviews/${id}/scenes`),
  /** `tag`: of the drawing that they looked at, or that is offered to them ("show"); `step`: what was done with it last, so far as they know. */
  settleScene: (id: number, key: string, what: "use" | "remove" | "undo" | "show", tag: string, step: string) => call<Scenes>("PUT", `/api/reviews/${id}/scenes/${key}`, { do: what, tag, step }),
  /** Has it drawn again; "": in another way. */
  redrawScene: (id: number, key: string, wish: string) => call<Scenes>("POST", `/api/reviews/${id}/scenes/${key}/redraw`, { wish }),
  /** Has those drawn that are missing, and no others. */
  drawMissing: (id: number) => call("POST", `/api/reviews/${id}/missing-scenes`),
  animatePoint: (id: number, key: string) => call<Scenes>("POST", `/api/reviews/${id}/points/${key}/scene`),
  /** The same of a text of a batch, "B1": `tag` is of the text that they looked at, or that is offered to them ("show", "mine"); `over`: of the one on the screen, which that takes the place of. */
  settleText: (id: number, batch: string, topic: TopicName, what: "show" | "undo" | "mine", tag: string, step: string, over: string) => call<Scenes>("PUT", `/api/reviews/${id}/texts/${batch}/${topic}`, { do: what, tag, step, over }),
  /** What the creator wrote by hand in the place of the text with this `tag`. */
  editText: (id: number, batch: string, topic: TopicName, title: string, text: string, tag: string) => call<Scenes>("PUT", `/api/reviews/${id}/texts/${batch}/${topic}/words`, { title, text, tag }),
  rewriteText: (id: number, batch: string, topic: TopicName, wish: string, tag: string) => call<Scenes>("POST", `/api/reviews/${id}/texts/${batch}/${topic}/rewrite`, { wish, tag }),
  /** What the creator answers on a changelist; `point`: the key of the one that asks, else it goes by `about`. `queued`: whether the
   * explanation is made anew with it. */
  /** `message`: the words of the changelist's message that they were asked about. */
  giveReason: (id: number, cl: number, answer: { text: string; point?: string; about?: About; message?: string; was: string }) =>
    call<{ by: string; text: string; sign: string; queued: boolean }>("PUT", `/api/reviews/${id}/reasons/${cl}`, answer),
  unshare: (id: number) => call<{ shared_at: null }>("DELETE", `/api/reviews/${id}/share`),
  /** The creator takes one back: what they answered to this point, or as a quote of the slides has it. */
  takeReasonBack: (id: number, cl: number, which: ({ point: string } | { kind: About; about: string }) & { was: string }) =>
    call<{ queued: boolean }>("DELETE", `/api/reviews/${id}/reasons/${cl}?${new URLSearchParams(which)}`),
  /** What they have answered. */
  reasons: (id: number) => call<{ cl: number; kind: About; about: string; text: string }[]>("GET", `/api/reviews/${id}/reasons`),
  /** How far the explanation being made is, for the creator; null: none is being made. */
  making: (id: number) => call<Told | null>("GET", `/api/reviews/${id}/making`),
  /** Who calls the functions they show; seconds when nobody asked since the explanation was made. */
  callers: (id: number) => call<Callers>("GET", `/api/reviews/${id}/callers`),
  /** Make it again (the owner): refused while the review runs, while one is being made, and where the review's own run failed. */
  makeGuided: (id: number) => call<GuidedState>("POST", `/api/reviews/${id}/guided`),
  /** Where the workspace differs from what the change was made on, for a page that loads no board. */
  drift: (id: number) => call<{ text: string; kind?: string; severity?: "warn" | "info" }[]>("GET", `/api/reviews/${id}/drift`),
  designContext: (id: number) => call<DesignContextView>("GET", `/api/reviews/${id}/design-context`),
  saveDesignContext: (id: number, c: DesignContext) =>
    call<{ queued: boolean; chars: number; context: DesignContext }>("PUT", `/api/reviews/${id}/design-context`, c),
  board: (id: number, cluster?: string | null) =>
    call<Board>("GET", `/api/reviews/${id}/board${cluster ? `?${new URLSearchParams({ cluster })}` : ""}`)
      .then((b) => quietBoard(b, showSinks())),
  overview: (id: number) => call<Overview>("GET", `/api/reviews/${id}/overview`),
  stories: (id: number) => call<StorySet>("GET", `/api/reviews/${id}/stories`),
  story: (id: number, sid: string) => call<StoryDetail>("GET", `/api/reviews/${id}/stories/${sid}`)
    .then((d) => quietStory(d, showSinks())),
  reading: (id: number) => call<Reading>("GET", `/api/reviews/${id}/reading`),
  /** The marks alone, for a page that shows checks without the reading. */
  marks: (id: number) => call<Record<string, Mark>>("GET", `/api/reviews/${id}/checks/marks`),
  /** "Looks fine" on a To check row, for everyone viewing the review; its key holds "|", so it is encoded. */
  markCheck: (id: number, key: string) => call<Mark>("POST", `/api/reviews/${id}/checks/${encodeURIComponent(key)}/mark`),
  unmarkCheck: (id: number, key: string) => call("DELETE", `/api/reviews/${id}/checks/${encodeURIComponent(key)}/mark`),
  /** All look fine: every place of a cause at once (spec 2026-10-16 §4.3). */
  markChecks: (id: number, keys: string[]) => call<{ marked: Mark[] }>("POST", `/api/reviews/${id}/checks/marks`, { keys }),
  /** Reopen several places at once, every key or none (a Flows row's Reopen). */
  unmarkChecks: (id: number, keys: string[]) => call("POST", `/api/reviews/${id}/checks/unmarks`, { keys }),
  /** The signed-in reader's own ticks (spec 2026-10-07-review-reading-phase2 §6). */
  ticks: (id: number) => call<ReadTicks>("GET", `/api/reviews/${id}/ticks`),
  /** A file's key is `<cl>|<depot>`: it is viewed in each CL that touches it. */
  tick: (id: number, kind: "story" | "check" | "file" | "batch", key: string, on: boolean) =>
    call(on ? "PUT" : "DELETE", `/api/reviews/${id}/ticks/${kind}/${encodeURIComponent(key)}`),
  locate: (id: number, q: { node?: string; flow?: string; finding?: string }) =>
    call<{ cluster: string | null; story?: string | null }>("GET", `/api/reviews/${id}/locate?${new URLSearchParams(q)}`),
  source: (id: number, path: string, side: "before" | "after" = "after") =>
    call<SourceText>("GET", `/api/reviews/${id}/source?${new URLSearchParams({ path, side })}`),
  names: (id: number) => call<Names>("GET", `/api/reviews/${id}/names`),
  /** At most `limit` callers and callees, or `more.callers`/`more.callees` of that side. */
  neighbours: (id: number, nid: string, limit = 20, more: { callers?: number; callees?: number } = {}) =>
    call<Neighbours>("GET", `/api/reviews/${id}/nodes/${encodeURIComponent(nid)}/neighbours?${new URLSearchParams({
      limit: String(limit), ...Object.fromEntries(Object.entries(more).map(([k, v]) => [k, String(v)])) })}`),
  findings: (id: number) => call<Finding[]>("GET", `/api/reviews/${id}/findings`).then((fs) => quietFindings(fs, showSinks())),
  setFindingState: (id: number, fid: string, state: Finding["state"]) =>
    call("PATCH", `/api/reviews/${id}/findings/${fid}`, { state }),
  files: (id: number) => call<ChangedFile[]>("GET", `/api/reviews/${id}/files`),
  /** A changed file's text before and after, each CL's, and who wrote each line of a file several CLs edit. */
  file: (id: number, path: string) => call<FileChange>("GET", `/api/reviews/${id}/file?${new URLSearchParams({ path })}`),
  /** The same, with every function of it. */
  fileFunctions: (id: number, path: string) => call<FileChange>("GET", `/api/reviews/${id}/file?${new URLSearchParams({ path, functions: "true" })}`),
  comments: (id: number, as: As = null) => call<Comment[]>("GET", `/api/reviews/${id}/comments${seenAs(as)}`),
  share: (id: number) => call<{ shared_at: string }>("POST", `/api/reviews/${id}/share`),
  addComment: (id: number, body: string, anchor_kind: AnchorKind, anchor: Record<string, unknown>, parent_id?: number) =>
    call<Comment>("POST", `/api/reviews/${id}/comments`, { body, anchor_kind, anchor, parent_id }),
  patchComment: (cid: number, patch: { body?: string; resolved?: boolean }) => call<Comment>("PATCH", `/api/comments/${cid}`, patch),
  /** `answers`: those the reader has seen, which go with it; one that came since keeps it, and the server says so with a 409. */
  deleteComment: (cid: number, answers: number[]) => call("DELETE", `/api/comments/${cid}${answers.length ? `?answers=${answers.join(",")}` : ""}`),
  swarmRefresh: (id: number, cl: number) => call<SwarmInfo | null>("POST", `/api/reviews/${id}/cls/${cl}/swarm/refresh`),
  swarmCreate: (id: number, cl: number) => call<SwarmInfo>("POST", `/api/reviews/${id}/cls/${cl}/swarm/create`),
  /** What `swarmPost` would send now, and where to. */
  swarmSummary: (id: number, cl: number) => call<SwarmSummary>("GET", `/api/reviews/${id}/cls/${cl}/swarm/summary`),
  /** Sends what `swarmSummary` gave; when that isn't what the server would send now, it answers 409 with a new `SwarmSummary`. */
  swarmPost: (id: number, cl: number, { text, swarm }: SwarmSummary, confirm_repeat: boolean) =>
    call<{ comment_id: string }>("POST", `/api/reviews/${id}/cls/${cl}/swarm/post`, { text, swarm, confirm_repeat }),
  ai: (id: number) => call<AiView>("GET", `/api/reviews/${id}/ai`),
  aiCalls: (id: number) => call<AiCall[]>("GET", `/api/reviews/${id}/ai/calls`),
  explain: (id: number, kind: AiKind, target: string) => call<AiJob>("POST", `/api/reviews/${id}/explain`, { kind, target }),
  /** The design overview's AI menu (spec 2026-11-02 §10, §11): write one part again as an AI job — `verdict`, `concerns`,
   * `ownership`, `walk:W1`, `gate:G1` — with the reader's instruction when given. */
  rewriteDesign: (id: number, part: string, instruction = "") =>
    call<AiJob>("POST", `/api/reviews/${id}/design/${encodeURIComponent(part)}/rewrite`, { instruction }),
  /** Pin or unpin one part's words (the review's owner): a pinned part is kept by later runs of the design stage. */
  pinDesign: (id: number, part: string, pinned: boolean) =>
    call<{ pinned: boolean }>("POST", `/api/reviews/${id}/design/${encodeURIComponent(part)}/pin`, { pinned }),
  raiseBudget: (id: number, budget: number) => call<{ budget: number }>("PUT", `/api/reviews/${id}/ai/budget`, { budget }),
  setRounds: (id: number, rounds: number) => call<{ rounds: number }>("PUT", `/api/reviews/${id}/ai/rounds`, { rounds }),
  /** A workspace's shared sinks (spec 2026-10-09 §6; per workspace since spec 2026-10-31 §5): the rules, and its owner's marks for
   * every review of it from the next run. */
  sinks: (wid: number) => call<SinkRules>("GET", `/api/workspaces/${wid}/sinks`),
  markSink: (wid: number, label: string) => call<SinkRules>("PUT", `/api/workspaces/${wid}/sinks/${encodeURIComponent(label)}`),
  unmarkSink: (wid: number, label: string) => call<SinkRules>("DELETE", `/api/workspaces/${wid}/sinks/${encodeURIComponent(label)}`),
};
