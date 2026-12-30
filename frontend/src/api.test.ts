import { describe, expect, it, vi } from "vitest";
import { api, ApiError, errorText, onClosed, refusal } from "./api";

it("says of a server that is away that nothing was lost, and else what the server says", () => {
  const away = "The server can’t be reached. Nothing was lost; try again.";
  expect(["Failed to fetch", "NetworkError when attempting to fetch resource.", "Load failed"].map((m) => refusal(new TypeError(m), "Not saved."))).toEqual([away, away, away]);
  expect([refusal(new ApiError(503, "Not now"), "Not saved."), refusal(new TypeError("x is undefined"), "Not saved.")]).toEqual(["Not now", "x is undefined"]);
});

describe("errorText", () => {
  const FALLBACK = "The server did not accept the mark.";

  it("is the words of an error that has some", () => {
    expect(errorText(new ApiError(500, "the store is busy"), FALLBACK)).toBe("the store is busy");
    expect(errorText(new TypeError("Failed to fetch"), FALLBACK)).toBe("Failed to fetch");
    expect(errorText(new Error(" spaced out "), FALLBACK)).toBe("spaced out");
  });

  it("is the fallback for a refusal with no words: no detail and, over HTTP/2, no status text", () => {
    expect(errorText(new ApiError(500, ""), FALLBACK)).toBe(FALLBACK);
    expect(errorText(new Error("   "), FALLBACK)).toBe(FALLBACK);
  });

  it("is a thing thrown that is no error, if it is words, and the fallback otherwise", () => {
    expect(errorText("it broke", FALLBACK)).toBe("it broke");
    expect(errorText({ message: "it broke" }, FALLBACK)).toBe("it broke");
    for (const nothing of ["", "  ", undefined, null, 0, {}, { message: undefined }, { message: 42 }])
      expect(errorText(nothing, FALLBACK), JSON.stringify(nothing)).toBe(FALLBACK);
  });
});

describe("a refusal that names a Perforce server", () => {
  it("carries the server a review asks the session to sign in to (spec 2026-10-31 §7), and none otherwise", async () => {
    const refused = (status: number, body: object) => vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status }));
    const failure = () => api.review(7).then(() => null, (e: unknown) => e as ApiError);
    try {
      refused(401, { detail: "sign in required", server: "second:1666" });
      const e = await failure();
      expect(e).toBeInstanceOf(ApiError);
      expect([e?.status, e?.message, e?.server]).toEqual([401, "sign in required", "second:1666"]);
      refused(403, { detail: "owner only" });
      expect((await failure())?.server).toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("the guided read", () => {
  it("isn't sent again to whoever has it: its tag goes along, and nothing comes for it", async () => {
    const asked: unknown[] = [];
    let answer = new Response(JSON.stringify({ headline: "One" }), { status: 200, headers: { ETag: 'W/"a"' } });
    vi.stubGlobal("fetch", async (path: string, init: RequestInit) => { asked.push([path, init.headers]); return answer; });
    try {
      expect(await api.slides(7)).toEqual({ value: { headline: "One" }, tag: 'W/"a"' });
      answer = new Response(null, { status: 304 });
      expect(await api.slides(7, 'W/"a"')).toBeNull();
      expect(asked).toEqual([["/api/reviews/7/slides", {}], ["/api/reviews/7/slides", { "If-None-Match": 'W/"a"' }]]);
      await expect(api.slides(7)).rejects.toBeInstanceOf(ApiError);          // nobody asked for that
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

it("tells the page of a review that it isn't shared by what was asked of that review alone", async () => {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ detail: "Not shared", creator: "dana" }), { status: 403 }));
  const heard: string[] = [], stop = onClosed(1, (creator) => heard.push(creator)), asks = async (p: Promise<unknown>) => { await p.catch(() => {}); return heard.splice(0); };
  try {
    expect([await asks(api.review(1)), await asks(api.comments(1))]).toEqual([["dana"], ["dana"]]);
    expect([await asks(api.review(2)), await asks(api.comments(12)), await asks(api.deleteComment(1, [])), await asks(api.patchComment(1, { body: "So" }))]).toEqual([[], [], [], []]);
  } finally {
    stop();
    vi.unstubAllGlobals();
  }
});
