/** The centre's breadcrumb (spec 2026-10-04-review-workspace §2.4): every part but the current one is a link up. */
import type { Finding } from "../api";
import type { Story } from "../board/types";
import { descriptionParts, plainTitle } from "../lib/markdown";
import { tidy } from "../lib/tidy";
import { href, type Place } from "./address";
import { bare } from "./names";

/** `title` is the whole text when `label` is cut short, for hovering. */
export interface Crumb { label: string; to: string | null; handle?: string; title?: string }
export interface CrumbContext {
  base: string;
  /** The whole change's address, where it isn't `base` (a review with a guided read). */
  whole?: string;
  title: string;
  stories: Pick<Story, "id" | "title">[];
  findings: Pick<Finding, "id" | "title">[];
  cls: { cl: number; description: string | null }[];
  clusters: { id: string; name: string }[];
  /** With a reading: a story's thread ("Thread A", "Tests"); CLs, files, findings and the map then live in the Index. */
  threadOf?: (sid: string) => string | null;
  /** With a design overview: its walk-throughs, each with its threads by name ("Thread A with Thread B"; spec 2026-11-02 §3.2). */
  walks?: { id: string; title: string; scope: string }[];
}

export const INDEX_LABEL = { cls: "CLs", files: "Files", findings: "Findings", map: "Map" } as const;

/** `text` without backticks, cut at a word to fit `n` characters with its ellipsis. */
export function short(text: string, n = 46): string {
  const t = bare(text).trim();
  if (t.length <= n) return t;
  const cut = t.slice(0, n).lastIndexOf(" ");
  return `${t.slice(0, cut > 0 ? cut : n - 1)}…`;
}

/** A crumb's label cut to fit, carrying the whole text when it was cut. */
function named(text: string): { label: string; title?: string } {
  const label = short(text);
  return label.endsWith("…") ? { label, title: bare(text).trim() } : { label };
}

const missing = (): Crumb => ({ label: "Not found", to: null });

export function crumbs(place: Place, c: CrumbContext): Crumb[] {
  const whole = c.whole ?? c.base, home = { label: c.title, to: whole };
  if (place.kind === "guided") return [{ label: c.title, to: null }];
  if (place.kind === "whole") return place.view === "graph" ? [home, { label: "Graph", to: null }] : [{ label: c.title, to: null }];
  const reading = !!c.threadOf;
  const tab = (t: keyof typeof INDEX_LABEL): Crumb => ({ label: INDEX_LABEL[t], to: `${c.base}/i/${t}` });
  const section = (label: string, anchor: string): Crumb => (
    reading && anchor === "findings" ? tab("findings") : reading && anchor === "changeset" ? tab("cls")
      : reading && anchor === "map" ? tab("map") : { label, to: `${whole}#${anchor}` });
  switch (place.kind) {
    case "story": {
      const st = c.stories.find((s) => s.id === place.sid);
      const up = c.threadOf?.(place.sid);
      const parent = up ? { label: up, to: whole } : section("Stories", "stories");
      if (!st) return [home, parent, missing()];
      const graph = place.view === "graph";
      const me: Crumb = { ...named(st.title), handle: st.id,
                          to: graph ? href(c.base, { place: { ...place, view: "steps" }, flow: null, open: null, tab: "diff" }) : null };
      return [home, parent, me, ...(graph ? [{ label: "Graph", to: null }] : [])];
    }
    case "finding": {
      const f = c.findings.find((x) => x.id === place.fid);
      return [home, section("Findings", "findings"), f ? { ...named(tidy(f.title)), handle: f.id, to: null } : missing()];
    }
    case "cl": {
      const cl = c.cls.find((x) => x.cl === place.cl);
      const first = plainTitle(descriptionParts(cl?.description ?? "").title);
      return [home, section("Change set", "changeset"),
              cl ? { ...named(`CL ${cl.cl}${first ? ` · ${first}` : ""}`), to: null } : missing()];
    }
    case "cluster": {
      const k = c.clusters.find((x) => x.id === place.cid);
      return [home, section("Map", "map"), k ? { ...named(k.name), to: null } : missing()];
    }
    case "walk": {
      const w = c.walks?.find((x) => x.id === place.wid);
      if (!w) return [home, missing()];
      return [home, ...(w.scope ? [{ label: w.scope, to: whole }] : []), { ...named(`Walk through: ${w.title}`), to: null }];
    }
    case "index":
      return [home, { label: INDEX_LABEL[place.tab], to: null }];
    case "unknown":
      return [home, missing()];
  }
}
