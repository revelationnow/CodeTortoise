import { expect, it } from "vitest";
import { readAddress } from "./address";
import { isCreators } from "./closed";

const leads = (url: string) => {
  const u = new URL(url, "http://x");
  return isCreators(readAddress(u.pathname, u.searchParams, "guided", u.hash.slice(1)), u.hash.slice(1));
};

it("knows the addresses of findings, checks and stories for the creator's", () => {
  for (const url of ["/f/F1", "/f/F1?details=1", "/s/S1", "/s/S1?view=graph", "/walk/W1", "/i/findings", "/i/checks", "/explore?check=c1", "/explore?open=finding:F1",
                     "/cl/101?open=cause:K1&at=2", "/explore#findings", "/#checks", "/explore#stories"]) expect(leads(url), url).toBe(true);
});

it("and those of the code, the changelists, the map and the review itself for everybody's", () => {
  for (const url of ["/", "/b/2#comment-3", "/changes", "/explore", "/explore?view=graph&open=n1", "/explore?open=file://d/a.c:7", "/cl/101", "/c/C1?flow=2", "/i/files", "/i/map",
                     "/explore#map", "/explore?story=S1"]) expect(leads(url), url).toBe(false);
});
