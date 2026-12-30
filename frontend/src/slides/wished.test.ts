import { beforeEach, expect, it, vi } from "vitest";
import { wished, wishedAt } from "./wished";

const at = { slide: "slide-1", topic: "solution" as const };
beforeEach(() => { const kept = new Map<string, string>(); vi.stubGlobal("window", { sessionStorage: { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => kept.set(k, v) } }); });

it("knows at which point the wish was made that the server tells of", () => {
  wished(7, at, "p1", " Say less ");
  expect(wishedAt(7, at, "Say less")).toBe("p1");
  expect([wishedAt(7, at, "Say more"), wishedAt(8, at, "Say less"), wishedAt(7, { ...at, topic: "issue" }, "Say less")]).toEqual([null, null, null]);        // made elsewhere since
  wished(7, at, "p2", "Say less");
  expect(wishedAt(7, at, "Say less")).toBe("p2");
});
it("knows nothing where nothing can be kept, or what is kept isn't ours", () => {
  window.sessionStorage.setItem("ct.wished.7.slide-1.solution", "[");
  expect(wishedAt(7, at, "Say less")).toBeNull();
  vi.stubGlobal("window", {});
  expect(() => { wished(7, at, "p1", "Say less"); }).not.toThrow();
  expect(wishedAt(7, at, "Say less")).toBeNull();
});
