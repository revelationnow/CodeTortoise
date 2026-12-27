import { describe, expect, it } from "vitest";
import table from "../../../backend/tests/guided_open.json";
import type { Comment } from "../api";
import type { Mark } from "../reading/types";
import { askOf } from "./anchors";
import { leftOpen } from "./end";
import type { ReadView, UnjudgedRow } from "./types";

/** The cases that `left_open` of backend/codetortoise/guided/settling.py goes through as well (tests/test_guided_open.py): the page and the
 * text for Swarm say the same. */
const view = table.view as unknown as ReadView;
interface Case { name: string; marks: Record<string, boolean>; comments: unknown[]; rows: unknown[]; left: number[]; states?: Record<string, UnjudgedRow["state"]> }

describe("what is open", () => {
  it.each(table.cases as unknown as Case[])("$name", ({ marks, comments, rows, left, states }) => {
    const v = { ...view, unjudged: view.unjudged.map((u) => ({ ...u, state: states?.[u.at] ?? u.state })) };
    const marked = Object.fromEntries(Object.entries(marks).map(([key, changed]) => [key, { key, user: "ana", at: "", source_line: "", changed } as Mark]));
    const got = leftOpen(v, marked, comments as Comment[]);
    expect(got.rows.map((r) => [r.row.n, r.row.at])).toEqual(rows);
    expect(got.comments.map((c) => c.root.id)).toEqual(left);
  });
  it("can be asked of the author where a message is contradicted", () => {
    expect(askOf(view.chapters[0], "dispute-1")).toEqual({ text: "`send` fails now.", start: "`send` fails now.", row: null });
  });
});
