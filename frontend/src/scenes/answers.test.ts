import { expect, test } from "vitest";
import { asText, readAnswers } from "./answers";

const items = [{ id: "lift-1", key: "lift-1 s1", heading: "lift: stop on the way" }, { id: "lift-2", key: "lift-2 s2", heading: "lift: <b>doors</b>" }];

test("all answers stand in the text, and what is missing too", () => {
  expect(asText("Scenes", items, { "lift-1 s1": { clearer: "Yes", note: " I saw it.\nAt once. " }, "lift-2 old": { clearer: "Yes" }, gone: { clearer: "No" } })).toBe(
    "Scenes: answers (1 of 2)\n\nlift-1: lift: stop on the way\nClearer than the text? Yes\nNote: I saw it.\nAt once.\n\n" +
    "lift-2: lift: <b>doors</b>\nClearer than the text? not answered\n");
});

test("what is no answer is not read", () => {
  for (const odd of [null, 3, "x", [], [{ clearer: "Yes" }]]) expect(readAnswers(odd)).toEqual({});
  expect(readAnswers({ a: { clearer: "Maybe", note: 3 }, b: null, c: { clearer: "Same", note: "n", x: 1 } })).toEqual({ a: {}, c: { clearer: "Same", note: "n" } });
});
