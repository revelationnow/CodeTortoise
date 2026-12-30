import type { Act, Scene } from "../src/scenes/scene";
import type { SceneView, Stack } from "../src/slides/types";

/** Animated scenes of the demo's changelists, as GET /slides sends them: the fake model draws none. */

const uart = (n: number, text: string, old: number | null, now: number | null) => ({ excerpt: n, old, new: now, text });
const frames = (last: string, path: string, ...way: [string, string, number][]) =>
  [...way.map(([name, path, line]) => ({ name, path, line })), { name: last, path, line: null }];
const WAY: [string, string, number][] = [["main", "app/main.c", 11], ["logger_write", "service/logger.c", 13]];
const box = (id: string, at: string, label: string) => ({ id, kind: "box" as const, at, label });

const before: Act = {
  things: [box("msg", "caller", "100 bytes"), { ...box("ok", "driver", "0: fine"), shown: false }],
  steps: [
    { text: "A caller hands 100 bytes to the driver.", takes: 1.2, source: "illustration", values: [{ name: "len", value: "100", source: "illustration" }] },
    { text: "The driver sends every byte, however many there are.", takes: 1.4, source: "code", moves: [{ thing: "msg", do: "go", to: "driver" }],
      runs: [{ line: 14, stack: "S1" }, { line: 15, after: 0.7, stack: "S1" }], values: [{ name: "bytes sent", value: "100", source: "code", after: 0.7 }] },
    { text: "The caller hears that all went well.", takes: 1.2, source: "code", moves: [{ thing: "ok", do: "appear" }, { thing: "ok", do: "go", to: "caller" }],
      runs: [{ line: 16, stack: "S1" }], values: [{ name: "result", value: "0", source: "code" }] },
  ],
};
const now: Act = {
  things: [box("msg", "caller", "100 bytes"), { ...box("no", "driver", "-2: refused"), look: "bad", shown: false }],
  steps: [
    { text: "The same caller hands over 100 bytes.", takes: 1.2, source: "illustration",
      values: [{ name: "len", value: "100", source: "illustration" }, { name: "errors", value: "0", source: "code" }] },
    { text: "100 is more than 64, so the driver counts an error.", takes: 1.4, source: "code", moves: [{ thing: "msg", do: "go", to: "driver" }],
      runs: [{ line: 16, stack: "S2" }, { line: 17, after: 0.7, stack: "S2" }], values: [{ name: "errors", value: "1", source: "code", after: 0.7 }] },
    { text: "It sends nothing and returns -2.", takes: 1.2, source: "code", moves: [{ thing: "no", do: "appear" }, { thing: "no", do: "go", to: "caller" }],
      runs: [{ line: 18, stack: "S2" }], values: [{ name: "result", value: "-2", source: "code" }] },
    { text: "The logger that called it counts a dropped message.", takes: 1.2, source: "code", runs: [{ line: 14, excerpt: 1 }] },
  ],
};
const scene: Scene = {
  name: "A long write", pitch: "", layout: { kind: "places", slots: [{ id: "caller", name: "Caller", col: 0, row: 0 }, { id: "driver", name: "Driver", col: 1, row: 0 }] },
  code: [{ path: "driver/uart.c", old: [11, 17], new: [11, 25] }, { path: "service/logger.c", old: [12, 15], new: [13, 16] }], before, now, confirm: [],
};
const ROWS: [string, number | null, number | null][] = [
  ["int uart_send(struct Uart *u, const char *buf, int len)", 11, 11], ["{", 12, 12], ["    int i;", 13, 13], ["    for (i = 0; i < len; i++)", 14, null],
  ["    struct Stats *st = &u->stats;", null, 14], ["    int *err = &u->errors;", null, 15], ["    if (len > 64) {", null, 16], ["        *err += 1;", null, 17],
  ["        return -2;", null, 18], ["    }", null, 19], ["    for (i = 0; i < len; i++) {", null, 20], ["        hal_write(u->regs, REG_STATUS, buf[i]);", 15, 21],
  ["        st->tx++;", null, 22], ["    }", null, 23], ["    return 0;", 16, 24], ["}", 17, 25],
];
const LOGGER: [string, number, number][] = [["    if (uart_send(lg->uart, msg, len) != 0) {", 12, 13], ["        lg->dropped++;", 13, 14], ["        return -1;", 14, 15], ["    }", 15, 16]];
const stacks: Stack[] = [
  { id: "S1", side: "before", goes_on: false, included_by: "", frames: frames("uart_send", "driver/uart.c", ...WAY) },
  { id: "S2", side: "after", goes_on: true, included_by: "", frames: frames("uart_send", "driver/uart.c", ["logger_write", "service/logger.c", 13]) },
];

/** Of the first batch: both acts, code of a file that the batch leaves alone, and a step whose call path isn't known. */
export const LONG_WRITE: SceneView = { scene, key: "scene-1", stacks, by: "", tag: "",
  rows: [...ROWS.map(([t, o, n]) => uart(0, t, o, n)), ...LOGGER.map(([t, o, n]) => uart(1, t, o, n))] };

/** The longest that a scene may be: six steps of 90 characters, four values, ten calls. */
export function longest(): SceneView {
  const text = "The driver compares the length with its limit, finds that it is larger, and refuses the call".slice(0, 89) + ".";
  const names = ["errors counted by the driver so far", "what the caller of the logger gets", "bytes that were put on the line", "times the logger was asked to flush"];
  const act = (side: "before" | "now"): Act => ({
    things: [box("msg", "caller", "100 bytes")],
    steps: Array.from({ length: 6 }, (_, i) => ({ text, takes: 4, source: "code" as const, runs: [{ line: (side === "now" ? [16, 17, 18, 20, 22, 24] : [14, 15, 16, 14, 15, 16])[i], stack: "L" }],
      values: names.map((name, k) => ({ name, value: i % 2 ? `REFUSED_TOO_LONG_${k}` : `${i * 100 + k}`, source: "code" as const })) })),
  });
  const way = Array.from({ length: 9 }, (_, i): [string, string, number] => [`service_layer_forward_message_${i}_with_retry`, `service/transport/forwarding_layer_${i}.c`, 1000 + i]);
  return { ...LONG_WRITE, scene: { ...scene, before: act("before"), now: act("now") }, stacks: [{ ...stacks[1], id: "L", frames: frames("uart_send", "driver/uart.c", ...way) }] };
}

/** As full a board as a scene of the libgit2 trial was: six places in two rows with long names, things in all of them, and a panel. */
export function densest(): SceneView {
  const names = ["System folder", "Loaded configuration", "New repository", "ProgramData folder", "Merged view of branches", "App that uses the driver"];
  const act: Act = {
    things: names.flatMap((n, i) => [box(`a${i}`, `s${i}`, `init.default ${i}`), box(`b${i}`, `s${i}`, `Level ${i}`)]),
    steps: ["First.", "Then.", "Last."].map((text) => ({ text, takes: 1, source: "code" as const, runs: [{ line: 16, stack: "S2" }] })),
  };
  const slots = names.map((name, i) => ({ id: `s${i}`, name, col: i % 3, row: Math.floor(i / 3) }));
  return { ...LONG_WRITE, scene: { ...scene, layout: { kind: "places", slots }, before: null, now: act } };
}

/** A timeline whose last moment stands in the middle of what is said of it. */
export function timeline(): SceneView {
  const act: Act = {
    things: [box("a", "build", "git2.lib"), { id: "one", kind: "bar", at: "link", label: "1st start", shown: false }, { id: "two", kind: "bar", at: "link", label: "2nd start, /LTCG", look: "bad", shown: false }],
    steps: [{ text: "The library is built.", takes: 3, source: "code", runs: [{ line: 16, stack: "S2" }] },
      { text: "The linker starts.", takes: 1, source: "code", moves: [{ thing: "one", do: "appear", takes: 0.1 }, { thing: "one", do: "grow", after: 0.1, takes: 0.6 }], runs: [{ line: 17, stack: "S2" }] },
      { text: "It finds /GL code and starts again.", takes: 1, source: "code", moves: [{ thing: "two", do: "appear", after: 0.6, takes: 0.1 }, { thing: "two", do: "grow", after: 0.7, takes: 0.3 }], runs: [{ line: 18, stack: "S2" }] },
      { text: "The app is linked.", takes: 1, source: "code", runs: [{ line: 18, stack: "S2" }] }],
  };
  return { ...LONG_WRITE, scene: { ...scene, layout: { kind: "lanes", slots: [{ id: "build", name: "Build" }, { id: "link", name: "Link the app" }] }, before: act, now: act } };
}

/** Names that start with a sign, in boxes that are narrow for them. */
export function signs(): SceneView {
  const act: Act = { things: [".gitconfig", "--force", "/etc", "_start", "home/.bashrc", ".gitconfig"].map((label, i) => box(`t${i}`, `${i},0`, label)),
    steps: ["First.", "Then.", "Last."].map((text) => ({ text, takes: 1, source: "code" as const, runs: [{ line: 16, stack: "S2" }] })) };
  return { ...LONG_WRITE, scene: { ...scene, layout: { kind: "graph" }, before: act, now: act } };
}
