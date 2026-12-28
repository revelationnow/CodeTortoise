import AiText, { AiName } from "../components/AiText";
import Markdown from "../components/Markdown";
import Again, { useAct } from "./Again";
import AllChanges from "./AllChanges";
import Foot from "./Foot";
import Connected, { LOST } from "./Connected";
import Fold from "./Fold";
import { BatchLinks } from "./links";
import OpenEnds from "./OpenEnds";
import Prose from "./Prose";
import { ChapterContext } from "./talk";
import { clName, count, firstLines, spell } from "./text";
import type { ChapterView, ClRow, TopicRow } from "./types";
import Why, { NoReason } from "./Why";

/** One batch explained (§5.3). Its address is /r/{id}/b/{n}. */
export default function Chapter({ ch }: { ch: ChapterView }) {
  return (
    <ChapterContext.Provider value={ch}><section className="gd-chap" id={`batch-${ch.n}`} aria-labelledby={`batch-${ch.n}-title`}>
      <h2 id={`batch-${ch.n}-title`} tabIndex={-1}>{ch.n}. <AiName ai={ch.ai}><Prose text={ch.title} /></AiName></h2>
      <Authors ch={ch} />
      <Body ch={ch} />
      <AllChanges ch={ch} />
      <Foot ch={ch} />
    </section></ChapterContext.Provider>
  );
}

/** What a chapter says, in its order. */
export function Body({ ch }: { ch: ChapterView }) {
  const given = ch.why.reasons.length > 0;                 // else that there is none comes after what changed (R18)
  return <>{given && <Why ch={ch} />}<Told ch={ch} />{!given && <NoReason ch={ch} />}<Connected ch={ch} /><OpenEnds ch={ch} /></>;
}

/** The changelists and files, with the author's own words. */
function Authors({ ch }: { ch: ChapterView }) {
  const { changelists: cls, files } = ch, where = files.length === 1 ? spell(files[0]) : files.length ? count(files.length, "file") : "";
  return (
    <div className="gd-by">
      {(cls.length !== 1 || !cls[0].author_text) && <p>{[cls.length > 1 ? count(cls.length, "changelist") : cls[0] && clName(cls[0]), where].filter(Boolean).join(" · ")}</p>}
      {cls.map((c) => <Words key={c.cl} cl={c} where={cls.length === 1 ? where : ""} />)}
    </div>
  );
}

function Words({ cl: c, where }: { cl: ClRow; where: string }) {
  const { text, more } = firstLines(c.author_text);
  if (!text && !c.elsewhere.length) return null;
  return (
    <>
      <p>
        {text && <>{clName(c)}{where && ` · ${where}`} · the author wrote: “{text}”</>}
        {!text && where === "" && clName(c)}
        {c.elsewhere.length > 0 && <> · the rest is in <BatchLinks ns={c.elsewhere} /></>}
      </p>
      {more && <Fold summary="All the author wrote"><Markdown className="ws-desc" text={spell(c.author_text.replace(/\r\n?/g, "\n"))} /></Fold>}
    </>
  );
}

function Topic({ name, topic: t, lost }: { name: string; topic: TopicRow | null; lost: boolean }) {
  return (
    <>
      {t && <AiText><b>{name}: <Prose text={t.title} /></b><br /><Prose text={`${t.what} ${t.hit}`.trimEnd()} /></AiText>}
      {lost && <p className="muted">{!t && <b>{name}. </b>}{LOST}</p>}
    </>
  );
}

/** The issue and the solution, and what they were written without. */
function Told({ ch }: { ch: ChapterView }) {
  const act = useAct();
  return (
    <div className="gd-told">
      <Topic name={ch.first} topic={ch.issue} lost={ch.lost.includes("issue")} />
      <Topic name="The solution" topic={ch.solution} lost={ch.lost.includes("solution")} />
      {ch.source === "none" && <div className="gd-none"><p><b>This batch has no explanation.</b>{ch.changes.length > 0 && " All its changes are below."}</p><Again act={act} /></div>}
      {ch.rewritten.map((t, i) => <p key={i}><Prose text={t} /></p>)}
      {ch.left_out.length > 0 && (
        <Fold summary="What the AI wasn't shown when it wrote this"><ul className="gd-rows">{ch.left_out.map((t, i) => <li key={i}><Prose text={t} /></li>)}</ul></Fold>
      )}
    </div>
  );
}
