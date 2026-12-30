import { Fragment, type KeyboardEvent, useContext, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { api, type AnchorKind, ApiError, type Comment, refusal } from "../api";
import { useViewer } from "../viewer";
import { useAi } from "../lib/ai";
import { aiAvailability } from "../lib/aiState";
import { type Box, DraftsContext, hereKey, useDraft } from "../lib/drafts";
import { minuteOf } from "../lib/day";
import { deletedHere, writingOn } from "../lib/deleted";
import { commentsCame } from "../lib/listed";
import Press from "../lib/Press";
import { reveal } from "../lib/reveal";
import { focusComment, folding, leaving, undoable } from "../lib/undo";
import { count, spell } from "../guided/text";
import { insertMention, mentionOptions, mentionQuery, mentionsAi, TORTOISE } from "../lib/mention";
import Logo from "./Logo";
import AiText from "./AiText";

export function anchorMatches(c: Comment, kind: AnchorKind, anchor: Record<string, unknown>): boolean {
  return c.anchor_kind === kind && Object.entries(anchor).every(([k, v]) => c.anchor[k] === v);
}

/** The answers in the thread that `root` begins, and those to them, as they came. */
export function answersTo(root: Comment, comments: Comment[]): Comment[] {
  const ids = new Set([root.id]);
  return comments.filter((c) => c.parent_id !== null && ids.has(c.parent_id) && ids.add(c.id));
}

/** Fetches the comments again after an action; a promise that rejects says the list did not come back. */
type Reload = () => void | Promise<unknown>;

interface Props {
  reviewId: number;
  comments: Comment[];
  kind: AnchorKind;
  anchor: Record<string, unknown>;
  onChange: Reload;
  compact?: boolean;
  /** Which root comments belong here (default: same kind and anchor fields). */
  match?: (c: Comment) => boolean;
  autoFocus?: boolean;
  /** What the compact view's button says. */
  add?: string;
  /** What stands above a thread; nothing: nothing does. */
  about?: (root: Comment) => string | null;
}

const none = () => () => { /* nothing to hear of */ };

/** What a refused action says, under the thread or composer it came from: the server's own words, else the action's sentence.
 * The next action clears it, so a success after a failure leaves nothing behind. An action the server took whose list then will not
 * reload is not a refused one: it says it is done and the list is not, in the same place, until something else has loaded it. `draft`: whose words are sent; why they were
 * refused is kept with them, for the box may be away by then. */
function useFailure(reload: Reload, draft?: string) {
  const drafts = useContext(DraftsContext), kept = draft === undefined ? null : drafts;
  const [own, setOwn] = useState<{ said: string; at?: number } | null>(null), stands = useSyncExternalStore(commentsCame.subscribe, () => own !== null && (own.at ?? commentsCame.times()) === commentsCame.times());
  const setSaid = (said: string) => setOwn({ said }), why = useSyncExternalStore(kept?.subscribe ?? none, () => (kept ? kept.refused(draft!) : null));
  const clear = () => { setOwn(null); if (kept?.refused(draft!)) kept.refuse(draft!, null); };
  /** Runs `act`, the server call alone; settles to whether it landed (never rejects). When it did, the list reloads in the background:
   * the draft does not wait for that, and that failing says nothing against `act`. */
  const run = (act: () => Promise<unknown>, failed: string): Promise<boolean> => {
    clear();
    return act().then(() => {
      const at = commentsCame.times();
      Promise.resolve().then(reload).catch(() => setOwn({ said: "Done, but the comments could not be reloaded.", at }));
      return true;
    }, (e) => { const said = refusal(e, failed); if (kept) kept.refuse(draft!, said); else setSaid(said); return false; });
  };
  return { said: stands ? own!.said : why, run, clear };
}

/** A refusal's words; a role of alert, so a screen reader hears them where focus did not go. */
function Failure({ said }: { said: string | null }) {
  return said ? <div className="cm-err" role="alert">{said}</div> : null;
}

/** All threads for one anchor plus a composer. A comment, reply, Resolve, Reopen, delete or edit the server refuses says so beside
 * the thread or composer it came from, and a draft stays in its box. One it took, whose list will not reload, says that instead,
 * and the draft goes. */
export default function Comments({ reviewId, comments, kind, anchor, onChange, compact, match, autoFocus, add = "+ comment", about }: Props) {
  const roots = comments.filter((c) => c.parent_id === null && (match ? match(c) : anchorMatches(c, kind, anchor)));
  const drafts = useContext(DraftsContext), draft = drafts ? hereKey(kind, anchor) : undefined;       // kept, on a page that keeps them
  const [open, setOpen] = useState(!compact || drafts?.text(draft!) !== undefined);
  const post = useFailure(onChange, draft);
  /** The button that sent it is off now, so what it had goes on to the comment, unless the reader went on. */
  const send = async (body: string) => {
    let id = 0;
    const sent = await post.run(() => api.addComment(reviewId, body, kind, anchor).then((c) => { id = c.id; }), "The comment could not be posted.");
    if (sent) focusComment(id, 300);
    return sent;
  };
  if (!open && roots.length === 0)                  // a thread that arrives later (an Ask…) shows without a click
    return <button className="link small" onClick={() => setOpen(true)}>{add}</button>;
  return (
    <div className="comments" onFocus={() => setOpen(true)}>
      {roots.map((root) => (
        <Fragment key={root.id}>
          {about?.(root) && <p className="cm-about">{about(root)}</p>}
          <Thread root={root} replies={answersTo(root, comments)} reviewId={reviewId} onChange={onChange} />
        </Fragment>
      ))}
      <Composer draft={draft} onSubmit={send}
                autoFocus={autoFocus} placeholder={roots.length ? "Start another discussion…" : "Leave a comment…"} />
      <Failure said={post.said} />
    </div>
  );
}

/** One box for a new comment, whose words are kept as a draft (lib/drafts.ts). Sent, it goes (`onClose`) once the list with the comment
 * is in; Cancel takes it away, and is called Discard once the reader wrote in it (`own`). A
 * question to the AI is one that mentions it, which the reader needn't write; `about`: what it asks about; `onTurn` makes a question of
 * a comment, and takes that back. `onSent`: what the server made of it, before the list has it. */
export function NewComment({ reviewId, box: b, onChange, onClose, own, autoFocus, about, onTurn, onSent }:
  { reviewId: number; box: Box; onChange: Reload; onClose: () => void; own: () => boolean; autoFocus?: boolean; about?: string; onTurn?: (asks: boolean) => void; onSent?: (c: Comment) => void }) {
  const post = useFailure(() => Promise.resolve(onChange()).then(onClose), b.key);
  return (
    <div className="comments">
      <Composer draft={b.key} start={b.start} autoFocus={autoFocus} placeholder={b.asks ? `Ask about ${about ?? "this"}` : "Leave a comment…"} onCancel={onClose} own={own} send={b.asks ? "Ask" : undefined}
                turn={onTurn && { name: b.asks ? "Comment instead" : "Ask AI", go: () => onTurn(!b.asks) }}
                onSubmit={(body) => post.run(() => api.addComment(reviewId, b.asks && !mentionsAi(body) ? `@${TORTOISE} ${body}` : body, b.kind, b.anchor).then(onSent),
                                             b.asks ? "The question could not be posted." : "The comment could not be posted.")} />
      <Failure said={post.said} />
    </div>
  );
}

const SHORT = 140;
/** The start of a comment, on one line. */
export const startOf = (body: string) => { const t = spell(body.replace(/\s+/g, " ").trim()); return t.length > SHORT ? `${t.slice(0, SHORT - 1)}…` : t; };

/** One thread, with Reply and Resolve: also for a list of threads with no place to start another. One that was resolved is a line until it is
 * opened, unless it was `asked` for; the one the reader resolves stays as it is, with Reopen. */
export function Thread({ root, replies, reviewId, onChange, asked = false, onSent }:
  { root: Comment; replies: Comment[]; reviewId: number; onChange: Reload; asked?: boolean; onSent?: (c: Comment) => void }) {
  const drafts = useContext(DraftsContext), draft = `reply:${root.id}`, link = useRef<HTMLButtonElement>(null), back = useRef(false), box = useRef<HTMLDivElement>(null);
  const act = useFailure(onChange), post = useFailure(onChange, draft);          // Resolve or Reopen that was refused, and a reply
  const [writes, setWrites] = useState(() => drafts?.text(draft) !== undefined), [pressed, setPressed] = useState(false);
  const [was, setWas] = useState(root.resolved), folds = was || folding.has(root.id), [set, setOpen] = useState<boolean | null>(() => (asked || writes ? true : null)), open = set ?? !folds;
  useEffect(() => { if (asked) setOpen(true); }, [asked]);
  useEffect(() => (writes ? writingOn(root.id) : undefined), [writes, root.id]);
  useEffect(() => {
    if (!root.resolved) { if (!folding.has(root.id)) setWas(false); }
    else if (folding.delete(root.id)) setWas(true);
  }, [root.id, root.resolved]);
  useEffect(() => { if (!writes && back.current) { back.current = false; link.current?.focus({ preventScroll: true }); } }, [writes]);
  const shut = () => { const at = document.activeElement; back.current = !at || at === document.body || !!box.current?.contains(at); setWrites(false); setPressed(false); };
  const reply = (body: string) => {
    act.clear();
    return post.run(() => (root.deleted ? api.addComment(reviewId, body, root.anchor_kind, root.undo ?? root.anchor) : api.addComment(reviewId, body, root.anchor_kind, root.anchor, root.id)).then(onSent),
                    root.deleted ? "The comment could not be posted." : "The reply could not be posted.")
      .then((sent) => { if (sent) shut(); return sent; });
  };
  /** Given up. With it goes a comment that stood there for its sake, and the focus goes on. */
  const drop = () => { const leave = root.deleted ? leaving(box.current!.querySelector(".comment")!) : null; post.clear(); drafts?.drop(draft); shut(); if (leave) void Promise.resolve(onChange()).then(() => leave()?.(), () => { /* it goes with the next */ }); };
  const settle = () => { folding.delete(root.id); post.clear(); act.run(() => api.patchComment(root.id, { resolved: !root.resolved }), `The comment could not be ${root.resolved ? "reopened" : "resolved"}.`); };
  const line = root.resolved && folds, closed = root.anchor_kind === "hidden";
  return (
    <div ref={box} className={`thread ${root.resolved ? "resolved" : ""}${line && !open ? " folded" : ""}`} data-root={root.id}>
      {line && <button type="button" className="cm-fold" aria-expanded={open} onClick={() => setOpen(!open)}><span aria-hidden>{open ? "▾" : "▸"}</span> Resolved: {root.author}, {startOf(root.body)}</button>}
      {(!line || open) && <>
        {[root, ...replies].map((c) => <CommentView key={c.id} c={c} reviewId={reviewId} answers={c === root ? replies.filter((r) => !r.deleted).map((r) => r.id) : NO_ANSWERS} onChange={onChange}
                                                        written={c === root && writes} under={c === root || root.deleted ? null : root.id} onSent={onSent} />)}
        {closed ? <p className="muted small">{CLOSED}</p> : <div className="thread-actions">
          {writes ? <Composer small placeholder="Reply…" draft={draft} autoFocus={pressed} onCancel={drop} own={() => !!root.deleted || !!drafts?.text(draft)?.trim()}
                              send={root.deleted ? ITS_OWN : undefined} onSubmit={reply} />
            : !root.deleted && <button type="button" ref={link} className="link small" onClick={() => { setPressed(true); setWrites(true); }}>Reply</button>}
          {!root.deleted && <Press what={root.resolved ? "reopen" : "resolve"} className="link small" onClick={settle}>
            {root.resolved ? "Reopen" : "Resolve"}
          </Press>}
        </div>}
      </>}
      <Failure said={act.said ?? post.said} />
    </div>
  );
}

/** Under a discussion from before findings were the creator's, for a reviewer: the server takes no answer to it, nor lets them settle it. */
const CLOSED = "This discussion is closed, since only the creator sees what it is on.";
const NO_ANSWERS: number[] = [];
/** What sends words whose comment was deleted. */
const ITS_OWN = "Post as a new comment";
/** Ctrl or Cmd with Enter, which sends. */
const sends = (e: KeyboardEvent) => e.key === "Enter" && (e.ctrlKey || e.metaKey);

/** `answers`: those that go with it when it is deleted; `written`: an answer to it is being written; `under`: the thread that it stands in, null: it
 * begins one, or that is deleted too. */
function CommentView({ c, reviewId, answers, onChange, written, under, onSent }:
  { c: Comment; reviewId: number; answers: number[]; onChange: Reload; written: boolean; under: number | null; onSent?: (c: Comment) => void }) {
  const me = useViewer();
  const usage = useAi();
  const drafts = useContext(DraftsContext), draft = `edit:${c.id}`;
  const act = useFailure(onChange), kept = useFailure(onChange, draft);          // a delete that was refused, and an edit
  const [editing, setEditing] = useState(() => drafts?.text(draft) !== undefined), [asks, setAsks] = useState(false);
  const [body, setBody] = useDraft(draft, c.body);
  const view = useRef<HTMLDivElement>(null), box = useRef<HTMLDivElement>(null), edit = useRef<HTMLButtonElement>(null), del = useRef<HTMLButtonElement>(null), pressed = useRef(false);
  const shut = () => { pressed.current = true; setEditing(false); drafts?.drop(draft); };
  useEffect(() => (editing ? writingOn(c.id) : undefined), [editing, c.id]);
  useLayoutEffect(() => {                            // the reader pressed it: the box is in sight, to be written on; shut again, they are where they were
    if (!pressed.current) return;
    pressed.current = false;
    if (!editing) { (edit.current ?? del.current)?.focus({ preventScroll: true }); return; }
    const el = box.current!.querySelector("textarea")!;
    el.focus({ preventScroll: true });
    el.setSelectionRange(el.value.length, el.value.length);
    reveal(box.current!);
  }, [editing]);
  const ai = c.author === TORTOISE;
  const mine = me?.user === c.author && !ai;
  const stays = c.kept || c.anchor_kind === "hidden";                            // the server takes no other words for it
  const meta = c.ai_meta;
  const save = () => {
    if (!body.trim()) return;
    act.clear();
    if (c.deleted) kept.run(() => api.addComment(reviewId, body, c.anchor_kind, c.undo ?? c.anchor, under ?? undefined).then((made) => { shut(); onSent?.(made); }), "The comment could not be posted.");
    else kept.run(() => api.patchComment(c.id, { body }).then(shut), "The edit could not be saved.");
  };
  const cancel = () => { const leave = c.deleted ? leaving(view.current!) : null; kept.clear(); shut(); if (leave) void Promise.resolve(onChange()).then(() => leave()?.(), () => { /* it goes with the next */ }); };
  /** Settles to whether it is gone. An answer that came since keeps it: that is shown, and the question asked again. */
  const remove = async (): Promise<boolean> => {
    setAsks(false);
    kept.clear();
    let late = false;
    const gone = await act.run(() => api.deleteComment(c.id, answers).then(() => deletedHere([c.id, ...answers]), (e) => { late = e instanceof ApiError && e.status === 409; throw e; }), "The comment could not be deleted.");
    if (gone && editing) { setEditing(false); drafts?.drop(draft); }
    if (late) await Promise.resolve().then(onChange).then(() => setAsks(true), () => { /* it says why nothing was deleted */ });
    return gone;
  };
  // what others wrote, the AI answers or a closed discussion holds can't be brought back: it asks
  const question = answers.length || !mine ? `Delete ${mine ? "this" : `${c.author}'s comment`}${answers.length ? ` and ${count(answers.length, "answer")}` : ""}?`
    : mentionsAi(c.body) ? "Delete this question to the AI?" : c.anchor_kind === "hidden" ? "Delete this comment?" : "";
  const onDelete = () => {
    if (question) { setAsks(true); return; }
    const leave = leaving(view.current!);
    remove().then((gone) => {
      if (gone) undoable.offer({ text: "Comment deleted.", failed: "The comment could not be brought back.", focus: leave() !== null, ...bringBack(c, reviewId, onChange) });
    });
  };
  /** Asked for, it goes with no way back, and the focus goes on from where it was. */
  const removeAsked = () => { const leave = leaving(view.current!); remove().then((gone) => { if (gone) leave()?.(); }); };
  const keep = () => { setAsks(false); act.clear(); del.current?.focus({ preventScroll: true }); };
  return (
    <div ref={view} tabIndex={-1} className={`comment${ai ? " ai" : ""}${meta?.pending ? " pending" : ""}`} data-c={c.id}>
      <div className="comment-head">
        {ai && <Logo size={16} />}
        <strong>{c.author}</strong>
        <span className="muted small">{minuteOf(c.created_at)}{c.edited_at ? " (edited)" : ""}</span>
        {mine && !editing && !stays && !c.deleted && <button className="link small" ref={edit} onClick={() => { pressed.current = true; setEditing(true); }}>edit</button>}
        {(mine || me?.is_owner) && !c.deleted && <button className="link small" ref={del} aria-expanded={question ? asks : undefined} onClick={onDelete}>delete</button>}
      </div>
      {asks && question && <Asks question={question} onDelete={removeAsked} onKeep={keep} />}
      {c.deleted && <p className="cm-deleted" role="status">This comment was deleted.{(written || editing) && " What you wrote is still here."}</p>}
      {editing ? (
        <div className="stack" ref={box}>
          <textarea value={body} data-draft={draft} onChange={(e) => setBody(e.target.value)} rows={3} onKeyDown={(e) => { if (sends(e)) { e.preventDefault(); save(); } }} />
          <div>
            <button disabled={!body.trim()} onClick={save}>{c.deleted ? ITS_OWN : "Save"}</button>
            <button className="link" onClick={cancel}>{c.deleted ? "Discard" : "Cancel"}</button>
          </div>
        </div>
      ) : c.deleted ? null : meta?.pending ? (
        <div className="comment-body muted">thinking…{meta.round ? ` (round ${meta.round} of ${meta.of})` : ""}</div>
      ) : (
        // "I stopped…", "I couldn't answer…": the app wrote those, so they are not marked as the AI's words
        <AiText as="div" ai={ai && !meta?.error} className="comment-body">{c.body}</AiText>
      )}
      {ai && meta && meta.read.length > 0 && <div className="ai-read muted small">read: {meta.read.join(", ")}</div>}
      {ai && me?.is_owner && usage && /review has used its/.test(meta?.error ?? "") && (
        <button className="link small" onClick={() => usage.setUsageOpen(true)}>Raise budget</button>
      )}
      <Failure said={act.said ?? kept.said} />
    </div>
  );
}

/** Makes a deleted comment anew. Each step that landed is behind it: pressed again after one that failed, Undo goes on with the next. */
function bringBack(c: Comment, reviewId: number, reload: Reload): { undo: () => Promise<unknown>; back: () => void } {
  let id: number | null = null, settled = !c.resolved;
  const but = (what: string) => () => { throw new Error(`The comment is back, but ${what}.`); };
  return {
    undo: async () => {
      id ??= (await api.addComment(reviewId, c.body, c.anchor_kind, c.undo ?? c.anchor, c.parent_id ?? undefined)).id;
      if (c.resolved) folding.add(id);
      if (!settled) { await api.patchComment(id, { resolved: true }).catch(but("it could not be resolved")); settled = true; }
      await Promise.resolve().then(reload).catch(but("the comments could not be reloaded"));
    },
    back: () => focusComment(id!),
  };
}

/** Asks before what can't be brought back is deleted, where delete was pressed. */
function Asks({ question, onDelete, onKeep }: { question: string; onDelete: () => void; onKeep: () => void }) {
  const box = useRef<HTMLDivElement>(null), keep = useRef<HTMLButtonElement>(null);
  useEffect(() => { keep.current!.focus({ preventScroll: true }); reveal(box.current!); }, []);
  return (
    <div className="cm-ask" role="group" aria-label={question} ref={box} onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onKeep(); } }}>
      <span>{question}</span> <Press what="delete" onClick={onDelete}>Delete</Press> <button type="button" className="link small" ref={keep} onClick={onKeep}>Keep</button>
    </div>
  );
}

/** `onSubmit` settles to whether the text went: the draft stays in its box when it did not. Until then the box is locked, also where the page
 * draws it anew meanwhile. `turn`: makes something else of what is written. */
function Composer({ onSubmit, placeholder, small, autoFocus, draft, start = "", onCancel, own, send = small ? "Reply" : "Comment", turn }:
  { onSubmit: (body: string) => Promise<boolean>; placeholder: string; small?: boolean; autoFocus?: boolean; draft?: string; start?: string;
    onCancel?: () => void; own?: () => boolean; send?: string; turn?: { name: string; go: () => void } }) {
  const [body, setBody] = useDraft(draft, start);
  const drafts = useContext(DraftsContext), kept = draft === undefined ? null : drafts, [here, setHere] = useState(false);
  const busy = useSyncExternalStore(kept?.subscribe ?? none, () => (kept ? kept.sending(draft!) : here)), setBusy = (on: boolean) => (kept ? kept.send(draft!, on) : setHere(on));
  return (
    <form className={`composer ${small ? "small" : ""}`} onSubmit={(e) => {
      e.preventDefault();
      if (busy || !body.trim()) return;
      setBusy(true);
      onSubmit(body.trim()).then((sent) => { if (sent) setBody(""); }).finally(() => setBusy(false));
    }}>
      <MentionBox draft={draft} rows={small ? 1 : start ? 4 : 2} value={body} placeholder={placeholder} autoFocus={autoFocus} readOnly={busy} onChange={setBody} />
      <button disabled={busy || !body.trim()} title="Ctrl+Enter">{busy ? "Sending…" : send}</button>
      {turn && <button type="button" disabled={busy} onClick={turn.go}>{turn.name}</button>}
      {onCancel && <button type="button" className="link small" disabled={busy} onClick={onCancel}>{own?.() ? "Discard" : "Cancel"}</button>}
    </form>
  );
}

/** A comment textarea with the @ menu (spec 2026-10-03 §6): @tortoise first, then the review's people. */
function MentionBox({ value, onChange, rows, placeholder, autoFocus, readOnly, draft }:
  { readOnly?: boolean; draft?: string; value: string; onChange: (v: string) => void; rows: number; placeholder: string; autoFocus?: boolean }) {
  const ai = useAi();
  const box = useRef<HTMLTextAreaElement>(null);
  const [caret, setCaret] = useState(0);
  const [active, setActive] = useState(0);
  const [closedAt, setClosedAt] = useState<number | null>(null);     // Esc: closed until another @ is typed
  useEffect(() => {                                        // a box that begins with words is written on after them
    const el = box.current;
    if (el && document.activeElement === el) el.setSelectionRange(el.value.length, el.value.length);
  }, []);
  const menu = useRef<HTMLUListElement>(null);
  const q = mentionQuery(value, caret);
  const options = q && q.start !== closedAt ? mentionOptions(q.query, ai?.people ?? [], aiAvailability(ai?.view ?? null)) : [];
  const open = options.length > 0;
  const at = Math.min(active, options.length - 1);
  useLayoutEffect(() => {                                  // over everything, whatever panel the box scrolls in: under it, or above it where there is more room
    const el = menu.current;
    if (!open || !el) return;
    el.showPopover?.();
    const place = () => {
      const b = box.current!.getBoundingClientRect(), high = el.offsetHeight, under = b.bottom + 2;
      el.style.left = `${Math.max(8, Math.min(b.left, window.innerWidth - el.offsetWidth - 8))}px`;
      el.style.top = `${under + high <= window.innerHeight - 8 || b.top < window.innerHeight - b.bottom ? under : Math.max(8, b.top - high - 2)}px`;
    };
    place();
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => { window.removeEventListener("scroll", place, true); window.removeEventListener("resize", place); };
  }, [open, options.length]);
  const pick = (i: number) => {
    const o = options[i];
    if (!q || !o || o.disabled) { setClosedAt(q?.start ?? null); return; }
    const next = insertMention(value, q.start, caret, o.name);
    onChange(next.text);
    setCaret(next.caret);
    window.requestAnimationFrame(() => { box.current?.focus(); box.current?.setSelectionRange(next.caret, next.caret); });
  };
  const track = (el: HTMLTextAreaElement) => setCaret(el.selectionStart ?? el.value.length);
  return (
    <span className="mention-box">
      <textarea ref={box} rows={rows} value={value} placeholder={placeholder} autoFocus={autoFocus} readOnly={readOnly} data-draft={draft}
                aria-autocomplete="list" aria-expanded={open}
                onChange={(e) => {
                  onChange(e.target.value);
                  track(e.target);
                  setActive(0);
                  if (!mentionQuery(e.target.value, e.target.selectionStart ?? e.target.value.length)) setClosedAt(null);
                }}
                onSelect={(e) => track(e.currentTarget)}
                onKeyDown={(e) => {
                  if (sends(e)) { e.preventDefault(); e.currentTarget.form!.requestSubmit(); return; }
                  if (!open) return;
                  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                    e.preventDefault();
                    setActive((at + (e.key === "ArrowDown" ? 1 : -1) + options.length) % options.length);
                  } else if (e.key === "Enter" || e.key === "Tab") {
                    e.preventDefault();
                    pick(at);
                  } else if (e.key === "Escape") {
                    e.preventDefault();
                    e.stopPropagation();
                    setClosedAt(q!.start);
                  }
                }} />
      {open && (
        <ul className="mention-menu" role="listbox" aria-label="Mention" popover="manual" ref={menu}>
          {options.map((o, i) => (
            <li key={o.name} role="option" aria-selected={i === at} aria-disabled={o.disabled}
                className={`${i === at ? "on" : ""}${o.disabled ? " off" : ""}`}
                onMouseDown={(e) => e.preventDefault()} onClick={() => pick(i)}>
              {o.ai ? <Logo size={14} /> : <span className="who">@</span>}
              <b>@{o.name}</b>
              {o.detail && <span className="detail">{o.detail}</span>}
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}
