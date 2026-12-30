import { useContext, useEffect, useRef, useState } from "react";
import AiText from "../components/AiText";
import Prose from "../guided/Prose";
import { spell } from "../guided/text";
import { textMeanwhile } from "../api";
import { DraftsContext } from "../lib/drafts";
import Press from "../lib/Press";
import { asNow, type Edit, fieldOf, leftSaid, MOST_TEXT, MOST_TITLE, packed, sameWords, sizeOf, unpacked } from "./edits";
import type { TextNow, TopicView } from "./types";
import { useOnce, useWhile } from "./useOnce";
import type { OwnText } from "./useScenes";

/** The box in which the creator corrects a text by hand, in the place of that text. What they write is kept under `draft` until it is saved. Another text that
 * comes meanwhile stands above it, and is replaced only when they have pressed something since they could see it. `focus`: they have just opened it. */
export default function EditText({ draft, own, topic: t, focus, onDone }: { draft: string; own: OwnText; topic: TopicView; focus: boolean; onDone: (byKeys: boolean) => void }) {
  const drafts = useContext(DraftsContext)!, once = useOnce(draft), { busy, refused, run, clear } = once, title = useRef<HTMLInputElement>(null), text = useRef<HTMLTextAreaElement>(null);
  const [first] = useState<Edit>(() => ({ base: t.tag, from: t.tag, title: t.title, text: fieldOf(t) })), [start, setStart] = useState(asNow(t));
  const e = unpacked(drafts.text(draft)) ?? { ...first, base: start.tag, from: start.tag };
  const [told, setTold] = useState<TextNow | null>(null), came = own.there?.tag ?? t.tag, last = useRef(came);
  useEffect(() => { if (last.current !== came) { last.current = came; setTold(null); } }, [came]);            // the page knows more by now than the refusal said
  const now = told ?? asNow(own.there ?? t), other = now.tag !== e.base && !sameWords(e, now);
  useWhile(once, String(own.comes), null);                 // the review was run again, or is through with it
  useEffect(() => { if (focus) title.current!.focus({ preventScroll: true }); }, []);      // eslint-disable-line react-hooks/exhaustive-deps
  const keep = (next: Edit) => { if (next.from === start.tag && sameWords(next, start) && next.title === start.title && next.text === fieldOf(start)) drafts.drop(draft); else drafts.write(draft, packed(next)); };
  const mine = () => { clear(); setStart(now); if (own.there) setTold(null); drafts.write(draft, packed({ ...e, base: now.tag, from: now.tag })); own.update(); title.current!.focus({ preventScroll: true }); };
  const sizes = [sizeOf(e.title), sizeOf(e.text)], can = sizes.every((n) => n > 0) && sizes[0] <= MOST_TITLE && sizes[1] <= MOST_TEXT;
  const save = (byKeys: boolean) => {
    if (!can || busy) return;
    if (!other && sameWords(e, now)) { drafts.drop(draft); onDone(byKeys); return; }
    const sent = packed(e);
    if (drafts.text(draft) === undefined) drafts.write(draft, sent);
    void run(() => own.edit(e.title, e.text, e.from).catch((x: unknown) => {
      const there = textMeanwhile(x);
      if (there) { setTold(there); drafts.write(draft, packed({ ...e, from: there.tag })); }
      throw x;
    }), "It could not be saved. Try again.").then((landed) => { if (landed) { drafts.landed(draft, sent); onDone(byKeys); } });
  };
  const count = (n: number, most: number) => { const said = leftSaid(n, most); return said && <small className={n > most ? "error" : undefined} role={n > most ? "status" : undefined}>{said}</small>; };
  return (
    <form className="sl-words sl-edit" onSubmit={(x) => { x.preventDefault(); }}>
      {other && (
        <div className="sl-other" role="status">
          <p className="muted">Another text stands here now{now.by && `, edited by ${spell(now.by)}`}:</p>
          <AiText as="div" ai={!now.by}><p><b><Prose text={now.title} /></b></p><p><Prose text={now.what} /></p>{now.hit && <p><Prose text={now.hit} /></p>}</AiText>
          <Press what="mine" className="sl-btn" disabled={busy} onClick={mine}>Go on with mine</Press>
        </div>)}
      <label><span>Title</span><input ref={title} type="text" value={e.title} readOnly={busy} onChange={(x) => keep({ ...e, title: x.target.value })}
        onKeyDown={(x) => { if (x.key !== "Enter") return; x.preventDefault(); if (x.ctrlKey || x.metaKey) save(true); else text.current!.focus(); }} />{count(sizes[0], MOST_TITLE)}</label>
      <label><span>Text</span><textarea ref={text} rows={7} value={e.text} readOnly={busy} data-draft={draft} onChange={(x) => keep({ ...e, text: x.target.value })}
        onKeyDown={(x) => { if (x.key === "Enter" && (x.ctrlKey || x.metaKey)) { x.preventDefault(); save(true); } }} />{count(sizes[1], MOST_TEXT)}</label>
      {refused ? <small className="error" role="alert">{refused}</small> : own.shared && <small>Reviewers read it as soon as you save.</small>}
      <div className="sl-acts">
        <Press what="send" className="sl-btn first" disabled={busy || !can} onClick={(x) => save(x.detail === 0)}>Save</Press>
        <Press what={`none ${draft}`} className="sl-btn" disabled={busy} onClick={(x) => { drafts.drop(draft); if (now.tag !== t.tag) own.update(); onDone(x.detail === 0); }}>Cancel</Press>
      </div>
    </form>
  );
}
