import { useContext, useRef, useState } from "react";
import { api, meanwhile } from "../api";
import Prose from "../guided/Prose";
import { spell } from "../guided/text";
import { Asked } from "../guided/useGuided";
import { DraftsContext } from "../lib/drafts";
import { focusSoon } from "../lib/undo";
import { useWs } from "../workspace/context";
import { answerHint, answerKey, MOST_ANSWER, TAKE_BACK, takenBack, TAKING } from "./answers";
import { Rare } from "./Rare";
import type { Acted } from "./SceneLine";
import { useActed } from "./SceneLine";
import type { Quote, Slide } from "./types";
import { useOnce } from "./useOnce";
import { ScenesContext } from "./useScenes";
import Words from "./Words";

const whose = (q: Quote) => (!q.by ? `From the description of CL ${q.cl}` : `Written by ${spell(q.by)}, on ${q.about ? "the description of " : ""}CL ${q.cl}`);

/** Why a change was made, word for word: from a description, or what its creator answered, with what they were asked. The review's creator, who looks at
 * what reviewers see, can change an answer here, or take it back, whatever became of the point that asked. */
export default function Answer({ slide: s, quote: q }: { slide: Slide; quote: Quote }) {
  const { data } = useWs(), all = useContext(ScenesContext), asked = useContext(Asked), drafts = useContext(DraftsContext), draft = answerKey(q), once = useOnce(`answer:${draft}`);
  const mine = q.by !== "" && all !== null, box = useRef<HTMLDivElement>(null), acted = useRef<Acted>(null);
  const [open, setOpen] = useState(() => mine && drafts?.text(draft) !== undefined), [pressed, setPressed] = useState(false);
  useActed(box, acted, once.busy, [".sl-others > button"]);
  const taking = mine && once.busy;                         // a quote from the description may be of the same changelist and kind
  const then = async () => { await all!.take({ slide: s.key, topic: "issue" }); await data.loadDetail().catch(() => { /* it is told with the next */ }); asked(); };
  /** It was changed, or taken back, in another window: they get what stands there now, and decide again. */
  const other = async (e: unknown): Promise<never> => { if (meanwhile(e)) await all!.take({ slide: s.key, topic: "issue" }); throw e; };
  const again = q.kind ? { about: q.kind } : { message: q.about };
  const stands = <blockquote>{spell(q.text)}<small role={taking ? "status" : undefined}>{taking ? TAKING : whose(q)}</small></blockquote>;
  const text = <>{q.question && <p className="sl-asked"><Prose text={q.question} /></p>}{stands}</>;
  if (!mine) return text;
  if (open)                                                // what stands there is above what they write, also when it is changed in another window meanwhile
    return (
      <div ref={box}>
        {stands}
        <Words draft={draft} label={q.question || "Your answer"} hint={answerHint(q.question, "")} start={q.text} send="Post the reason" most={MOST_ANSWER} focus={pressed}
          post={(words, arrived) => api.giveReason(data.id, q.cl, { text: words, ...again, was: q.sign }).catch(other).then(() => { arrived(); return then(); })}
          onDone={(sent, byKeys) => { if (!sent) drafts?.drop(draft); acted.current = byKeys ? "line" : "slide"; setOpen(false); }} />
      </div>);
  const act = (what: "change" | "back", byKeys: boolean) => {
    once.clear();
    if (what === "change") { setPressed(true); setOpen(true); return; }
    acted.current = byKeys ? "line" : "slide";
    const at = box.current!, slide = at.closest<HTMLElement>(".sl-slide");
    void once.run(() => takenBack(data, { cl: q.cl, text: q.text, sign: q.sign, which: { kind: q.kind, about: q.about }, again }, then,
      () => [...document.querySelectorAll<HTMLElement>(".sl-answer")].find((e) => e.dataset.answer === draft && e.checkVisibility())?.querySelector<HTMLElement>(".sl-others > button"))
      .catch(other).then(() => focusSoon(() => (at.isConnected ? null : slide))), "It could not be taken back.");
  };
  return (
    <div className="sl-answer" data-answer={draft} ref={box}>
      <div>{text}{once.refused && <p className="error" role="alert">{once.refused}</p>}</div>
      <Rare name="More for this answer" items={[{ what: "change", name: "Change it", off: false }, { what: "back", name: TAKE_BACK, off: false }]} off="" busy={once.busy} onAct={act} />
    </div>
  );
}
