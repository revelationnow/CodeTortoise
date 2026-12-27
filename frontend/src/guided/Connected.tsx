import { useRef } from "react";
import AiText from "../components/AiText";
import { rowKey } from "./anchors";
import Code, { Num } from "./Code";
import Fold from "./Fold";
import { BatchLinks, spotId } from "./links";
import Prose from "./Prose";
import { AtPlace } from "./Settle";
import { type Seek, useTalk } from "./talk";
import { colorOf, spell } from "./text";
import type { ChangedCode, ChapterView, CodeRow, Effect, Group, PlaceRow, PlaceSet, Verdict } from "./types";
import { useJoins } from "./useJoins";

export const VERDICT: Record<Verdict, string> = { copes: "Copes", ignores: "Ignores it", side_effect: "Side effect", unclear: "Unclear" };
export const LOST = "Something was left out here because it couldn't be confirmed.";

/** Whether these lines have the one looked for. */
export const hasRow = (s: Seek, path: string, rows: CodeRow[]) => !!s.row && rows.some((r) => rowKey(path, r) === s.row);
const hasPlace = (s: Seek, places: PlaceRow[]) => places.some((p) => (!!s.id && p.at === s.id) || hasRow(s, p.path, p.rows));

/** The changed code, and beside it the code it reaches (§5.3 item 3): joined by lines on a wide screen, by equal numbers on a phone.
 * The places like those shown, and those unlike them, fold below. */
export default function Connected({ ch }: { ch: ChapterView }) {
  const open = ch.groups.filter((g) => !g.title), folded = ch.groups.filter((g) => g.title);
  const { view } = useTalk(), first = view.chapters.find((c) => c.numbers > 0)?.n;        // what the numbers mean is said once
  if (!ch.groups.length) return null;
  return (
    <section aria-labelledby={`gd-code-${ch.n}`}>
      <h3 id={`gd-code-${ch.n}`}>Follow the change to the code it reaches</h3>
      {ch.n === first && <p className="gd-hint">The same number marks a change and the code that meets it.</p>}
      {open.map((g, i) => <Pair key={i} group={g} ch={ch} />)}
      {folded.map((g, i) => (
        <Fold key={i} summary={<span><Prose text={g.title} /></span>} has={(s) => g.code.some((c) => hasRow(s, c.path, c.rows)) || g.sets.some((p) => hasPlace(s, p.places))}><Pair group={g} ch={ch} /></Fold>
      ))}
    </section>
  );
}

function Pair({ group: { code, sets }, ch }: { group: Group; ch: ChapterView }) {
  const box = useRef<HTMLDivElement>(null), { joins, still } = useJoins(box), many = ch.changelists.length > 1;
  const under = !code.length || sets.some((s) => s.folded);          // nothing was said of the places: they fold under the code (R20)
  const here = new Set(code.flatMap((c) => [...c.rows.flatMap((r) => r.marks.map((m) => m.n)), ...c.missing.map((e) => e.n)]));
  return (
    <div className={`gd-pair${under ? " alone" : ""}${still ? " still" : ""}`} ref={box}>
      {joins.length > 0 && (
        <svg aria-hidden>
          {joins.map((j) => <g key={j.path} className={colorOf(j.n)}><path className="to" d={j.path} /><path className="head" d={j.head} /></g>)}
        </svg>
      )}
      {code.length > 0 && <div className="gd-left">{code.map((c, i) => <Changed key={i} code={c} many={many} />)}</div>}
      <div className="gd-right">{sets.map((s, i) => <Places key={i} set={s} here={here} ch={ch} />)}</div>
    </div>
  );
}

/** The batch's own code. `many`: the batch has several changelists, so each piece of code names its own. */
function Changed({ code: c, many }: { code: ChangedCode; many: boolean }) {
  if (!c.rows.length)
    return (
      <div className="gd-snip">
        <header><h4>What changed</h4></header>
        <div className="gd-say">{c.missing.map((e, i) => <p key={i}><Num n={e.n} /><Prose text={e.text} /></p>)}</div>
      </div>
    );
  const about = [c.label && spell(c.path), many && c.cls.length && `CL ${c.cls.join(", ")}`, c.side === "before" && "before the change"];
  return (
    <div className="gd-snip">
      <header><h4>{spell(c.label || c.path)}</h4><span>{about.filter(Boolean).join(", ")}</span><Others ns={c.others} /></header>
      <Code path={c.path} rows={c.rows} side={c.side} folds={c.folds} label={`Code of ${c.label || c.path}`} />
    </div>
  );
}

const Others = ({ ns }: { ns: number[] }) => (ns.length ? <span>lines with ~ are changed in <BatchLinks ns={ns} /></span> : null);

function Places({ set: s, here, ch }: { set: PlaceSet; here: ReadonlySet<number>; ch: ChapterView }) {
  const rest = s.places.slice(s.shown), row = (p: PlaceRow, i: number) => <Place key={i} place={p} here={here} ch={ch} />;
  const met = <Meets set={s} here={here} />;
  return (
    <>
      {!s.folded && met}
      {s.places.slice(0, s.shown).map(row)}
      {rest.length > 0 && (
        <Fold summary={s.folded || `${rest.length} more like this`} has={(x) => hasPlace(x, rest)}><div className="gd-right">{s.folded && met}{rest.map(row)}</div></Fold>
      )}
    </>
  );
}

/** What the places of a set meet, all of them. */
function Meets({ set: s, here }: { set: PlaceSet; here: ReadonlySet<number> }) {
  return (
    <>
      {(s.meets.length > 0 || s.ruled_out.length > 0) && (
        <div className={`gd-meets${!s.ruled_out.length && !s.meets_more && s.meets.every((e) => e.n && here.has(e.n)) ? " beside" : ""}`}>
          <Effects some={s.meets} more={s.meets_more} what="From" />
          <Effects some={s.ruled_out} more={s.ruled_out_more} what="What it passes rules out" />
        </div>
      )}
    </>
  );
}

function Effects({ some, more, what }: { some: Effect[]; more: number; what: string }) {
  return (
    <>
      {some.map((e, i) => <p key={i}>{what} <Num n={e.n} /><Prose text={e.text} /></p>)}
      {more > 0 && <p>and {more} more</p>}
    </>
  );
}

/** Code a change reaches, with what a model says happens there. `here`: the numbers that stand in the code beside it; what comes
 * from anywhere else is told, and on a phone, where that code may be far above, all of it. */
function Place({ place: p, here, ch }: { place: PlaceRow; here: ReadonlySet<number>; ch: ChapterView }) {
  const known = !!p.path;
  const state = p.changed ? "also changed" : p.others.length ? "" : "unchanged";         // lines round it are another batch's
  return (
    <article className="gd-snip" id={p.at ? spotId(ch.n, p.at) : undefined}>
      <header>
        <h4 tabIndex={p.at ? -1 : undefined}>{spell(p.label)}</h4>
        {known && <span>{[p.label !== p.path && spell(p.path), state, spell(p.how)].filter(Boolean).join(", ")}</span>}
        {p.via && <span>gets it through <code>{spell(p.via)}</code></span>}
        <Others ns={p.others} />
      </header>
      {p.effect && (
        <p className={`gd-from${p.effect.n && here.has(p.effect.n) ? " beside" : ""}`}>From <Num n={p.effect.n} /><Prose text={p.effect.text} /></p>
      )}
      {p.rows.length > 0 && <Code path={p.path} rows={p.rows} folds={p.folds} label={`Code of ${p.label}`} />}
      {p.missing && <p className="gd-from">{p.numbers.map((n) => <Num key={n} n={n} />)}<Prose text={p.missing} /></p>}
      {p.verdict && (
        <div className="gd-say">
          <AiText><b className={p.verdict}>{VERDICT[p.verdict]}.</b> <Prose text={p.text} /></AiText>
          {p.cut && <p className="muted">{LOST}</p>}
          <AtPlace ch={ch} place={p} />
        </div>
      )}
    </article>
  );
}

/** Places that belong to no snippet above. */
export function LoosePlaces({ ch }: { ch: ChapterView }) {
  return <div className="gd-pair alone"><div className="gd-right">{ch.loose.map((s, i) => <Places key={i} set={s} here={new Set()} ch={ch} />)}</div></div>;
}
