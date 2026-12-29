import { expect, it } from "vitest";
import { dayOf, minuteOf } from "./day";

it("writes the server's times as the reader's own clock has them", () => {
  const late = "2026-12-29T01:30:00+00:00";
  expect([dayOf(late, "America/New_York"), dayOf(late, "UTC"), minuteOf(late, "America/New_York"), minuteOf(late, "Asia/Kolkata")]).toEqual(["2026-12-28", "2026-12-29", "2026-12-28 20:30", "2026-12-29 07:00"]);
  expect([dayOf("some day"), minuteOf("2026-13-99T10:00:00")]).toEqual(["some day", "2026-13-99 10:00"]);
});
