import AllChanges, { Files } from "./AllChanges";
import { Body } from "./Chapter";
import { LoosePlaces } from "./Connected";
import Fold from "./Fold";
import Prose from "./Prose";
import { count } from "./text";
import type { ChapterView, ReadView } from "./types";

/** What no chapter shows: nothing of a read goes missing without a word. Normally there is none. */
export default function Rest({ view: v }: { view: ReadView }) {
  const some = v.stray.length > 0 || v.unlisted.length > 0 || v.chapters.some((c) => c.loose.length || c.gone);
  return (
    <>
      {some && (
        <section className="gd-chap" aria-labelledby="gd-rest">
          <h2 id="gd-rest">Not shown above</h2>
          {v.chapters.map((c) => <Missing key={c.n} ch={c} />)}
          {v.stray.length > 0 && <><h3>Changed lines of no batch</h3><Files files={v.stray} /></>}
          {v.unlisted.map((c, i) => <div key={i}><h3>An explanation of a batch that isn't listed</h3><Body ch={{ ...c, n: -1 - i }} />{c.changes.length > 0 && <AllChanges ch={c} />}<Missing ch={c} /></div>)}
        </section>
      )}
      {v.notes.length > 0 && (
        <Fold className="gd-notes" summary={`${count(v.notes.length, "note")} on how this was made`}>
          <ul className="gd-rows">{v.notes.map((t, i) => <li key={i}><Prose text={t} /></li>)}</ul>
        </Fold>
      )}
    </>
  );
}

function Missing({ ch }: { ch: ChapterView }) {
  const whose = ch.n ? `batch ${ch.n}` : "this explanation";
  return (
    <>
      {ch.loose.length > 0 && <><h3>Places of {whose} that it doesn't show</h3><LoosePlaces sets={ch.loose} /></>}
      {ch.gone > 0 && <p>{count(ch.gone, "place")} named for {whose}, but not described.</p>}
    </>
  );
}
