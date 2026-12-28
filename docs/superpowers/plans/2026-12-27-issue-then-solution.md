# Issue, Then Solution: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A review with AI opens on one screen that tells reviewers the issue and then the solution of each batch, with animation, code and call stack, and tells possible problems to the creator alone, before it is shared.

**Architecture:** The chapter call returns an issue, a solution and ranked points in place of before, now and questions; a scene's Before act shows the issue and its Now act the solution; code adds the call paths.
`guided/slides.py` turns the stored read into slides, and one function on the server leaves out of every answer what only the creator may see. React draws the slides in a new `frontend/src/slides/`, which reuses the comments, drafts and diff code of `frontend/src/guided/` and replaces its long page.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLite, pytest; TypeScript, React 19, Vite 8, vitest, Playwright. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-27-issue-then-solution-design.md`. Look and behaviour: `docs/design/review-views-prototype.html` (version 8; `?role=creator` for the creator's side).

## Decisions made here

- **`ReadView` and the HTML report stay** for the `guided-read` command, with the new texts under "The issue" and "The solution"; their questions are filled from the `fix` and `check` points.
- **The read's version goes up.** A read stored before is "old": its review opens on Explore until it is run again, as today.
- **A call path is a list of node ids made by code;** the model only names its id, as with facts.
- **The creator's marks have a table of their own,** by the point's content, so they survive a re-run that finds the same thing.
- **Draft is one column on the review, `shared_at`.** Everything a non-owner may read goes through `sharing.py`, which lists the fields a reviewer gets. A field nobody listed stays hidden.
- **What people decide lives in tables of its own** (points, scenes), never in the read's blobs, which each new read replaces.
- **The new page's data has its own address, `/slides`,** so that the old page works until Task 6 removes it.

## Global Constraints

- A title is at most 60 characters, a topic's `what` and `hit` at most 2 sentences and 220 characters each, a batch's short name 22; a scene has 3 to 6 steps an act of at most 90 characters, and at most 4 values.
- Kinds of a batch, exactly: `fix`, `new`, `changed`, `cleanup`. Kinds of a point, exactly: `fix`, `check`, `reason`, `note`; at most 3 a batch come from the model.
- The first topic is called "The issue" (fix) or "The need" (new), the second "The solution". "Suggested by AI. Not confirmed by the creator." stands with a scene until it is confirmed.
- A reviewer's browser never receives a finding, an open check, a verdict, a point or what became of one.
- "The model can't hide a check by not mentioning it": for the creator every open check of a batch stands in a point or under "more places to look over". Checks judged Confirm stay hidden.
- The page fits 1280×720, 1440×900 and 390×760 without scrolling, in both themes. Start, Next and Back have one place and size on every desktop slide and Start has Next's.
- Next never skips an unread topic. Nothing starts to play by itself.
- Reader-facing text never says thread, story, piece, flow or part (but "CL 104, part") and shows no internal id. AI text is shown as text, never as HTML.
- Without a model nothing changes: the review is its Changes page.
- Automated tests never reach a network model. Only Tasks 4 and 11 use the key, loaded in a subshell; it is never printed, copied or written to a file. Only public code goes to the model. The owner sets the limit; a run that would pass it stops.
- Public repository: generic names, no owner identifiers, no keys, no absolute local paths. Leave `frontend/e2e/strong-review.txt` alone. Stage files by name.
- Checks, from `backend/`: `TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider …` and `.venv/bin/ruff check codetortoise tests`; from `frontend/`: `npx tsc --noEmit`, `npx vitest run`, Playwright with `TMPDIR` on disk. Never `uv`.
- Branch `guided-read-page`. Commit messages end with the attribution lines the session gives.

## Review Focus

1. **A reviewer opens an old link to a finding, or an address of the API by hand:** no finding comes back, and the page says who can see it. Task 8.
2. **A re-run while the creator is settling points, or after sharing:** settled points that still hold stay settled, "I'll fix it" opens again when the code still has it, and a shared review stays shared. Tasks 7, 8.
3. **A batch with no reason, no scene, only deleted files, 30 files, or a function name of 80 characters** still fits the screen, with nothing cut off that can't be opened. Tasks 5, 6.
4. **A line that runs in old code whose function is gone or renamed** shows the old function and says when its path isn't known. Task 3.
5. **Someone is reading or writing a comment when a new explanation arrives, or the creator shares:** nothing moves and the draft is kept. Tasks 6, 9.

## Files

| File | Responsibility |
|---|---|
| `backend/codetortoise/guided/model.py`, `llm/chapter_prompt.py`, `llm/chapter_answer.py`, `llm/batches.py`, `llm/opening.py` | the new texts, their limits and checks |
| `backend/codetortoise/llm/points.py` | new: the independent look at all points |
| `backend/codetortoise/guided/stacks.py` | new: call paths to the functions a scene can run |
| `backend/codetortoise/llm/scene_*.py`, `scenes/model.py`, `scenes/check.py`, `guided/scenes.py` | one scene a batch, tied to issue and solution, with paths |
| `backend/codetortoise/guided/slides.py`, `guided/served.py` | new / changed: the page's data, by role |
| `backend/codetortoise/points.py` | new: what became of the creator's points |
| `backend/codetortoise/web/sharing.py` | new: draft, share, and what a reviewer's answers leave out |
| `frontend/src/slides/` | new: `SlidesPage`, `Overview`, `Slide`, `Topics`, `Stage` (picture and bar), `DiffPane`, `StackPane`, `order.ts` (Next and Back), `types.ts`, `slides.css` |
| `frontend/src/scenes/` | the picture as a component without controls |
| `frontend/src/guided/` | keeps `useGuided`, `state`, `talk`, `anchors`, `diff`, `text`; its page files go |

---

## Step 1: the AI's part, and its paid test

### Task 1: Issue, solution and points in a chapter

**Files:** Modify `guided/model.py`, `llm/chapter_prompt.py`, `llm/chapter_answer.py`, `llm/chapters.py`, `llm/batches.py`, `llm/opening.py`, `llm/scene_prompt.py` (it quotes before and now), `guided/view.py`, `guided/shapes.py`, `guided/settling.py`, `guided/report.py`, `lab/scene_trial.py`, `tests/scripted_llm.py` (the browser tests' fake model answers with it), `frontend/src/guided/types.ts`, `end.ts`, `Opening.tsx`, `Chapter.tsx`; test `test_guided_chapters.py`, `test_guided_prose.py`, `test_guided_batches.py`, `test_guided_view.py`.

**Interfaces:**
- Produces, in `guided/model.py`:
  `class Topic(BaseModel): title: str; what: str; hit: str = ""; cites: list[str]`;
  `class Point(BaseModel): key: str; kind: Literal["fix","check","reason","note"]; title: str; what: str; hit: str; ask: str = ""; cites: list[str]; checks: list[str]; places: list[str]; cl: int | None = None`;
  `point_key(chapter: Chapter, p: Point) -> str`, from the paths and texts of the code it cites (for a reason: the changelist and what is asked), never from its kind or the model's sentences; two alike get "-2";
  `Chapter` gains `kind: Literal["fix","new","changed","cleanup"]`, `issue: Topic | None`, `solution: Topic | None`, `points: list[Point]` and loses `before`, `now`, `questions`; `Batch` gains `short: str`; `GuidedRead` loses `whole`. `Chapter.lost` holds `"issue"` or `"solution"`.

- [ ] **Step 1: Failing tests on the answer.** A complete answer gives all fields. A title of 61 characters or a third sentence is asked for once more, then cut at its last whole sentence (a title at its last word). `cleanup` may have `issue: null`; any other kind without one is asked for again, then shown without. A fourth point is dropped, and its checks stay open. A point that cites nothing, or a `reason` point by the model, is dropped. A side-effect or unclear connection that no point names is still in `connections`. Code adds `reason` points from `guided/gaps.py` and from `disputes`, beyond the three.
- [ ] **Step 2: Failing tests on honesty.** An issue that tells a cause no reason or old code supports ("users complained") is refused by the rule that today refuses a reason in `now`. An issue is in the past tense and cites old code (a `before` snippet) or a reason; one that cites neither is asked for again. All existing cases of `test_guided_prose.py` keep their result, run on `issue` and `solution`.
- [ ] **Step 3: Failing tests on the prompt.** It says: the issue is told as what the old code did and whom that hurt, never as what the change does; the solution answers that same issue; a point is `fix` only when the code shown proves the harm; each point's `ask` is one question. It still holds rules 1 to 15.
- [ ] **Step 4: Failing tests on short names:** at most 22 characters, unique in the read; a missing or long one becomes the title's first whole words that fit.
- [ ] **Step 5: Implement; report and `ReadView` show "The issue" and "The solution"; pin the report anew; run `test_guided_*`.** Raise the read's version.
- [ ] **Step 6: Commit** `feat: a chapter tells the issue, the solution and what the creator should look at`.

### Task 2: An independent look at the points

**Files:** Create `llm/points.py`; modify `guided/build.py`, `llm/ledger.py`; test `test_guided_points.py`.

**Interfaces:**
- Produces: `check_points(asker: Asker, chapters: list[Chapter], facts: dict[str, ChapterFacts]) -> list[str]` (changes `Chapter.points` in place, returns notes). Ledger purpose `check_points`, counted with the read.

- [ ] **Step 1: Failing tests.** One call for the whole read, with each point beside the code it cites; no call without points. A point judged false goes, and a note says so. `fix` becomes `check` when the look doesn't confirm that the code shown proves it; `check` never becomes `fix`. A point it leaves out is asked for once more, then becomes `check`. When the call fails, every `fix` becomes `check`.
- [ ] **Step 2: Implement; run; commit** `feat: a second look decides which points are proven`.

### Task 3: One scene a batch, with its call paths

**Files:** Create `guided/stacks.py`; modify `scenes/model.py`, `scenes/check.py`, `llm/scene_prompt.py`, `llm/scene_ideas.py`, `llm/scene_judge.py`, `llm/ledger.py`, `guided/scenes.py`, `guided/facts.py`, `frontend/src/scenes/scene.ts`, the samples in `frontend/src/scenes/samples` that pass the new limits; test `test_guided_stacks.py`, `test_scenes.py`, `test_scene_ideas.py`, `test_scene_judge.py`, `test_guided_scenes.py`.

**Interfaces:**
- `guided/stacks.py`: `class Frame(BaseModel): name: str; path: str; line: int | None` (the line of the call to the next, or None in the last); `class Stack(BaseModel): id: str; side: Side; goes_on: bool; included_by: str = ""; frames: list[Frame]`; `goes_on`: the search for callers stopped there; `stacks_to(facts: FactSet, src: Sources, functions: list[str], side: Side, most: int = 3) -> list[Stack]`. It reads the calls of `facts_before` or the new facts, not the impact graph, whose edges keep one version's lines. `ChapterFacts` gains `stacks: list[Stack]`.
- `Run` gains `stack: str = ""`; `ChapterScene` becomes `{batch, point: str = "", key, scene: Scene | None, rows, stacks: list[Stack], none_because, notes}`; `key` is made from its topic and the texts of the lines it rests on.
- `draw(asker, facts, chapter, point: Point | None = None) -> ChapterScene`; `redraw(asker, facts, chapter, scene: ChapterScene, wish: str) -> ChapterScene`.

- [ ] **Step 1: Failing tests on paths,** on the demo changelists: the shortest path from a caller outside tests that nothing calls, or that is an entry point, to the function; each frame's line holds a call of the next; recursion ends; at most 8 frames, with the middle folded into "3 more"; no known caller, as behind a function pointer: one frame. The old side has the old version's calls and lines, also where a caller's file wasn't parsed; a caller at the edge of `caller_hops` sets `goes_on`. A header's line names an including source file, a build file's has no stack.
- [ ] **Step 2: Failing tests on the scene's checks:** 7 steps in an act, 91 characters or 5 values are problems; a running line outside the last function of its stack is one; an unknown stack id is one. An act may run lines of several functions, each with its own stack (`rebase_alloc`, then `git_rebase_free`). A batch of kind `fix` or `changed` must have both acts; `new` may lack Before. Both acts use the same layout.
- [ ] **Step 3: Failing tests on prompt and judge.** The prompt gives issue and solution and asks for one scene whose Before ends in what the issue says and whose Now takes the same example through the new code. The judge gets both texts and answers `shows: {before: bool, now: bool}`; a false one is an objection like any other.
- [ ] **Step 4: Failing tests on which batches:** each of kind `fix`, `new` or `changed`, widest reach first, while four calls are left (draw, look, and once more each after faults); then "fix" points likewise. `cleanup` gets none and costs no call. Scene calls are counted for each run, as the read's are. `scenes_per_review` stays 0 in the code and is 48 in the example settings.
- [ ] **Step 5: Implement; run the five files, `test_guided_making`, `test_scene_trial`; commit** `feat: one scene a batch shows its issue and its solution, with the calls that lead there`.

### Task 4: The paid test (needs the owner's limit; suggested $5)

**Files:** Create `lab/story_trial.py`, reusing `lab/scene_trial.py`'s `Budget` and its transport; test `test_story_trial.py`; results stay outside the repository.

- [ ] **Step 1:** `story_trial.py DATA RID OUT --limit DOLLARS [--first]` makes the read and its scenes on a copy of a data folder, stops before a call that could pass the limit, and writes one page with every text, point, quote, step, value and path. `--first` ends after the first batch. Tests with a scripted model: it stops at the limit; the source folder isn't written.
- [ ] **Step 2: Run `--first`** on the lab's public libgit2 review; compute the cost of the rest from it; go on only if the total stays within the limit.
- [ ] **Step 3: Two fresh reviewers,** who see neither prompts nor prototype, judge every sentence, step, value and path: true, misleading or false.
- [ ] **Step 4: The bar of the design's §7.** Write result, calls and cost into the ledger.
- [ ] **Step 5: Stop.** Show the owner the page, the cost and what failed.

## Step 2: the reviewer's side

### Task 5: The page's data

**Files:** Create `guided/slides.py`; modify `guided/served.py`, `guided/settling.py`, `store.py`, `web/app.py`; test `test_guided_slides.py`, `test_guided_served.py`.

**Interfaces:**
- `slides(read, scenes, role: Literal["creator","reviewer"], people: People) -> SlidesView`; `People {reviewed: dict[str, list[str]], points: dict[str, PointMark], marked: set[str], unjudged: list[UnjudgedRow], scenes: dict[str, SceneMark]}`, filled from the store by `served.py`; points' and scenes' marks are empty until Tasks 7 and 10.
- `SlidesView {role, headline, systems, passes, batches: list[Slide], files: dict[str, FileAt], stray: list[FileRow], notes}`;
  `Slide {n, key, title, short, kind, changelists, files: list[FileRow], reached: list[Reached], issue: TopicView | None, solution: TopicView | None, scene: SceneView | None, reviewed_by: list[str], points: list[PointView] | None, more: More | None}`;
  `PointView {key, kind, title, what, hit, ask, lines: list[LineAt], checks, scene: SceneView | None, state, by, said, again: bool}`; `More {rows: list[AlsoRows], unjudged: list[UnjudgedRow], look: list[str], unknown: list[UnknownRow]}`;
  `Slide.key` is made from kind, issue, solution, quotes and changed code only, so nothing a reviewer can't see ends their mark; `kept_in`, the ticks and the batch comments' anchors accept it;
  `TopicView {name, title, what, hit, quote: str, by: str, inferred: bool, lines: list[LineAt]}`; `LineAt {path, side, line, says}`; `Reached {label, path, line, how, rows, folds}`.
- `GET /api/reviews/{rid}/slides` answers a `SlidesView` for the asker's role. Kept answers are kept by role, and renewed by stamps on `read_ticks` and the marks' tables as well (`_STAMPED` in `store.py`). `Store.all_ticks(rid, kind) -> dict[str, list[str]]` gives everyone's. `points` and `more` are None for a reviewer.

- [ ] **Step 1: Failing tests** on the demo changelists: batches in order; every changed line in exactly one slide or `stray`; `reached` has every place of the batch and no verdict or model's text; a topic's `name` by kind; a quote's `by` ("CL 104" or a person); a batch without explanation has files and `reached` only.
- [ ] **Step 2: Failing tests on the reviewer's answer:** marker words put in each finding, check, verdict, dispute, point and note of the read appear nowhere in its bytes. The two roles have different tags, and neither gets the other's kept answer.
- [ ] **Step 3: Failing tests for the creator:** every open check of the batch is in exactly one point or in `more`; points in the order fix, check, reason, note, and within one kind by harm as the model ranked them.
- [ ] **Step 4: Implement; run; commit** `feat: the review as slides, for reviewers and for its creator`.

### Task 6: The page for reviewers

**Files:** Create `frontend/src/slides/*`, `frontend/e2e/slides.spec.ts`; modify `scenes/ScenePlayer.tsx`, `guided/GuidedHome.tsx`, `workspace/ReviewMenu.tsx`, `workspace/reviewMenu.ts`, `workspace/shortcuts.ts`, `api.ts`, `web/app.py`, `store.py`, `e2e/fake_llm.py`; delete `GET /guided`, the page files of `guided/` and `e2e/guided.spec.ts` once what they cover is covered here; test `order.test.ts`, `slides.test.ts`.

**Interfaces:**
- `order.ts`: `type Spot = { batch: number | null; topic: number }`; `nextOf(v: SlidesView, at: Spot): { to: Spot; first: string; second: string }`; `backOf(v, at): Spot | null`.
- `scenes/Picture.tsx`: `Picture({ scene, side, t }: { scene: Scene; side: Side; t: number })`, taken out of `ScenePlayer`, which uses it.
- Tick kind `batch` is what "Looks good" sets; `Slide.reviewed_by` tells all who did.

- [ ] **Step 1: Failing unit tests on order:** overview, 1.1, 1.2, 2.1 … overview; a batch with one topic; a batch without explanation; Back is the exact reverse; the two lines of Next as in the prototype.
- [ ] **Step 2: Failing browser tests,** against the fake model's four batches: the walk through every topic by Next alone; the places of Start, Next and Back; no scrolling page at the three sizes and in both themes, at every topic and moment; the moving line in view and lit at each moment, an old line in the issue and a new one in the solution; Play by button, picture and Space; reduced motion.
- [ ] **Step 3: Failing browser tests on the diff:** the function in the header at the reading line; opening 5, 10, all, and closing; the file rebuilt exactly when all is open; Stacked or Side by side kept over a reload; Full size and what Next does there; "Code this change reaches" with a caller; the call stack for each moment, a click on a name, the split by mouse and by keys.
- [ ] **Step 4: Failing browser tests on talking:** a comment on a new line, an old line and a topic; replies, edit, delete, resolve; a draft that survives slides, a reload and a new explanation; Ask AI on a line, a topic and a function as an `@tortoise` comment, as `components/Explain.tsx` does today; "Comments" on the overview with those whose place is gone.
- [ ] **Step 5: Failing tests on many batches and long things:** 12 batches at 1280 px show numbers but for the current one; a function name of 80 characters and 30 files; no scene: the diff at full height and "No animation".
- [ ] **Step 6: Build it to the prototype's look; the ⋯ menu holds Changes, Explore all code, Swarm… and today's items.** Compare each screen with the prototype at the three sizes, and note what differs.
- [ ] **Step 7: Commit** `feat: a review opens on one screen, issue first and then its solution`.

## Step 3: the creator's side

### Task 7: What became of a point

**Files:** Create `backend/codetortoise/points.py`; modify `store.py`, `web/app.py`, `guided/model.py`, `guided/slides.py`, `guided/build.py`; test `test_points.py`.

**Interfaces:**
- Table `point_marks(review_id, key, state, user, at, text, PRIMARY KEY(review_id, key))`, state `fixing | fine | asked`; table `reasons_given(review_id, cl, user, at, text)`. Marks go by `point_key` (Task 1). `Reason.source` gains `"creator"`, and `Reason` gains `by: str = ""`.
- `PUT /api/reviews/{rid}/points/{key}` `{state, text}` and `DELETE` (owner). `PUT /api/reviews/{rid}/reasons/{cl}` `{text}` (owner) stores the creator's answer and queues that changelist's batches for new texts.

- [ ] **Step 1: Failing tests.** `fine` also marks the point's checks, and `DELETE` takes back only those it marked. After a re-run: the same code keeps `fine`, also when the point's kind changed; `fixing` becomes open with "Still there after your last change"; a point that is gone takes its mark with it. `asked` makes a comment by the creator at the point's line with the text they saw.
- [ ] **Step 2: Failing tests on reasons:** the answer stands word for word, under the creator's name, as the issue's quote; it joins the reasons after they are found, not the changelist's text, so reasons and batches aren't asked again; of the chapters only those of that changelist are; the opening and the points' check are asked once more; it survives a re-run.
- [ ] **Step 3: Implement; run; commit** `feat: a creator settles points and gives missing reasons`.

### Task 8: Draft, share, and what reviewers never receive

**Files:** Create `web/sharing.py`; modify `store.py`, `web/app.py`, `services.py`, `llm/tortoise.py`, `llm/ondemand.py`, `guided/settling.py`, `pages/Reviews.tsx`; test `test_sharing.py`, `test_web.py`, `test_tortoise.py`.

**Interfaces:**
- `reviews.shared_at`; the migration sets it on every existing review; a review without AI gets it when made. `POST /api/reviews/{rid}/share` (owner).
- `for_reviewer(kind: str, answer: dict) -> dict` keeps listed fields only, for the review itself and the list of reviews (`risk`, `headline`), `events`, `reading`, `overview`, `board`, `stories`, `story`, `names`, `neighbours`, `design-context`, `comments`, `ticks`, `locate` and `ai`. `/findings`, `/checks/*`, `/ai/calls`, `/ai/requests.zip`, `/points/*`, `/locate?finding=` and `/explain` of a finding answer a reviewer 403 "Only the review's creator sees this."
- `reviews.findings_open: bool`: set by the migration, cleared by the next run; while set, a review shows everyone what it does today.

- [ ] **Step 1: The failing test that matters:** a review in which every finding, check, cause, verdict, point and AI note holds the word `MARKER`. As a reviewer, every route of the app that takes a review or a comment id, of every method, is called, from the app's own list of routes so that a new one can't be forgotten, and `GET /api/reviews` and the event stream as well: no answer holds `MARKER`. As the creator, they do. The same with `without_ai: full`, and with `guided_read: false`.
- [ ] **Step 2: Failing tests on drafts:** others get 403 with "Not shared yet" and the creator's name from every one of those routes, and the review in the list with that mark; sharing opens it; a re-run doesn't close it; a review without AI, and one from before, is open.
- [ ] **Step 3: Failing tests on old and new threads:** a thread by people on a finding of an older run stays, as "On something only the creator sees", without title, check key and AI replies; a new one on a point is the creator's alone. A review made before shows everything until it is run again.
- [ ] **Step 4: Failing tests on the AI and Swarm:** `_anchor_context` and `_anchor_brief` in `llm/tortoise.py` give findings, checks and earlier replies only in a thread that the creator alone can see. A question on a line, topic or function never gets them, whoever asks, since everybody reads the answer; the same for stored explanations of flows, files and stories; the summary for Swarm holds the headline, reviewed batches and open comments, and no point.
- [ ] **Step 5: Implement; run the whole backend suite; commit** `feat: a review is a draft until it is shared, and findings go to its creator alone`.

### Task 9: The creator's page

**Files:** Modify `frontend/src/slides/*`, `workspace/Workspace.tsx`, `workspace/useReview.ts`, `workspace/FindingPage.tsx`; test `order.test.ts`, `slides.test.ts`; create `e2e/creator.spec.ts`.

- [ ] **Step 1: Failing browser tests:** the creator lands on their points, with the count, in the order of harm; Next goes through points and then "more places"; the four kinds with their buttons; I'll fix it, Fine as it is with a sentence and Undo; writing a reason and the batch's new issue, offered and not swapped in; Ask the reviewers; a group of places settled with one press, and Explore agreeing.
- [ ] **Step 2: Failing browser tests on sharing:** the question when points are open; "See what reviewers see"; a second person sees "Not shared yet", then the reviewer's side without one word of a point; an old finding's address says "Only the review's creator sees this"; Explore with code, files, call graph and maps, without the texts, and without empty tabs or headings where they were.
- [ ] **Step 3: Failing browser tests while it is made:** progress, the reason questions as soon as they are known, Skip.
- [ ] **Step 4: Build it; compare with the prototype's creator side; commit** `feat: the creator hears first what could go wrong, and shares when ready`.

### Task 10: The creator and the animations

**Files:** Modify `store.py`, `guided/scenes.py`, `guided/making.py`, `web/app.py`, `llm/ledger.py`, `frontend/src/slides/Stage.tsx`; test `test_guided_scenes.py`, `e2e/creator.spec.ts`.

**Interfaces:** `PUT /api/reviews/{rid}/scenes/{key}` `{do: "use" | "remove" | "undo"}`, `POST …/scenes/{key}/redraw` `{wish}` and `POST …/points/{key}/scene` (owner; 202, then an event). Purposes `redraw_scene`, `draw_point`, at most 20 a review. Table `scene_marks(review_id, key, state, user, at, drawn, before)`, state `used | removed | redrawn`, `drawn` and `before` the scenes as JSON; `key` is `ChapterScene.key`, so a new read keeps what the creator chose while its lines are the same.

- [ ] **Step 1: Failing tests:** "Use this" puts the creator's name in place of "Suggested by AI. Not confirmed by the creator."; a wish gives a second version, says what changed, and "Undo" brings back the first; a redraw that fails its check says why and keeps the old one; a re-run that changes one of the scene's lines ends its confirmation; "Show it" on a point; no calls left: said so, and the rest still works.
- [ ] **Step 2: Implement; run; commit** `feat: the creator confirms, changes or removes an animation`.

## Step 4: the whole thing

### Task 11: On a real change

- [ ] **Step 1:** `README.md` and the example settings: the two sides, sharing, what is sent, calls and how to turn each off.
- [ ] **Step 2: Walk the table of the design's §8** in the running app, row by row, and record where each thing is. A row without a place stops the task.
- [ ] **Step 3:** Within the owner's limit (suggested $5): a run of the public libgit2 review through the app; calls, cost, minutes until the text and until the animations were there.
- [ ] **Step 4: Two fresh readers** who haven't seen the change, one as reviewer and one as creator, use the page at desktop and phone size. The reviewer says for each batch what was wrong and how it is solved; the creator what to fix first. Both say where they got stuck.
- [ ] **Step 5:** Whole backend suite, ruff, tsc, vitest, all browser tests; then the whole-branch review.
- [ ] **Step 6: Stop.** Show the owner the running page and the numbers. Merge only when they say so.
