/** What the tests use of node, whose own types (@types/node) aren't among the dependencies. */

declare module "node:fs" {
  export function readdirSync(path: string, options?: { recursive?: boolean }): string[];
  export function readFileSync(path: string | URL, encoding: "utf8"): string;
  export function writeFileSync(path: string | URL, data: string): void;
}

declare module "node:child_process" {
  export function execFileSync(file: string, args: readonly string[], options: { stdio: "pipe" }): Uint8Array;
  export function execFileSync(file: string, args: readonly string[], options: { encoding: "utf8"; input?: string; maxBuffer?: number }): string;
  export interface ChildProcess { kill(): boolean }
  export function spawn(file: string, args: readonly string[], options: { env: Record<string, string | undefined>; stdio: "ignore" }): ChildProcess;
}
