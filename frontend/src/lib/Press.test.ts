import { expect, it } from "vitest";
import { meantForOther } from "./Press";

it("takes no press that was meant for the button before it", () => {
  const was = { time: 1000 };
  expect(meantForOther(1200, 1050, was, 2, true)).toBe(true);           // the second click of a double click
  expect(meantForOther(1600, 1050, was, 2, true)).toBe(true);           // also a slow one
  expect(meantForOther(1300, 1050, was, 0, true)).toBe(true);           // Enter twice
  expect(meantForOther(1500, 1050, was, 1, true)).toBe(false);          // meant
  expect(meantForOther(1550, 1050, was, 0, true)).toBe(false);          // meant, too
  expect(meantForOther(1550, 1050, was, 0, true, 600)).toBe(true);      // where the focus stays, the keys get as long as a slow double click
  expect(meantForOther(1700, 1050, was, 0, true, 600)).toBe(false);
  expect(meantForOther(1550, 1050, was, 1, true, 600)).toBe(false);     // the mouse has a sign of its own for that
  expect(meantForOther(1100, 1050, was, 1, false)).toBe(false);         // the press before was at another place
  expect(meantForOther(5000, 900, was, 2, true)).toBe(false);           // the button was there for both
  expect(meantForOther(1100, 1050, null, 1, true)).toBe(false);
});
