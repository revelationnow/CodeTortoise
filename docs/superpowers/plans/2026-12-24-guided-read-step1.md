# Guided Read Step 1: Changes Page and Defect Fixes, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** With no AI configured, a review is only its changes and comments; and the facts the later explanations rest on are right.

**Architecture:** A run has a mode, `changes` or `full`, chosen by the job queue from the workspace's AI settings and
stored as the review's `mode` blob. A `changes` run does ingest, Swarm read and finalize, and drops what an earlier full
run stored. `Workspace.tsx` shows the new `ChangesPage` for such a review; everything else keeps today's workspace.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLite, pytest; React 19, TypeScript, vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-24-guided-read-design.md`: §4, §8, §10 item 1. Mockup:
`docs/design/changes-page-prototype.html`.

## Global Constraints

- "Not shown: threads, stories, flows, checks, hazards, findings, walk-throughs, maps, concerns, rule-written text."
- "A file changed by two changelists appears under each, with that changelist's diff and its own tick."
- "The headless `codetortoise review` command still runs the full analysis and prints its findings."
- Reviews made before this keep the old page until re-run (§5.5).
- Usable at 390 px wide with no sideways page scroll.
- Public repository: generic names only; no owner identifiers, no absolute local paths in committed files.
- Backend checks, from `backend/`: `TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider …`
  and `.venv/bin/ruff check codetortoise tests`. Never `uv`.
- Frontend checks, from `frontend/`: `npx tsc --noEmit -p .`, `npx tsc --noEmit -p e2e`, `npx vitest run`; Playwright after
  `npm run build`: `mkdir -p ../.pwtmp && TMPDIR="$PWD/../.pwtmp" TORTOISE_CMD="$PWD/../backend/.venv/bin/codetortoise" npx playwright test … --retries=0; rm -rf ../.pwtmp`.
- Leave `frontend/e2e/strong-review.txt` alone: it is untracked and not ours.
- Commit messages end with the attribution lines the session gives.

## Review Focus

1. **A full review re-run after AI is removed** shows no old story, finding, risk or headline, and loses no comment. Tasks 4, 6, 7.
2. **A comment made on a file's combined diff** ("All CLs") shows on the Changes page, on the right changelist. Task 6.
3. **An added, deleted or empty file** in a changelist shows its diff or says it is empty. Tasks 5, 7.
4. **A Perforce failure at ingest** says so, with Re-run for the owner; it is not an endless "Reading…". Task 7.
5. **An old story or check address** on a changes review opens the page, not an error. Task 7.

## Files

| File | Responsibility |
|---|---|
| `backend/codetortoise/impact.py`, `pipeline.py` | node lines and excerpts from the right side; run modes |
| `backend/codetortoise/walks.py`, `gates.py` | paths a literal argument rules out |
| `backend/codetortoise/llm/intro.py`, `llm/threads.py` | no Confirm checks in prompts |
| `backend/codetortoise/filestore.py`, `store.py`, `web/app.py` | per-changelist counts, file ticks, mode, Swarm text |
| `frontend/src/changes/changes.ts` | pure: groups, comment placement, progress |
| `frontend/src/changes/ChangesPage.tsx`, `ChangesFile.tsx`, `changes.css` | the page, one file's diff, its layout |
| `frontend/src/components/SwarmPanel.tsx` | Swarm state and owner actions, moved out of `ClPage.tsx` |

---

### Task 1: Excerpts come from the side they show

**Files:** Modify `backend/codetortoise/impact.py` (`_Builder.node`, `build_impact` step 2), `backend/codetortoise/pipeline.py`
(`collect_snippets`), `backend/codetortoise/llm/ondemand.py`. Test: `backend/tests/test_impact.py`, `backend/tests/test_pipeline.py`.

**Interfaces:** Produces: `Node.line` and `Node.file` are the after side's for any function that exists after the change,
the before side's for a removed one. `collect_snippets(impact, cs, before, after, limit=40) -> dict[str, str]`
(`before: list[Facts]` is new).

- [ ] **Step 1: Write the failing tests.** In `test_impact.py`:

```python
def test_a_functions_line_is_the_after_sides(analysed):          # conftest: CLs 101+102; read its impact model
    line = {n.label: n.line for n in analysed.impact.nodes.values()}
    assert line["uart_errors"] == 27          # 19 before the change: uart_send grew above it
    assert line["uart_send"] == 11
```

  In `test_pipeline.py`, `test_excerpts_start_at_their_function` builds a two-function file where the change removes the
  first function and adds five lines above the second, and asserts that the second's snippet's first line contains its
  signature, and that the removed function's snippet is its old text with its old line numbers.

- [ ] **Step 2: Run them.** Expected: FAIL, `19 == 27`, and a snippet starting mid-function.
- [ ] **Step 3: Implement.** In step 2 of `build_impact`, a parsed function's after pass overwrites `file` and `line`; other
  attributes keep first-wins. In `collect_snippets`, a node with status `removed` is cut from `FileChange.before` with the
  end line from `before`; every other node as now. Update its
  callers: three in `pipeline.py` and one in `llm/ondemand.py`, which has the stored `facts_before` blob.
- [ ] **Step 4: Run** `pytest -q` on the whole backend. Expected: PASS. A test that pinned an old-side line for a function that still
  exists is corrected to the after side; name each such test in the commit body.
- [ ] **Step 5: Commit** `fix: an excerpt starts at its function's line on the side it shows`.

### Task 2: A walk-through never takes a branch its call rules out

**Files:** Modify `backend/codetortoise/gates.py`, `backend/codetortoise/walks.py` (`_spine`, `walk`). Test:
`backend/tests/test_gates.py`, `backend/tests/test_walks.py`.

**Interfaces:** Produces, in `gates.py`: `literal_side(test: str, params: list[str], args: list[str]) -> bool | None`: which way a
condition goes when literal arguments decide it, else None. In `walks.py`:
`_spine(self, sid: str, F: str, gate: Branch | None = None, case: bool | None = None) -> tuple`.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("test, args, side", [
    ("len > 64", ["u", '"\\n"', "1"], False), ("len > 64", ["u", "b", "0x41"], True), ("64 < len", ["u", "b", "65U"], True),
    ("len == -1", ["u", "b", "-1"], True), ("len != 3", ["u", "b", "3"], False),
    ("len > 64", ["u", "b", "n"], None), ("len > MAX", ["u", "b", "1"], None), ("len > 64 && u", ["u", "b", "1"], None),
    ("len > 64", ["u"], None), ("other > 64", ["u", "b", "1"], None)])
def test_a_literal_argument_decides_a_plain_condition(test, args, side):
    assert literal_side(test, ["u", "buf", "len"], args) is side
```

  In `test_walks.py`, change the W1 test: its first two steps are `main` → `logger_write` and `logger_write` → `uart_send`
  (`uart_send(lg->uart, msg, len)`), and its `-2` return goes to `logger_write`. W2 (`len > 64` false) still goes through
  `logger_flush`. Add `test_a_parameter_assigned_before_the_test_decides_nothing`: a callee whose body has `len += 100;` above the
  `if` keeps the first path.

- [ ] **Step 2: Run them.** Expected: FAIL (`literal_side` undefined; W1 through `logger_flush`).
- [ ] **Step 3: Implement.** `literal_side` accepts one comparison (`< <= > >= == !=`) between a parameter's name and an integer
  literal (decimal or hex, optional sign and `uUlL` suffix), either way round. Anything else is None. `_spine` tries, in order: the
  story's flows through F, its call paths ending at F, then F alone; it skips a path whose last call's literal arguments send the
  condition the other way from `case`. Arguments come from the call's tree-sitter `call_expression`, never the capped label. The
  rule says nothing when the parameter is assigned, incremented or has its address taken between the function's start and the condition.
- [ ] **Step 4: Run** `test_gates.py test_walks.py test_design.py test_pipeline.py`, then the whole backend. Expected: PASS.
- [ ] **Step 5: Commit** `fix: a walk-through skips a caller whose literal argument rules its branch out`.

### Task 3: Hidden Confirm checks stay out of prompts, and the discussion line counts every comment

**Files:** Modify `backend/codetortoise/llm/intro.py` (`prompt`), `backend/codetortoise/llm/threads.py` (`prompt`),
`frontend/src/reading/overview.ts` (`foldTitles`). Test: `backend/tests/test_llm_intro.py`, `test_llm_threads.py`,
`frontend/src/reading/overview.test.ts`.

- [ ] **Step 1: Write the failing tests.** For both prompts: a reading with one `confirm` and one `caller` check in T1 gives a prompt
  without `"Confirm:"` that says 1 open check for T1. A reading with only `confirm` checks says 0. For `foldTitles`:

```ts
expect(foldTitles(none, [c(null, "story"), c(null, "line")]).discussion).toBe("Discussion · 2 comments on stories and code");
expect(foldTitles(none, [c(null, "review"), c(null, "line")]).discussion).toBe("Discussion · 1 comment, 1 on stories and code");
expect(foldTitles(none, [c(null, "review")]).discussion).toBe("Discussion · 1 comment");
```

  Update the existing case that ignored `function` and `story` comments to `"Discussion · 2 comments, 2 on stories and code"`.

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Both prompts count and list the thread's checks whose kind isn't `confirm`; `Thread.open_checks` itself is
  unchanged. Counts are of root comments.
- [ ] **Step 4: Run** the three test files. Expected: PASS.
- [ ] **Step 5: Commit** `fix: prompts leave out hidden Confirm checks; the discussion line counts comments elsewhere`.

### Task 4: A run without AI reads the changes and stops

**Files:** Modify `backend/codetortoise/config.py` (`AnalysisConfig`), `pipeline.py` (`run_review`, `JobRunner`), `store.py`,
`backend/tests/helpers.py`, `frontend/e2e/serve.sh`, `serve-large.sh`, `serve-sinks.sh`, `serve-multi.sh`. Create
`frontend/e2e/serve-plain.sh`. Test: `backend/tests/test_run_mode.py`, `test_config.py`.

**Interfaces:** Produces:
- `AnalysisConfig.without_ai: Literal["changes", "full"] = "changes"`.
- `pipeline.run_mode(svc: Services) -> Literal["changes", "full"]`: `full` when `svc.llm` or `svc.strong` is set or
  `without_ai` is `full`.
- `pipeline.run_review(rid, svc, fresh=False, mode="full")`. The default keeps the CLI and direct callers on the full run.
- Blob `mode`, a JSON string. No blob means `full`.
- `Store.clear_risk(rid: int) -> None`.
- `pipeline.CHANGES_STAGES = ["ingest", "swarm_read", "finalize"]`.

- [ ] **Step 1: Write the failing tests** in `test_run_mode.py` (fixture CLs 101+102, no LLM, no Swarm):

```python
def test_a_changes_run_reads_the_changes_only(fx, tmp_path):
    svc = make_services(fx, tmp_path); rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc, mode="changes")
    assert [s["name"] for s in svc.store.list_stages(rid)] == ["ingest", "swarm_read", "finalize"]
    assert svc.store.get_review(rid)["status"] == "done"          # no Swarm configured is not a fault here
    assert svc.store.get_blob(rid, "mode") == "changes" and not svc.store.list_findings(rid)

def test_a_changes_run_drops_an_earlier_analysis_and_keeps_what_people_wrote(fx, tmp_path):
    svc = make_services(fx, tmp_path); rid = svc.store.create_review("t", "owner", [101, 102])
    svc.store.put_blob(rid, CONTEXT_BLOB, {"notes": "why"}); run_review(rid, svc)
    svc.store.add_comment(rid, "bob", "hm", "story", {"id": "S1"})
    run_review(rid, svc, mode="changes")
    left = {k.split(":")[0] for k in svc.store.blob_keys(rid, "")}
    assert left == {"mode", "changeset", "changed_files", "changed_file", CONTEXT_BLOB}
    r = svc.store.get_review(rid)
    assert not r["risk"] and not svc.store.list_findings(rid) and len(svc.store.list_comments(rid)) == 1
```

  Also: `run_mode` is `changes` with neither model, `full` with only a weak
  one, only a strong one, or `without_ai: full`; the job queue passes `run_mode`; a full run after a changes run has every stage and
  `mode == "full"`; an ingest failure gives `failed`; an ingest file warning gives `degraded`; a configured Swarm that errors leaves
  its message on the stage and the review `done`.

- [ ] **Step 2: Run them.** Expected: FAIL, `run_review() got an unexpected keyword argument 'mode'`.
- [ ] **Step 3: Implement.** `submit_review` writes the mode as it queues, so a queued review opens on the right page. After a
  successful ingest, a changes run deletes every blob except `mode`, the change set and its file records, the design context and design
  pins (`design_pins.BLOB`), then the findings and the risk. A failed ingest deletes nothing. `check_marks` stay.
- [ ] **Step 4: Keep the existing suites on the full run.** `helpers.make_config` sets `without_ai="full"`; the tests above override it
  where they need to. The four existing no-AI `serve*.sh` set `without_ai: full` with the `sed` on `workers: 1` that
  `serve-sinks.sh` already uses. `serve-multi.sh` does it for the seed, which the second workspace inherits only if today's code
  shares `analysis`; check, and give the second its own setting in the spec's form if not. `serve-plain.sh` is `serve.sh` on port
  8792 without the setting.
- [ ] **Step 5: Run** the whole backend and `ruff`. Expected: PASS.
- [ ] **Step 6: Commit** `feat: without AI, a review reads its changes and skips the analysis`.

### Task 5: The API serves a changes review

**Files:** Modify `backend/codetortoise/filestore.py` (`_entry`), `store.py` (`list_ticks`), `web/app.py`, `frontend/src/api.ts`,
`frontend/src/reading/plan.ts`. Test: `backend/tests/test_filestore.py`, `test_web.py`.

**Interfaces:** Produces:
- `GET /api/reviews/{rid}` gains `"mode": "changes" | "full"`; `ReviewDetail.mode` in `api.ts`.
- Each `GET …/files` entry gains `per_cl: [{cl, add, rem}]`; `ChangedFile.per_cl?: { cl: number; add: number; rem: number }[]`,
  absent on lists stored earlier.
- Tick kind `"file"`, key `f"{cl}|{depot}"`; `GET …/ticks` gains `files: list[str]`, on both modes; `ReadTicks.files?: string[]`;
  `api.tick`'s kind gains `"file"`.
- Workspace rows gain `ai: bool` (`run_mode` is `full`; `true` while its bundle isn't loaded); `WorkspaceRow.ai`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_the_list_counts_each_cls_lines(fx, tmp_path):
    svc = make_services(fx, tmp_path); rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc, mode="changes")
    uart = next(f for f in filestore.listing(svc.store, rid) if f["depot"].endswith("driver/uart.c"))
    assert uart["per_cl"] == [{"cl": 101, "add": 9, "rem": 1}]
```

  In `test_web.py`, on a changes review: `mode` is `changes`, and a review with no `mode` blob says `full`; ticking
  `101|//fixture/driver/uart.c` gives 200 and lists it for that user only; ticking `102|//fixture/driver/uart.c` (not in that CL) is
  404; story ticks are 404; `reading`, `stories`, `board` and `overview` are 404, not 500; `findings` and `names` are empty. An added
  file counts its lines as added and a deleted one as removed. The Swarm post on a changes review has exactly this text:

```python
f"Review in CodeTortoise: {title}\nChangelists: 101, 102\n\n{link}"
```

  A full review's Swarm text is unchanged.

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Counts use `linediff.opcodes`. A list stored earlier isn't rebuilt.
- [ ] **Step 4: Run** the whole backend, `ruff` and `npx tsc --noEmit -p .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the API serves a review's mode, each changelist's line counts and viewed files`.

### Task 6: What the Changes page shows, as pure functions

**Files:** Create `frontend/src/changes/changes.ts`, `frontend/src/changes/changes.test.ts`.

**Interfaces:** Consumes `ChangedFile`, `ClRow`, `Comment`, `ReadTicks` from Task 5. Produces:

```ts
export interface FileAt { depot: string; cl: number }
export interface ClGroup { cl: ClRow; files: { file: ChangedFile; at: FileAt; add: number | null; rem: number | null }[] }
export const tickKey = (at: FileAt): string => `${at.cl}|${at.depot}`;
export function clGroups(cls: ClRow[], files: ChangedFile[]): ClGroup[];
export function firstFile(groups: ClGroup[]): FileAt | null;
export function nextFile(groups: ClGroup[], from: FileAt): FileAt | null;
/** Where a line or file comment shows; null: only in the whole-review list. */
export function placeOf(c: Comment, files: ChangedFile[]): FileAt | null;
/** Root comments no file on the page shows, each with what it was about. */
export function elsewhere(comments: Comment[], files: ChangedFile[]): { root: Comment; about: string }[];
/** The comments as one file's diff shows them: a combined-diff comment placed here carries this CL. */
export function commentsAt(comments: Comment[], files: ChangedFile[], at: FileAt): Comment[];
export function viewedText(groups: ClGroup[], ticks: ReadTicks | null): string;
```

- [ ] **Step 1: Write the failing tests.** Files: `uart.c` in 101; `logger.c` in 103, 104 and 105.
  - Groups follow `cls` order; `logger.c` is in three groups; a CL with no files keeps its group; counts are null when `per_cl` is absent.
  - `nextFile` goes from the last file of 103 to the first of 104, and is null after the last.
  - `placeOf`: `{path: uart.c, side: "new", line: 18}` with no `cl` is at 101. On `logger.c` a comment with no `cl` is at 105
    when `side` is `new` and at 103 when `old`. One with `cl: 104` is at 104; `cl: 999` is null. The old
    `{depot, cl, side, line}` shape works. A `file` comment is at the file's first CL. A reply is null.
  - `elsewhere` labels: story `"on a story"`, check `"on a check"`, finding `"on a finding"`, flow `"on a flow"`, function
    `"on a function"`, chapter `"on a layer"`, an unplaced line `"on logger.c:12"`. `review` comments aren't in it.
  - `viewedText` is `"1 of 9 file diffs viewed"`, `"0 of 1 file diff viewed"`, and `""` with no files; a tick on a file no longer
    there doesn't count.
- [ ] **Step 2: Run** `npx vitest run src/changes`. Expected: FAIL, module not found.
- [ ] **Step 3: Implement.** Nothing here mutates a comment: `commentsAt` returns copies where it changes an anchor.
- [ ] **Step 4: Run** again. Expected: PASS.
- [ ] **Step 5: Commit** `feat: place files, comments and progress for the changes page`.

### Task 7: The Changes page

**Files:** Create `frontend/src/changes/ChangesPage.tsx`, `ChangesFile.tsx`, `changes.css`, `frontend/src/components/SwarmPanel.tsx`,
`frontend/e2e/changes-page.spec.ts`. Modify `frontend/src/workspace/Workspace.tsx`, `useReview.ts`, `ClPage.tsx`,
`frontend/playwright.config.ts`, `frontend/e2e/helpers.ts`.

**Interfaces:** Consumes Tasks 5 and 6. Produces:
- `ChangesPage({ data }: { data: ReviewData })`; `ChangesFile({ data, at, onNext }: { data: ReviewData; at: FileAt; onNext: (() => void) | null })`.
- `SwarmPanel({ reviewId, row, isOwner, onChange }: { reviewId: number; row: ClRow; isOwner: boolean; onChange: () => void })`: the
  whole `<section className="ws-swarm">` from `ClPage`, unchanged in words.
- `useReview`'s `tick` kind gains `"file"`. On a `changes` review `loadResults` asks only for files, comments and ticks.
- `helpers.ts`: `export const PLAIN = "http://127.0.0.1:8792"`; `startChanges(page: Page, cls?: string): Promise<string>` logs in, starts the
  review and waits for the region named `Changed files`.

- [ ] **Step 1: Write the failing e2e**, `test.use({ baseURL: PLAIN, viewport: { width: 1440, height: 900 } })`:

```ts
test("without AI a review is its changelists, files and comments", async ({ page }) => {
  await startChanges(page, "101 102 103 104 105");
  const nav = page.getByRole("region", { name: "Changed files" });
  await expect(nav.getByRole("heading")).toHaveText(["CL 101", "CL 102", "CL 103", "CL 104", "CL 105"]);
  await expect(nav.getByRole("link")).toHaveCount(9);
  await expect(page.getByText("0 of 9 file diffs viewed")).toBeVisible();
  await expect(page.getByRole("region", { name: "driver/uart.c in CL 101" })).toContainText("return -2;");
  for (const word of [/\bthread [A-Z]\b/i, /\bstor(y|ies)\b/i, /\bhazard/i, /\bflows?\b/i, /\bfinding/i, /walk.?through/i])
    await expect(page.locator("main")).not.toContainText(word);
});
```

  More tests in the same file:
  - A line comment, a reply and Resolve work, and survive a reload.
  - Viewed ticks the file, moves to the next one and updates the count; a second user's count is still 0.
  - `logger.c` under 103 shows `lg->level = 1`; under 105 it shows `2` as added and `1` as removed.
  - The address holds the file (`/r/1?file=…&cl=105`); reload and Back return to it. An unknown file or CL falls back to the first file.
  - `/r/1/s/S1` opens the page.
  - The whole-review list shows a comment posted through the API with kind `story`, with "on a story".
  - With ingest failing (`page.route` on the review's detail), the page shows the ingest message and the owner's Re-run button.
  - At 390 px: `sideways(page)` is 0, the file list is above the diff, and picking a file scrolls to its diff.
  - `expectNamed(page)` passes.

- [ ] **Step 2: Run** the spec. Expected: FAIL, no region `Changed files`.
- [ ] **Step 3: Implement the page** to the mockup.
  - Header row: the review's title, workspace name, `viewedText`, and for the owner a Re-run button. No `⋯` menu.
  - Left, sticky and scrolling on its own: per CL a heading, the author's title and body (`descriptionParts`, `Markdown`), its files with
    `+9 −1`, a tick mark on viewed ones, and `SwarmPanel` folded under "Swarm".
  - Right: `ChangesFile`: the file's name, action, Viewed checkbox, Changes / Full file, Stacked / Side by side, then `CodeView` with
    `anns={[]}` on that CL's `before` and `after`, folded with `foldRuns` as `FileDiff` does. A file with no text on either side says
    "This file is empty."
  - Below: "Comments on the whole review": `Comments` with kind `review`, then `elsewhere` threads under "Comments on other things".
  - While running: "Reading the changelists…", with the files as soon as they are listed. A degraded ingest's message shows above the list.
  - Colours, fonts and buttons come from the existing CSS variables and classes. One breakpoint, 760 px.
- [ ] **Step 4: Route to it.** `Workspace` returns `ChangesPage` when `d.mode === "changes"`, after its sign-in and error branches and
  inside the same `AiProvider` and `ViewerContext`. The old-address effect does nothing on such a review.
- [ ] **Step 5: Run** `tsc` (both), `vitest`, build, then `changes-page.spec.ts`, `workspace-pages.spec.ts`, `cl-text.spec.ts` and
  `workspace-legacy.spec.ts`. Expected: PASS.
- [ ] **Step 6: Look at it.** Screenshot desktop and phone beside the mockup, and fix what differs without a reason.
- [ ] **Step 7: Commit** `feat: a review without AI is its changes and comments`.

### Task 8: The landing page and README say what happens

**Files:** Modify `frontend/src/pages/Reviews.tsx`, `README.md`. Test: `frontend/e2e/changes-page.spec.ts`,
`frontend/e2e/landing.spec.ts`.

- [ ] **Step 1: Write the failing e2e.** On `PLAIN`, the start form has no "Design context (optional)" box, says `Will review: 101, 102`,
  and its last hint is "The changes open as soon as they are read." A finished changes review's row shows `done` and no risk or headline.
  On the AI server the box is there and the last hint is "The review opens on its own when the analysis finishes."
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement**, from the picked workspace's `ai`; until the workspace list loads, show the form without the box or a last hint.
- [ ] **Step 4: Update the README.** The opening says a review without AI is its changelists, diffs and comments, and what an AI adds. The
  quick start says the demo opens the Changes page and how to add a model. The headless command is named as the way to see the detectors'
  findings without AI. Document `analysis.without_ai: full` in one line.
- [ ] **Step 5: Run everything.** Backend pytest and `ruff`; `tsc`, `vitest`, build; the whole Playwright suite, split with `--shard`.
  Expected: PASS. A failure is rerun alone before it is called a flake, and reported either way.
- [ ] **Step 6: Commit** `docs: the landing page and README describe a review without AI`.

---

## Not in this plan

- Starting a review still needs the workspace to pass its health checks, compile database included, even without AI. The spec doesn't
  change that.
- Spec §10 items 2 to 4 get their own plans.
