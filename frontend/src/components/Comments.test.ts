import { expect, test } from "vitest";
import type { Comment } from "../api";
import { answersTo } from "./Comments";

test("a thread has the answers to its answers too, since they go with it when it is deleted", () => {
  const c = (id: number, parent_id: number | null) => ({ id, parent_id }) as Comment;
  const all = [c(1, null), c(2, null), c(3, 1), c(4, 3), c(5, 2), c(6, 4), c(7, 99)];
  expect(answersTo(all[0], all).map((x) => x.id)).toEqual([3, 4, 6]);
  expect(answersTo(all[1], all).map((x) => x.id)).toEqual([5]);
});
