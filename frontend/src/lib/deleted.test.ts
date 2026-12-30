import { expect, test } from "vitest";
import type { Comment } from "../api";
import { deletedHere, withDeleted, writesOn, writingOn } from "./deleted";

const c = (id: number, parent_id: number | null = null, more: Partial<Comment> = {}): Comment =>
  ({ id, review_id: 1, parent_id, author: "ana", body: `Words ${id}`, anchor_kind: "line", anchor: { line: id }, created_at: "", edited_at: null, ai_meta: null, ...more });
const ids = (all: Comment[]) => all.map((x) => (x.deleted ? -x.id : x.id));

test("a comment that was deleted while an answer to it is written stays", () => {
  const was = [c(1, null, { resolved: true }), c(2), c(3, 1)], now = withDeleted(was, [c(2)], (x) => x.id === 1);
  expect(ids(now)).toEqual([-1, 2]);
  expect(now[0]).toMatchObject({ resolved: false, anchor: { line: 1 }, deleted: true });
});
test("one whose edit is written stays with the comments above it, and nothing else does", () => {
  const was = [c(1), c(2, 1), c(3, 2), c(4)];
  expect(ids(withDeleted(was, [], (x) => x.id === 3))).toEqual([-1, -2, -3]);
  expect(ids(withDeleted(was, [c(1), c(4)], (x) => x.id === 2))).toEqual([1, -2, 4]);
});
test("it goes when nothing is written any more, comes back when it is there again, and isn't of another review", () => {
  const was = withDeleted([c(1)], [], () => true);
  expect(ids(withDeleted(was, [], () => true))).toEqual([-1]);
  expect(withDeleted(was, [], () => false)).toEqual([]);
  expect(withDeleted(was, [c(1)], () => true)).toEqual([c(1)]);
  const now = [c(9, null, { review_id: 2 })];
  expect(withDeleted([c(1)], now, () => false)).toBe(now);
});
test("a box that is open holds a comment, until it is shut, or the reader deletes the comment themselves", () => {
  const [one, two] = [writingOn(1), writingOn(1)];
  one();
  expect(writesOn(c(1), null)).toBe(true);
  two();
  expect(writesOn(c(1), null)).toBe(false);
  writingOn(5);
  deletedHere([5]);
  expect(writesOn(c(5), null)).toBe(false);
});
