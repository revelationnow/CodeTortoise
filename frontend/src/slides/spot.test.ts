import { describe, expect, it } from "vitest";
import { spotOf } from "./spot";

const area = { top: 0, bottom: 300 }, head = { top: 0, bottom: 25 }, line = (top: number) => ({ top, bottom: top + 17 });
describe("where the answer to Who calls it? stands", () => {
  it("is under the header while the line that runs stays clear", () => {
    expect(spotOf(70, area, head, [line(100)], false)).toEqual({ top: 25, high: 70, over: false });
    expect(spotOf(75, area, head, [line(100)], false)).toEqual({ top: 25, high: 75, over: false });
  });
  it("is over a header that stands low, whose line runs right under it", () => {
    expect(spotOf(70, area, { top: 200, bottom: 225 }, [line(225)], false)).toEqual({ top: 130, high: 70, over: true });
  });
  it("is under the line that runs where it has room neither under the header nor over it", () => {
    expect(spotOf(90, area, head, [line(100)], false)).toEqual({ top: 117, high: 90, over: false });
  });
  it("scrolls in the widest place where it has room in none, and takes no more than half", () => {
    expect(spotOf(400, area, head, [line(100), line(160)], false)).toEqual({ top: 177, high: 123, over: false });
    expect(spotOf(400, area, head, [], false)).toEqual({ top: 25, high: 150, over: false });
  });
  it("stands on the call stack when it is asked there, unless a line runs there", () => {
    expect(spotOf(90, area, head, [line(100)], true)).toEqual({ top: 210, high: 90, over: true });
    expect(spotOf(90, area, head, [line(260)], true)).toEqual({ top: 25, high: 90, over: false });
  });
  it("leaves out what is out of sight, or half under the edge", () => {
    expect(spotOf(90, area, { top: -60, bottom: -35 }, [line(-10), line(400)], false)).toEqual({ top: 7, high: 90, over: false });
  });
});
