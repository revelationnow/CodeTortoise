# The Guided Read Page, with Animated Scenes: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A review with AI opens as a guided read: what the change does, its batches, and a chapter for each with connected code, why it exists and, where one helps, an animated scene.

**Architecture:** After a review's run ends, a job in the AI pool makes the read (`guided/build.py`), stores it, then makes the scenes.
Python turns the stored read into a page view (`guided/view.py`), used by both the existing HTML report and a new endpoint, so grouping,
highlighting and "what is missing" are worked out once. React draws that view, and plays scenes with the player of `frontend/src/scenes`.
Today's workspace stays as "Explore all code".

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLite, pytest; TypeScript, React 19, Vite 8, vitest, Playwright. No new dependency.

**Specs:** `docs/superpowers/specs/2026-12-24-guided-read-design.md` (§3, §5, §10 step 3) and
`docs/superpowers/specs/2026-12-25-animated-scenes-design.md` (§5, §6, §7, §9 step 3). Look and feel: `docs/design/guided-read-prototype.html`
and `docs/design/scene-prototype.html`.

## Decisions made here

- **The creator's side waits for the next plan:** choosing among three ideas, wishes, confirming, answering reason questions, editing,
  regrouping, sharing a draft. Until then a chapter shows the suggested scene alone, marked "Suggested by AI. Not confirmed by the creator".
  The other ideas are stored for that plan.
- **The server checks scenes without pictures.** The test drew stills in a browser, which a server doesn't have. The scenes design (§7) allows a check of
  the code and the words alone. Task 2 measures whether scenes stay clear that way; if they don't, stop and ask the owner.
- **The read is made without being asked,** once per run, on the calls the review already has for its analysis. `analysis.guided_read: false`
  turns it off. Scenes have calls of their own; `llm.budget.scenes_per_review: 0` turns them off, and no strong model means none.
- **Scenes come after the read,** so nobody waits for them. The page offers them when they are there; it never changes under a reader.
- **After a re-run scenes are made again** with the read. Kept replies make that free while a batch's code is unchanged. So no scene here can
  be older than its read; "Drawn for older code" and versions come with the creator's choices.
- **Explore moves to `/r/{id}/explore`.** Every other old address keeps working. Reviews last run before this keep the old page at `/r/{id}`.

## Global Constraints

- Verdicts, exactly: *copes*, *ignores it*, *side effect*, *unclear*. At most four connected snippets open. At most three questions.
- "This batch has no explanation", with Try again for the owner. "The explanation is ready" is an offer: "The page never swaps under a reader."
- "The model can't hide a check by not mentioning it": every open check of a batch is shown on the page. Checks judged Confirm stay hidden.
- Scene sources, exactly: "From the code", "From the field", "From the creator", "Illustration". Values say "Worked out from the code, not recorded from a run".
- Diff layouts are called **Stacked** and **Side by side**.
- AI text is visible with only the faint edge (`--ai-edge`). Text a person wrote has none.
- Reader-facing text never says thread, story, piece, flow or part (except "CL 104, part"), and shows no internal id (B1, E2, L3, S1).
- No AI-written code runs in a browser; all AI text is shown as text, never as HTML.
- Works at 390 px and 1280 px, in both themes, by keyboard, and with reduced motion. Nothing scrolls sideways but code.
- Without a model nothing changes: the review is its Changes page.
- Automated tests never reach a network model. Only Tasks 2 and 8 use the key, loaded in a subshell; it is never printed, copied or written to a file.
  Only public code goes to the model. The owner sets the money limit; a run that would pass it stops.
- Public repository: generic names, no owner identifiers, no keys, no absolute local paths. Leave `frontend/e2e/strong-review.txt` alone.
- Checks, from `backend/`: `TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider …` and `.venv/bin/ruff check codetortoise tests`;
  from `frontend/`: `npx tsc --noEmit`, `npx vitest run`, Playwright with `TMPDIR` on disk. Never `uv`.
- Branch `guided-read-page`, from `main`. Commit messages end with the attribution lines the session gives.

## Review Focus

1. **A re-run starts while a read or its scenes are being made:** the old read is never stored or shown, and the new run gets its own. Task 3.
2. **The server restarts, or calls run out, half way:** the page says so and the owner can try again; it never says "being written" for ever. Task 3.
3. **A review with one batch, no reasons, or only added or only deleted files** has no empty headings and no broken columns. Tasks 4, 5.
4. **Long names, long lines and 27 places alike** neither widen the page nor hide the odd one out. Task 5.
5. **A comment on a snippet line, a question or a scene's step whose place is gone after a re-run** is still listed, with what it was about. Task 6.

## Files

| File | Responsibility |
|---|---|
| `backend/codetortoise/llm/scene_prompt.py`, `scene_judge.py`, `scenes/check.py` | the rules of Task 1 |
| `backend/codetortoise/llm/chapter_words.py` | the parked gap: a sentence with two claims |
| `backend/codetortoise/guided/making.py` | new: starting, following and restarting a read; its state |
| `backend/codetortoise/guided/scenes.py` | new: which chapters get scenes, and what is stored |
| `backend/codetortoise/guided/view.py` | new: the stored read as page data; `report.py` draws from it |
| `backend/codetortoise/web/app.py`, `pipeline.py`, `config.py`, `llm/ledger.py` | routes, the start after a run, settings, the scenes' allowance |
| `frontend/src/guided/` | new: the page (`GuidedPage`, `Opening`, `Chapter`, `Connected`, `Settle`, `ChapterScene`, `guided.ts`, `guided.css`) |
| `frontend/src/workspace/address.ts`, `Workspace.tsx`, `useReview.ts`, `api.ts` | which page an address opens |
| `frontend/e2e/serve-guided.sh`, `guided.spec.ts`, `fake_llm.py` | browser tests against a fake model |

---

### Task 1: What the first test got wrong

**Files:** Modify `llm/scene_prompt.py`, `llm/scene_judge.py`, `scenes/check.py`, `llm/chapter_words.py`; test `test_scene_ideas.py`, `test_scene_judge.py`, `test_scenes.py`, `test_guided_prose.py`.

**Interfaces:**
- Produces: `checked_ideas(asker, facts, chapter, stills: Stills | None, limit=LIMIT) -> Ideas`; with `None` it makes the same calls, sends no image and adds no note about pictures.

- [ ] **Step 1: Failing tests on what the prompts say.** Both the drawing and the judging system text hold these two rules, from one shared constant each:
  - `ASKED_FOR`: "A call that queues, sends, posts, schedules or starts something has only asked for it. Say that it was asked for or queued, never that it is done, unless a line shown waits for the result. If the order in which the other side gets to it matters, say so under \"confirm\"."
  - `CHOSEN` ends after "a variable's first value, which keeps its \"code\" name"; its clause "what the picture has shown or counted, as a closing step sums it up" goes. `CODE_SAYS` gains: "A closing step that says what came of the lines shown is \"code\" as well."
  - The judge's text also says: "A step whose claim is true but whose source is wrong: give the right source", and its answer gains `sources: list[{id, source}]`.
- [ ] **Step 2: Failing tests on the source.** A judge's answer `{"id": "now 4", "source": "code"}` on an otherwise confirmed step changes that step's source and costs no redraw. `"creator"` and unknown sources are ignored. A step moved to "code" whose act has no running line up to then keeps its old source.
- [ ] **Step 3: Failing test for a wish that changes facts of the field:** the text of a redraw tells the model to check the new viewpoint's start as well: what that actor already has or can do before the change's lines run.
- [ ] **Step 4: Failing tests for the parked gap** (guided read ledger, "S1"): in `chapter_words.py`, "else", "other" or "except" limits only the claim of its own clause. `"No other caller checks it, and nobody frees the buffer"` has its second claim checked on its own. Every existing case in `test_guided_prose.py` keeps its result.
- [ ] **Step 5: Implement; run the four files and all `test_guided_*`.** Expected: pass. The example scene in the prompt still has no problems and right sources.
- [ ] **Step 6: Commit** `fix: a queued call isn't told as done, closing steps have the right source, and each clause's claim is checked`.

### Task 2: A short paid retest (needs the owner's limit)

**Files:** Modify `lab/scene_trial.py` (`--no-stills`; `--limit` in dollars, which the owner sets); results stay outside the repository.

- [ ] **Step 1:** `--no-stills` passes `stills=None`. Test: no browser is started, and every other output is the same shape.
- [ ] **Step 2: Choose by rule:** the three changes with faults (`freertos-kernel-a50edad0`, `freertos-kernel-543558ba`, `rocksdb-677ec6f6` with its wish), and the first two spares never run, from two projects. Write the choice down before the run.
- [ ] **Step 3: Run** with `--no-stills` in a new results folder. Kept chapter texts are reused.
- [ ] **Step 4: One fresh reviewer** who hasn't seen the prompts judges every step, value and field sentence as in the first test (true, misleading, false, wrong label), and says of each scene whether its picture is clear.
- [ ] **Step 5: The bar.** No false claim. No queued or started thing told as done. Wrong labels at most 2 in 100 (first test: 26 of 742). Every shown scene but at most one is clear without the check having seen it. Otherwise stop, report to the owner and wait.

### Task 2b: an author's claim is held against the code (added 2026-12-26, approved by the owner)

The first retest failed: 22 of 346 claims were false. In one change the author's message was wrong and the code that shows it wasn't given to the AI; in another a tally left out an entry without saying so.

- [ ] Facts gain "background code": functions that the author names, and every place that writes or reads what the change touches, from the whole code base.
- [ ] The chapter prompt, the scene prompt and the judge treat what an author says about the code as a claim, and hold it against that code. A tally names exactly what it counts.
- [ ] A chapter can hold up to 2 `disputes`, where message and code disagree. The reader sees each as an open question. Tasks 4 and 5 show them on the page.
- [ ] Second paid retest: lwIP, RocksDB and two changes never tried, for at most $2.55. Task 2's bar holds.

### Task 3: A read is made after each run

**Files:** Create `guided/making.py`, `guided/scenes.py`; modify `pipeline.py`, `services.py` where the server starts, `config.py`, `llm/ledger.py`, `web/app.py`, `guided/blobs.py`; test `test_guided_making.py`, `test_guided_scenes.py`.

**Interfaces:**
- Produces: `making.State(state: Literal["off","old","waiting","making","ready","failed"], why: str, scenes: Literal["none","making","ready"])`;
  `making.state_of(svc, rid) -> State`; `making.start(runner, rid, user) -> bool`; `making.after_restart(store) -> int`.
- `guided/scenes.py`: `class ChapterScene(BaseModel): batch: str; scenes: list[Scene]; rows: list[list[Row]]; best: int; none_because: str; notes: list[str]`;
  `make_scenes(asker, read, facts: dict[str, ChapterFacts]) -> list[ChapterScene]`. Blobs `guided_state`, `guided_scenes`.
- Settings: `analysis.guided_read: bool = True`, `llm.budget.scenes_per_review: int = 12`. Ledger: `SCENES = ("draw_scenes", "check_scenes")`, counted against that number and against neither other budget.
- Routes: `GET /api/reviews/{rid}` gains `guided: State`; `POST /api/reviews/{rid}/guided` (owner) starts one, 409 while one is being made or the review runs.

- [ ] **Step 1: Failing tests on the state.** A full run with a model and `guided_read` on: "waiting" while it runs, "making" right after, "ready" once stored. No model, a changes run, or the setting off: "off". A review last run before this: "old". Grouping failed: "failed", with the reason in `why`. State lives in the store, not in the job list.
- [ ] **Step 2: Failing tests on the job.** It runs in the AI pool, so another review of the workspace isn't held up. Two starts at once make one read. A run that ends while an older read is being made leads to a second read, and the older one is never stored. `after_restart` turns "making" into "failed: interrupted by a restart". A failure of the read never changes the review's own status.
- [ ] **Step 3: Failing tests on scenes.** Chapters by a model only, widest reach first, until three have a scene or fewer than four of the allowance's calls are left. "None" is kept with its reason. No strong model: no call. A scene call that fails leaves the read ready. `rows` are those of `scenes.check.rows`. Scenes are stored only for the read they were made for. State goes "ready/making" then "ready/ready".
- [ ] **Step 4: Implement; run the new tests, `test_guided_*`, `test_pipeline`, `test_web*`, the ledger's tests.** A run drops both new blobs with `guided_read`. Existing tests that count strong calls set `guided_read: false`.
- [ ] **Step 5: Commit** `feat: each run of a review is followed by its guided read and scenes`.

### Task 4: The read as page data

**Files:** Create `guided/view.py`; modify `guided/report.py`, `web/app.py`; test `test_guided_view.py`, `test_guided_report.py`.

**Interfaces:**
- Produces: `view(read: GuidedRead, scenes: list[ChapterScene]) -> ReadView` and `GET /api/reviews/{rid}/guided -> ReadView` (404 unless ready). `ReadView`: `headline`, `whole`, `systems`, `passes`, `batches: list[BatchRow]` (title, changelists with "part" and author's words, files, reach line, why line), `chapters: list[ChapterView]`, `notes`.
- `ChapterView`: `key`, `title`, `why` (reasons with quotes, and what is not said), `before`, `now`, `rewritten`, `groups` (changed-code rows, their open places with verdict and text, folded places by shape, the unlike ones first), `also`, `questions`, `to_check`, `unknown`, `untested`, `changes` (files with this batch's lines and where the others are), `scene | None`, `source`.
- A code row: `{old, new, text, mark, cl, marks: [{from, to, n}]}`; `n` joins a cause's expression to the places it reaches.
- `key` is made from the chapter's content (as `report._Chapter.key`), so ticks and comments find it again.

- [ ] **Step 1: Pin the report.** Store the HTML of the report for every fixture read as it is now; a test compares.
- [ ] **Step 2: Failing tests of `view`** on the demo changelists 101 to 105: the batches in order with their rows; batch 1's connected places with the right expressions marked on both sides; every open check of the reading in exactly one of a connection, `also`, `questions`, `unknown` or `untested`; no Confirm check anywhere; every changed line in exactly one chapter's `changes`.
- [ ] **Step 3: Failing tests on the edges:** one batch; no reasons ("No reason given."); only added and only deleted files; a chapter with `source: "none"`; an opening row whose batch has no reason says "No reason given" instead of nothing; no internal id in any text of the view.
- [ ] **Step 4: Move** the grouping, highlighting and missing-reason logic from `report.py` to `view.py`; the report draws from the view. Expected: Step 1's pages are byte for byte the same, but for the new "No reason given" rows, which are pinned anew.
- [ ] **Step 5: Commit** `feat: the guided read as data for a page, shared with the report`.

### Task 5: The page

**Files:** Create `frontend/src/guided/*`; modify `api.ts`, `workspace/address.ts`, `workspace/Workspace.tsx`, `workspace/useReview.ts`, `workspace/ReviewMenu.tsx`; test `guided.test.ts`, `address.test.ts`; create `e2e/serve-guided.sh`, `e2e/guided.spec.ts`; modify `e2e/fake_llm.py`, `playwright.config.ts`.

**Interfaces:**
- Consumes: `ReadView`, `State`.
- Produces: `Place` gains `{ kind: "guided" }` at `/r/{id}` and `{ kind: "whole" }` moves to `/r/{id}/explore`; `/r/{id}/b/{n}` opens the page at batch `n`.

- [ ] **Step 1: Failing tests on addresses.** `guided` off: `/r/{id}` as today. "old": today's workspace. "waiting", "making", "failed": the Changes page with one line ("The explanation is being written." or "The explanation failed: …" with Try again for the owner). "ready": the guided read. `?view=graph`, `#map`, `#checks`, `/s/…`, `/f/…`, `/cl/…`, `/i/…`, `/walk/…` open Explore as before. Each page links to the other.
- [ ] **Step 2: Failing test: no swap.** A reader on Changes when the read becomes ready sees "The explanation is ready" and a Show it button; the page changes only on the press, and an open comment draft survives until then. The same for "Animated scenes are ready".
- [ ] **Step 3: Build the page** in the order of the design's §5.1 and §5.3, in the prototype's look: opening, batches, systems, then chapters. On a wide screen lines join a marked expression to the places it reaches, drawn again on resize, fold and theme change; on a phone snippets stack and matching highlights carry the same number. Existing `CodeView`, `Markdown`, `AiText` and `Comments` are used where they fit.
- [ ] **Step 4: Browser tests** (`serve-guided.sh`, fake model answering reasons, batches, chapters and opening for the demo changelists): the four batches; following batch 1's result to a caller; folds "more like this" with the unlike first; a failed batch shows its plain changes; no page error and nothing wider than the screen at 390 and 1280 px in both themes; the whole page by keyboard. Existing specs run with `guided_read: false`, unchanged.
- [ ] **Step 5: Look at it** at both widths and themes, beside the prototype; put what differs in the report.
- [ ] **Step 6: Commit** `feat: a review with AI opens as a guided read`.

### Task 6: Settling, comments, reading progress

**Files:** Modify `web/app.py`, `store.py`, `guided/view.py`, `frontend/src/guided/*`, `changes/changes.ts` (`elsewhere`), `reading/plan.ts`; test beside each, and `e2e/guided.spec.ts`.

**Interfaces:**
- Comment `anchor_kind` gains `"batch"` (`{key, title, text}`) and `"scene"` (`{key, act, step, text}`). Tick kind gains `"batch"` (the chapter's `key`).

- [ ] **Step 1: Failing tests on marks.** "Looks right" marks all checks of a question or an "Also affected" row through `/checks/marks`; Explore shows the same mark, and a mark made there settles it here. A question without checks has no such button.
- [ ] **Step 2: Failing tests on comments.** Any snippet line takes one; on a changed line it belongs to the changelist that last wrote it and shows on that changelist's diff. "Ask the author" and "Raise a problem" open one at the snippet a question cites, else on the batch, starting with the question's words; under "Why this change exists" there is "Ask the author" too. Resolving offers "Looks right" and doesn't press it.
- [ ] **Step 3: Failing tests on what is gone.** After a re-run, a comment whose line, batch or step isn't there is listed at the end under "Comments on other things", with the text it was about; one on a scene says "On an earlier drawing". The Changes page and Explore list the new kinds as well.
- [ ] **Step 4: Failing tests on progress and the end.** "Mark as read" is the reader's own and goes to the next unread batch. The end of the page lists open questions, "Also affected" rows and comments awaiting an answer, each a link. "Post summary link" sends the headline and what is still open.
- [ ] **Step 5: Implement, run, commit** `feat: settle questions, comment anywhere and keep track of reading in the guided read`.

### Task 7: Scenes in the chapters

**Files:** Create `frontend/src/guided/ChapterScene.tsx`; modify `scenes/ScenePlayer.tsx`, `scenes/scenes.css`, `guided/guided.css`, `e2e/fake_llm.py`, `e2e/guided.spec.ts`; test `scene.test.ts`.

**Interfaces:**
- `ScenePlayer` gains `onStep?: (side: Side, step: number) => void` and `at?: { side: Side; step: number }`.

- [ ] **Step 1: Failing browser tests.** The scene stands after "Why this change exists" and before Before and Now; it doesn't start by itself; "Suggested by AI. Not confirmed by the creator" stands with it, and its sentences to confirm under "Is this right? The code doesn't say". A chapter without one shows nothing, not even the reason.
- [ ] **Step 2: Failing tests on comments:** "Comment on this step" keeps act, step and sentence, and shows as a mark on the step; opening the thread goes to that moment.
- [ ] **Step 3: Failing tests on fitting in:** Stacked or Side by side is remembered in the browser; the app's own classes and the scenes' don't change each other (the scenes page's tests still pass, and a screenshot of Explore is the same); two scenes on a page have separate ids, and starting one pauses the other; the player's code loads only with a chapter that has a scene; reduced motion goes step by step.
- [ ] **Step 4: Implement, run, look at both widths and themes, commit** `feat: animated scenes open the chapters that need one`.

### Task 8: The whole thing on a real change

- [ ] **Step 1:** Settings and the read described in `README.md` and `tortoise.yaml`'s example: what is sent, how many calls, how to turn each off.
- [ ] **Step 2:** On the lab's public libgit2 review, within the owner's limit: a run with the real model, through the app. Record calls, tokens, cost, how long the read and the scenes took after the run ended, and what failed.
- [ ] **Step 3: A fresh reviewer who hasn't seen the change** uses the page at phone and desktop size and says, for each batch: what it did before, what could go wrong, what they would ask, and where they got stuck. A second one checks every scene step and value against the code.
- [ ] **Step 4:** Whole backend suite, ruff, tsc, vitest, all browser tests, then the whole-branch review.
- [ ] **Step 5: Stop.** Show the owner the running page and the numbers. Merge only when they say so.
