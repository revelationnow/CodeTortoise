/** The creator's way through a review (spec 2026-12-27-issue-then-solution §5): the points of each batch, then what no point holds, batch by batch.
 * And what is still to be settled of them. Pure. */
import { count } from "../guided/text";
import type { Next, Spot, Way } from "./order";
import { sameScene } from "./scenes";
import type { More, Point, PointKind, Slide, SlidesView } from "./types";

/** One stop of a batch: a point, or `more`: the places that no point holds. */
export type Item = { id: string; title: string } & ({ point: Point; more?: undefined } | { more: More; point?: undefined });

export const WORD: Record<PointKind, string> = { fix: "Fix", check: "Check", reason: "Reason", note: "Note" };
/** What the places that no point holds are called. */
const OTHERS = "Other places";
const HARM: readonly PointKind[] = ["fix", "check", "reason", "note"];

/** A place that no point holds and that somebody can settle. `keys`: the checks a "Looks fine" on it marks; none: it is settled in Explore. */
export interface Place { keys: string[]; done: boolean }
export function placesOf(m: More): Place[] {
  const marked = new Set(m.marked), of = (keys: string[], other = false): Place => ({ keys, done: other || (keys.length > 0 && keys.every((k) => marked.has(k))) });
  return [...m.rows.flatMap((g) => g.rows.map((r) => of([r.check]))), ...m.effects.map((e) => of([e.key])), ...m.unjudged.map((u) => of(u.checks, u.state !== "open")),
    ...m.unknown.filter((u) => u.checks.length).map((u) => of(u.checks))];
}
export const openPlaces = (m: More | null): number => (m ? placesOf(m).filter((p) => !p.done).length : 0);
/** What is only to be read: nobody can settle it. */
const toKnow = (m: More) => m.unknown.filter((u) => !u.checks.length).length;
/** The one count of the places that no point holds, in the words that the card, its foot, its row, the tab and the overview share: "3 to look over, 1
 * only to know". "": there are none. */
export function placesSaid(all: (More | null)[]): string {
  const some = all.filter((m) => m !== null), open = some.reduce((n, m) => n + openPlaces(m), 0), any = some.some((m) => placesOf(m).length > 0), know = some.reduce((n, m) => n + toKnow(m), 0);
  return [open ? `${open} to look over` : any && "all looked over", know && `${know} only to know`].filter(Boolean).join(", ");
}
const holds = (m: More | null): m is More => !!m && (placesSaid([m]) !== "" || [m.look, m.left_out, m.taken_out].some((l) => l.length > 0));

export function itemsOf(s: Slide): Item[] {
  const points = (s.points ?? []).map((point): Item => ({ id: point.key, title: point.title, point }));
  if (!holds(s.more)) return points;
  const said = placesSaid([s.more]);
  return [...points, { id: `${s.key}|more`, title: said ? `${OTHERS}: ${said}` : "What the AI left out", more: s.more }];
}

/** Whether a point waits for the creator. A note never does: there is nothing to do about it. */
export const isOpen = (p: Point): boolean => p.state === "open" && p.kind !== "note";
export const waits = (i: Item): boolean => (i.point ? isOpen(i.point) : openPlaces(i.more) > 0);
export const allPoints = (v: SlidesView): Point[] => v.batches.flatMap((b) => b.points ?? []);

/** "2 to fix, 5 to check, 1 reason missing"; "" when there is nothing. */
export function tally(points: Point[]): string {
  const n = (kind: PointKind) => points.filter((p) => p.kind === kind && isOpen(p)).length, [fix, check, reason] = [n("fix"), n("check"), n("reason")];
  return [fix && `${fix} to fix`, check && `${check} to check`, reason && `${count(reason, "reason")} missing`].filter(Boolean).join(", ");
}

/** What the creator said they'd fix: no open work of theirs in here, and not done either. */
export const promised = (points: Point[]): number => points.filter((p) => p.state === "fixing").length;
/** The same in words, as they stand after `tally`: "2 to fix", which are others than those that it counts so. "": none. */
export function fixesSaid(points: Point[]): string {
  const n = promised(points);
  return !n ? "" : `${n} ${points.some((p) => p.kind === "fix" && isOpen(p)) ? "you’ll fix" : "to fix"}`;
}
/** Whether something is done about an item, so that it is struck through. */
export const isDone = (i: Item): boolean => (i.point ? i.point.state !== "open" && i.point.state !== "fixing" : !waits(i));

/** What the overview lists: every point, the most harmful first, notes last, and then the places of each batch. */
export function listOf(v: SlidesView): { slide: Slide; topic: number; item: Item }[] {
  const all = v.batches.flatMap((slide) => itemsOf(slide).map((item, topic) => ({ slide, topic, item })));
  const rank = (i: Item) => (i.point ? HARM.indexOf(i.point.kind) : HARM.length);
  return all.sort((a, b) => rank(a.item) - rank(b.item));
}

/** Whether a batch can be called settled: something explains it, and nothing in it waits or is still to be fixed. */
export const isSettled = (s: Slide): boolean => !!(s.issue || s.solution) && !worstOf(s) && !openPlaces(s.more) && !promised(s.points ?? []);
/** The worst that is still open in a batch: the colour of its count. */
export const worstOf = (s: Slide): PointKind | null => HARM.find((k) => (s.points ?? []).some((p) => p.kind === k && isOpen(p))) ?? null;

const OVERVIEW: Spot = { batch: null, topic: 0 };
/** Every stop on the way, in order. A batch with nothing to settle is none; its tab still opens it. */
const wayOf = (v: SlidesView) => v.batches.flatMap((slide) => itemsOf(slide).map((item, topic) => ({ slide, item, topic, at: { batch: slide.n, topic } as Spot })));

/** Where Next goes on the creator's side: it never passes a point. The overview leads to what is open, the most harmful first, as its list has it, else to
 * the first that wasn't read. `read`: whether they have had an item open. null: there is nothing to go to. */
export function nextPoint(v: SlidesView, at: Spot, read: (id: string) => boolean): Next | null {
  const way = wayOf(v), points = allPoints(v), settled = fixesSaid(points) || "Everything is settled";
  if (!way.length) return null;
  if (at.batch === null) {
    const open = listOf(v).find((x) => waits(x.item)), to = open ? way.find((x) => x.item.id === open.item.id) : way.find((x) => !read(x.item.id));
    if (!to) return { to: way[0].at, first: settled, second: "Look again", quiet: true };
    return { to: to.at, first: way.some((x) => read(x.item.id)) ? "Continue with" : "Start with", second: to.item.more && to.topic ? OTHERS : to.topic ? to.item.title : to.slide.short };
  }
  const next = way.find((x) => x.at.batch! > at.batch! || (x.at.batch === at.batch && x.topic > at.topic));
  if (at.batch > 0 && next) {
    if (next.at.batch !== at.batch) return { to: next.at, first: "Next batch", second: next.slide.short };
    if (next.item.more) return { to: next.at, first: "Next", second: OTHERS };
    return { to: next.at, first: `Next point, ${next.topic + 1} of ${next.slide.points!.length}`, second: next.item.title };
  }
  const open = points.filter(isOpen).length, places = v.batches.some((b) => openPlaces(b.more));
  return { to: OVERVIEW, first: "Back to the overview", second: open ? `${open} still open` : places ? placesSaid(v.batches.map((b) => b.more)) : settled };
}

export function backPoint(v: SlidesView, at: Spot): Spot | null {
  if (at.batch === null) return null;
  const way = wayOf(v), before = way.filter((x) => x.at.batch! < at.batch! || (x.at.batch === at.batch && x.topic < at.topic)).at(-1);
  return (at.batch > 0 && before?.at) || OVERVIEW;
}

/** What the address calls an item: "point-…" or "more". The first of a batch needs no name. */
export const spotOfItem = (s: Slide, topic: number): string | undefined => { const i = topic > 0 ? itemsOf(s)[topic] : undefined; return i && (i.point ? i.id : "more"); };
export function itemAt(s: Slide, spot: string | undefined): number {
  return Math.max(0, itemsOf(s).findIndex((i) => (i.point ? i.id === spot : spot === "more")));
}

export const SETTLING: Way = {
  stopsIn: (s) => itemsOf(s).map((i) => ({ id: i.id, title: i.title, says: i.point ? `${WORD[i.point.kind]}: ${i.title}` : i.title })),
  next: (v, at, _, read) => nextPoint(v, at, read), back: backPoint, spotOf: spotOfItem, topicAt: itemAt,
};

// ------------------------------------------------------------------ what people do while the page stays
const each = (v: SlidesView, edit: (s: Slide) => Slide): SlidesView => ({ ...v, batches: v.batches.map(edit) });
type Did = Pick<Point, "state" | "by" | "said" | "again" | "sign" | "note">;
const didOf = ({ state, by, said, again, sign, note }: Did): Did => ({ state, by, said, again, sign, note });
/** The view after something became of a point. */
export const became = (v: SlidesView, b: { key: string } & Did): SlidesView => each(v, (s) => (s.points?.some((p) => p.key === b.key)
  ? { ...s, points: s.points.map((p) => (p.key === b.key ? { ...p, ...didOf(b) } : p)) } : s));
/** The view after "Looks fine" on these checks, or Reopen. */
export const marked = (v: SlidesView, keys: string[], on: boolean): SlidesView => each(v, (s) => (s.more
  ? { ...s, more: { ...s.more, marked: [...s.more.marked.filter((k) => !keys.includes(k)), ...(on ? keys : [])] } } : s));

/** The same batch in another explanation, which may have it by another key. */
export const sameBatch = (v: SlidesView, s: Slide): Slide | undefined => v.batches.find((b) => b.key === s.key) ?? v.batches.find((b) => b.n === s.n && JSON.stringify(b.files) === JSON.stringify(s.files));

/** The page on the screen, with what was done with its points since: a new explanation never swaps in, but nobody settles anything twice. */
export function withDone(shown: SlidesView, next: SlidesView): SlidesView {
  const did = new Map(allPoints(next).map((p) => [p.key, p])), marks = new Set(next.batches.flatMap((b) => b.more?.marked ?? []));
  const more = new Map(next.batches.flatMap((b) => b.more?.unjudged ?? []).map((u) => [u.finding, u.state])), known = new Set(next.batches.flatMap((b) => (b.more ? placesOf(b.more).flatMap((p) => p.keys) : [])));
  const drawn = new Map(next.batches.map((b) => [b.key, b.scene])), there = new Map(next.batches.map((b) => [b.key, b]));
  /** Whether both have the same texts and animation, of which reviewers read. */
  const same = (s: Slide) => { const b = there.get(s.key); return !!b && (b.issue?.tag ?? "") === (s.issue?.tag ?? "") && (b.solution?.tag ?? "") === (s.solution?.tag ?? "") && sameScene(b.scene, s.scene); };
  /** What the creator answered stands in the issue for everybody at once, also beside the words that a new text is offered for. */
  const issue = (s: Slide) => {
    const now = sameBatch(next, s)?.issue, was = s.issue, same = (now?.tag ?? "") === (was?.tag ?? "");
    return now === undefined || (!same && !(now && was)) ? was : !now || !was?.tag ? (same ? now : was) : { ...was, quotes: now.quotes, inferred: now.inferred && (same || was.inferred) };
  };
  return each(shown, (s) => ({ ...s, issue: issue(s), reviewed_by: there.get(s.key)?.reviewed_by ?? s.reviewed_by,
    scene: s.scene && sameScene(s.scene, drawn.get(s.key)) ? { ...s.scene, by: drawn.get(s.key)!.by } : s.scene,          // of another drawing it says nothing
    points: s.points && s.points.map((p) => { const d = did.get(p.key); return d ? { ...p, ...didOf(d), shown: d.shown, reads: same(s) ? d.reads : p.reads } : p; }),
    more: s.more && { ...s.more, unjudged: s.more.unjudged.map((u) => ({ ...u, state: more.get(u.finding) ?? u.state })),
      marked: [...new Set([...s.more.marked.filter((k) => !known.has(k)), ...placesOf(s.more).flatMap((p) => p.keys).filter((k) => marks.has(k))])] } }));
}
