import { memo, type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useDiffMode } from "../board/useDiffMode";
import Code from "../guided/Code";
import Prose from "../guided/Prose";
import { useTalk, useWanted } from "../guided/talk";
import { count, spell } from "../guided/text";
import type { CodeRow } from "../guided/types";
import CallStack from "./CallStack";
import { FileDiff, Guest, type Shelf } from "./FileDiff";
import { type At, sameLine } from "./moment";
import { guestsOf, sceneRows } from "./talked";
import type { LineAt, Reached, Slide, Stack } from "./types";

/** Where in the panel a line that is gone to stands, and where the line that is being read is taken to be. */
const LIT = 0.32, READ = 0.36;
/** Farther than this it jumps there, for nobody can follow so long a way. */
const FAR = 1500;
/** Words that only name the code they stand at, which its header does. */
const ONLY_NAMES = /^\s*`[^`]*`(\s*,\s*`[^`]*`)*\s*$/;

/** What runs at this moment. `stack` null with a line in `lines`: its call path isn't known. */
export interface Now { lines: At[]; stack: Stack | null; ran: boolean; values: { name: string; was: string; value: string }[] }

/** The code of a batch, every file in one scroll. It follows the animation: the line that runs is lit and in sight, with what is said of it and
 * what it changes, and under the code stands how it was reached. `now` null: nothing plays here, and the first line the topic speaks of is lit. */
export default memo(function Change({ slide: s, lines, runs, before, now, full, onFull }:
  { slide: Slide; lines: LineAt[]; runs: At[]; before: boolean; now: Now | null; full: boolean; onFull: (on: boolean) => void }) {
  const [mode, setMode] = useDiffMode(), phone = usePhone(), split = mode === "split" && !phone;
  const [shut, setShut] = useState<ReadonlySet<string>>(() => new Set()), [names, setNames] = useState<Record<string, string>>({});
  const [picked, setPicked] = useState<{ at: At; now: Now | null } | null>(null);          // a call that was clicked, until something else runs
  const box = useRef<HTMLDivElement>(null), shelves = useRef(new Map<string, Shelf>()), pinned = useRef(true);
  const { load } = useTalk();

  const lit = useMemo(() => {
    if (picked && picked.now === now) return [picked.at];
    if (now?.lines.length) return now.lines;
    return now?.ran ? [] : lines.slice(0, 1);
  }, [picked, now, lines]);
  const keep = useMemo(() => [...runs, ...lines], [runs, lines]);
  const guests = useMemo(() => guestsOf(s).map((path) => ({ path, rows: sceneRows(s, path) })), [s]);
  useEffect(() => { if (picked) load(picked.at.path); }, [picked, load]);

  const register = useCallback((path: string, shelf: Shelf | null) => { if (shelf) shelves.current.set(path, shelf); else shelves.current.delete(path); }, []);
  /** The line nearest to the reading line, among those of a file that are drawn. */
  const readAt = useCallback((path: string): string | null => {
    const el = box.current!, all = el.querySelector(`[data-path="${CSS.escape(path)}"]`)?.querySelectorAll<HTMLElement>("[data-key]");
    if (!all?.length) return null;
    const y = el.getBoundingClientRect().top + el.clientHeight * READ;
    let a = 0, b = all.length - 1;
    while (a < b) { const mid = (a + b + 1) >> 1; if (all[mid].getBoundingClientRect().top <= y) a = mid; else b = mid - 1; }
    return all[a].dataset.key!;
  }, []);
  const where = useCallback(() => {
    if (!box.current) return;                              // its last scroll may be told after it is gone
    const { top, bottom } = box.current.getBoundingClientRect(), next: Record<string, string> = {};
    for (const [path, shelf] of shelves.current) {
      const at = box.current.querySelector(`[data-path="${CSS.escape(path)}"]`)?.getBoundingClientRect();
      if (at && at.bottom > top && at.top < bottom) { const key = readAt(path); next[path] = key ? shelf.nameAt(key) : ""; }
    }
    setNames((was) => (Object.entries(next).some(([k, v]) => was[k] !== v) ? { ...was, ...next } : was));
  }, [readAt]);

  const follow = useCallback((smooth: boolean) => {
    const el = box.current!, line = lit.map((a) => shelves.current.get(a.path)?.keyOf(a)).find((k) => k != null);
    const to = line && el.querySelector<HTMLElement>(`[data-key="${CSS.escape(line)}"]`);
    if (!to || !el.clientHeight) return;
    const y = Math.max(0, to.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop - el.clientHeight * LIT);
    const far = Math.abs(y - el.scrollTop) > FAR || matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: y, behavior: smooth && !far ? "smooth" : "instant" });
  }, [lit]);
  const first = useRef(true), followNow = useRef(follow);
  followNow.current = follow;
  useLayoutEffect(() => {                                  // another line runs: to it, wherever the reader is
    pinned.current = true;
    const hidden = lit.map((a) => a.path).filter((p) => shut.has(p));
    if (hidden.length) setShut(new Set([...shut].filter((p) => !hidden.includes(p))));
    follow(!first.current);
    first.current = false;
  }, [lit]);                                               // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => { followNow.current(false); where(); }, [split, full, where]);
  useEffect(() => {                                        // a file's text came, or the panel got another size: the line stays where it is, until the reader scrolls
    const el = box.current!, seen = new ResizeObserver(() => { if (pinned.current) followNow.current(false); where(); });
    seen.observe(el);
    seen.observe(el.firstElementChild!);
    return () => seen.disconnect();
  }, [where]);
  const letGo = () => { pinned.current = false; };

  const tip = useCallback(({ path, row }: { path: string; row: CodeRow }): ReactNode => {
    const on = (a: At) => a.path === path && (a.side === "after" ? row.new : row.old) === a.line;
    const shining = lit.some(on), says = lines.filter((l) => l.says && !ONLY_NAMES.test(l.says) && on(l));
    if (!shining && !full) return null;
    const values = shining && now?.lines[0] && on(now.lines[0]) && !(picked && picked.now === now) ? now.values : [];
    if (!says.length && !values.length) return null;
    return <span className={shining ? "lit" : undefined}>{says.map((l, i) => <Fragmented key={i} text={l.says} />)}
      {values.slice(0, 2).map((v) => <b key={v.name}><Prose text={v.name} />: {v.was && `${v.was} to `}{v.value}</b>)}</span>;
  }, [lit, lines, now, picked, full]);

  const files = (path: string) => ({ path, lit, keep, split, shut: shut.has(path), tip, name: names[path] ?? "", register,
    reading: () => readAt(path), onShut: () => { letGo(); setShut((was) => { const next = new Set(was); if (!next.delete(path)) next.add(path); return next; }); } });
  const canShow = (a: At) => s.files.some((f) => f.path === a.path) || shelves.current.get(a.path)?.keyOf(a) != null;
  return (
    <section className="sl-change" aria-label="The change">
      <div className="sl-bar2">
        <b aria-hidden>The change</b><span>{count(s.files.length, "file")}. Click a line to comment.</span>
        <button type="button" className="sl-btn sl-sbs" aria-pressed={mode === "split"} onClick={() => setMode(mode === "split" ? "unified" : "split")}>Side by side</button>
        <button type="button" className="sl-btn sl-fullb" aria-pressed={full} onClick={() => onFull(!full)}>Full size</button>
      </div>
      <div className="sl-scroll" ref={box} onScroll={where} onWheel={letGo} onPointerDown={letGo} onKeyDown={letGo} tabIndex={0} role="group" aria-label="The code">
        <div>
          {s.files.map((f) => <FileDiff key={f.path} file={f} several={s.changelists.length > 1} {...files(f.path)} />)}
          {guests.map((g) => <Guest key={g.path} rows={g.rows} {...files(g.path)} />)}
          {s.reached.length > 0 && <ReachedCode all={s.reached} />}
        </div>
      </div>
      {now && <CallStack stack={now.stack} here={now.lines[0] ?? null} before={before} ran={now.ran} canShow={canShow}
        onPick={(at) => setPicked(now.lines[0] && sameLine(at, now.lines[0]) ? null : { at, now })} />}
    </section>
  );
});

const Fragmented = ({ text }: { text: string }) => <span><Prose text={text} /></span>;

const PHONE = "(max-width: 820px)";
/** Whether there is room for two columns of code. */
function usePhone(): boolean {
  const [on, setOn] = useState(() => matchMedia(PHONE).matches);
  useEffect(() => {
    const q = matchMedia(PHONE), change = () => setOn(q.matches);
    q.addEventListener("change", change);
    return () => q.removeEventListener("change", change);
  }, []);
  return on;
}

const NO_LIT = { lit: new Set<string>(), tip: () => null };
/** Code that the change reaches and leaves alone, folded: who gets what it changed, and how. */
function ReachedCode({ all }: { all: Reached[] }) {
  const [open, setOpen] = useState(false), wanted = useWanted((k) => !!k.row && all.some((r) => k.row!.startsWith(`${r.path}|`)));
  if (wanted && !open) setOpen(true);
  return (
    <section className="sl-reached">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}><span aria-hidden>{open ? "▾" : "▸"}</span> Code this change reaches <small>{count(all.length, "place")}</small></button>
      {open && all.map((r, i) => {
        const file = r.path && r.label !== r.path, name = `${r.label}${file ? ` in ${r.path}` : ""}`;
        return (
          <section key={i} aria-label={name}>
            <header className="sl-head"><h3 title={r.path}>{spell(r.label)}</h3><span className="sl-counts">{file && spell(r.path)}{r.line !== null && `${file ? ", " : ""}line ${r.line}`}</span>
              <span className="sl-how"><Prose text={r.how} /></span></header>
            {r.rows.length > 0 && <Code path={r.path} rows={r.rows} folds={r.folds} side={null} label={name} look={NO_LIT} />}
          </section>
        );
      })}
    </section>
  );
}
