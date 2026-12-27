# Guided read: a review as batches of related changes, explained — design

Status: approved by the owner 2026-12-24.
Mockups: `docs/design/guided-read-prototype.html`, `docs/design/changes-page-prototype.html` (hand-written text).
"Owner" marks what the owner decided. "Proposed" marks a call made here, open to correction.

## 1. Intent

Owner's words:

- "There is still a lot of friction for most users to make proper use of this. The explainers are too basic and don't
  dive deep enough … and feel like a narrow view of the changes." "It shouldn't feel challenging to engage with the
  reviews."
- "It has to start with the change lists and provide explainers with connected code snippets about what is changing and
  what are potential side effects."
- "When one change covers several changelists, the changes should be categorized for things that go together and the
  file sets should be shown in batches accordingly."
- "In the absence of AI the users should just get the set of changes and options to leave comments etc, the non-AI part
  seems to be the one that creates the most friction in the system today."

**Goals**

1. A reviewer who half knows the code can say what it did before, what it does now and who is affected, by scrolling
   one page.
2. A reviewer needs no invented vocabulary: only changelist, batch, file, comment and question.
3. A creator gets a useful draft for no more effort than today, and can correct it in place.
4. With no AI, the page is a plain changes-and-comments review.

**Non-goals:** new detectors; replacing Swarm's approval; a new diff viewer.

**Anti-goals:** rule-written prose posing as explanation; another layer added beside the old ones; confident text on
wrong facts.

## 2. Approaches considered

| | What it is | Why not / why |
|---|---|---|
| A. Deepen in place | Keep threads and stories, write better text in each | The reader still has to learn and navigate the tool's structure |
| **B. Guided read** | One page: batches, then a chapter per batch with connected code | **Owner's choice.** Leans on a capable model |
| C. Question list | The review is a few questions | Fast, but teaches only what a detector flagged |

For chapters, the owner chose batches of related changes over one chapter per changelist.

## 3. Two modes

| Review has | Page |
|---|---|
| No AI configured | **Changes** (§4) |
| AI configured | **Guided read** (§5) |
| AI configured, but one batch's explanation failed | Guided read; that batch shows its plain changes and "This batch has no explanation", with Try again for the owner |
| AI configured, but batching failed | Changes, with one line saying the explanation failed and Try again for the owner |

A weak-only setup gets the guided read, checked by the same rules; more batches may fall back to plain changes.
Opening a review while AI is still writing shows Changes at once, and offers "The explanation is ready" when done. The
page never swaps under a reader.

## 4. Changes: the page without AI

- Left: changelists in order, each with the author's description and its files.
- Right: the diff of the chosen file, with line comments, replies, resolve, and a private Viewed tick.
  A file changed by two changelists appears under each, with that changelist's diff and its own tick.
- Comments on the whole review at the end. Comments whose place this page doesn't show (an old story, check or finding,
  or a file no changelist touches) are listed there too, with what they were about, so a re-run without AI hides none. Swarm links and the owner's Swarm actions stay on each changelist.

- "Post summary link" posts the review's title, its changelists and the link.
- Old addresses into stories or checks open this page.

Not shown: threads, stories, flows, checks, hazards, findings, walk-throughs, maps, concerns, rule-written text.

Proposed: a review with no AI runs only the stages this page needs: ingest, Swarm read and the diff. It skips compiling
and analysis, so it opens sooner and can't be marked "degraded" for a stage nobody sees. The headless
`codetortoise review` command still runs the full analysis and prints its findings.

**The cost:** without AI, nobody using the web app sees what the detectors found.

## 5. Guided read: the page with AI

### 5.1 Opening

1. A headline saying what the whole change does, and a paragraph of two to four sentences.
2. **The batches.** "Five changelists, in four batches." Each row has a plain title, its changelists with the author's
   words, its files, and its reach in one line; a changelist whose first line only names a merge is introduced by its next
   line that says something (R37). Code adds one line "Why: …" from the batch's confirmed reasons, when it has one (§5.6:
   its first trigger, else what went wrong, else how it came about). The changelist that wrote most of the batch's changed
   lines gives it; when that one has none, the line names the changelist it comes from. The model that writes the opening
   is given no reasons and tells none (R58).
   When no batch has a reason, one line above the rows says so for all of them; a row's most prominent line is its first
   side effect, or how many questions it leaves, as a link to it (R18, R19). Of a side effect it shows the first sentence.
   A batch whose author's message the code contradicts has the link "Is the message still right?" as well.
3. **How this code works, and where the batches land.** Three to six parts of the system, what each does, what passes
   between them, and which batches change them.

### 5.2 Batches

- A batch holds changes that serve one purpose. It can span changelists, and one changelist can be split between
  batches; its row then says "CL 104, part".
- Every changed function, declaration and other changed file is in exactly one batch. Whatever the model leaves out goes
  in a last batch, "Other changes". The server enforces this; nothing is dropped.
- Order: a batch comes after the ones it depends on; otherwise the batch with the widest reach first.
- A file with changes in two batches appears in both. Each shows its own hunks, and says where the others are.
- When a later changelist rewrites an earlier one's lines, the chapter shows the final code and says so ("103 set 1; 105
  makes it 2"). Each hunk names its changelist.

### 5.3 A chapter

1. Title, changelists, files, the author's words, then **Why this change exists** (§5.6).
2. **Before** and **Now**: how it behaved, how it behaves, in terms a caller would notice.
3. **Connected code.** The changed code on the left. On the right, the code it affects, joined by lines from the exact
   expression that causes the effect to the exact expression that receives it. On a phone they stack, and matching
   highlights replace the lines. Under each snippet, one or two sentences open with a verdict: *copes*, *ignores it*,
   *side effect* or *unclear*. *Ignores it* is only for a caller that discards a result which could tell of the effect.
   Places about which nothing was said are never open: they fold, one row for each cause, under the changed code (R20).
   Where a change only removed lines, the lines that are gone are marked and joined. A long comment in a snippet is cut
   like any other long stretch ("20 more lines").
   What the numbers mean is said once on the page.
4. At most four connected snippets are open. The rest fold into "27 more like this", with those unlike the open ones
   shown first, whose fold says what is known of them: they are reached by other changes in the batch, or use the same
   changed code in another way. Every fold in a box of code opens in place, and the focus goes to the first line it held.
   A line's number and sign stay in sight while its code scrolls sideways.
5. **Also affected.** Every open check of this batch that no question or snippet covers, one line each with a Looks right
   button, folded by shape when many are alike. This holds for every kind the reader sees today (hazards, callers not
   updated, results, readers, other targets, code not analysed). The model can't hide a check by not mentioning it.
   A high or medium finding that no model has judged appears here as "Not judged", instead of hidden as Confirm.
   When no chapter holds it, it is listed at the end of the page. "No test" and "ask the author" checks go under item 7.
   Rows alike stand under one line that says what they have in common and settles them all with one press, saying how many
   (R35). Only rows with the same handling share a line: one that says something else stands before it, by itself, and
   only rows that say the same are "more like this". Of more than nine that say different things eight are in sight, and a fold
   says "5 more places". A line for
   more than two functions names two and says how many more there are. The analysis knows that a place reads a field the change now writes, not that it is the same object's; the rows
   and their line say only that, and all of them are behind the line's fold.
6. **To settle.** At most three questions, each with Looks right, Ask the author, and Raise a problem.
   **Worth checking**, under it: at most two pointers to code the model wasn't shown and that decides something here. They
   say where to look, never that something isn't there.
7. **Not known**: at most two reasons, meanings or intents that the changelist's description leaves unsaid and code can't
   answer; then one line on the changed functions no test calls directly, three by name and the rest folded.
   Looks right stands wherever checks do: here and under a connected snippet too.
8. **All changes in this batch**: its full diffs, folded, with line comments as in §4 (R41). Three unchanged lines stand around
   every change; the others fold and open like on the Changes page, as far as the file's text can be had. Above a stretch
   stand the functions it changes, where they are known, and its changelist, where that isn't the one of the stretch above. Lines
   that another batch adds or removes stand there too, marked as changed in another batch: a removed one with its old number, and
   side by side on the left. They aren't counted in this batch's lines. Stacked or Side by side is one choice with the Changes page's. Only what is opened is
   fetched and drawn, a few hundred lines at a time.
9. **Mark as read**, private to the reader, which moves to the next batch they haven't read, and after the last one to the
   end of the page. It lasts over a re-run while the batch says and changes the same. **Comment on this batch** is beside it.
   How many batches are read stands in the page's bar, which stays in sight on every screen (R28), and leads to their list.

Comments can be left on any snippet line. On a changed line, the comment belongs to the changelist that last wrote it and
shows on that changelist's diff too. On unchanged code, it belongs to the file's final text and shows wherever that line
is shown. A comment keeps the words it was about; when its line, batch or drawing is gone, or the line says something else
now, it is listed at the end of the page under "Comments on other things" with those words. What a reader is writing is
kept for the session, here and on the Changes page: over folds, other pages, a reload and a new read. When its place here is
gone, it waits at the end under "Comments you haven't sent", until it is sent or discarded. The Changes page has the same list
for a line or a file that is gone; a line that says something else now never takes over what was written on it.

A chapter whose prompt was cut has a fold, "What the AI wasn't shown when it wrote this", that lists it, each thing once (R36).

**The end of the page** first has "Not judged": the high and medium findings that no model has judged and no chapter holds. One
with a check has Looks right there; one without is settled in Explore. How far a changed header reaches is told in files that
include it. Then comes a list to work through (R40): every row of the page with an open check, each a link to it, with its batch's
number, under a heading that says how many there are. Side effects and unclear places are first, with a check or without (R34), then
what wasn't judged, questions, with the messages the code contradicts ("Is the message still right?") among them, and comments awaiting
an answer. "Also affected" and the rest are in one fold, whose row says how many
of each. Rows alike are one line, linked to their group in the chapter (R35). The author can be asked from here too; a question or a place
that was asked about says so at its row, with a link to the comment, which isn't listed again. Once every batch is read it says
"You've read all 7 batches. 12 things are still open." "Nothing is left open." stands there only when no check on the page is open, no question, contradicted message, side effect or unclear place
is, and no comment awaits an answer (R24).

The owner also gets the existing Swarm "Post summary link" action, whose text becomes the headline and what is still open, by
the same rule: every row and every comment, the ones in the fold too. One table of cases, `backend/tests/guided_open.json`, holds the
page and the server to it. It first shows the exact text and the Swarm review it goes to, with Post and Cancel. What is posted is what was
shown, and only there: if either changed in between, the owner sees the new one instead. An `@name` in what a model, the code or an
author wrote notifies nobody, and no such words make a link: the text has a space there, before it is shown. A second summary for the same Swarm review is asked about
in the same place (R27). It records no verdict: approval stays in Swarm.

### 5.4 Questions and checks

A question rests on one or more existing checks and has no state of its own: it is settled when all its checks are marked.
"Looks right" marks them all, with the same shared mark as today's "Looks fine", so Explore always agrees. It names everybody
who marked one; while some are open it says how many are done; "Reopen" says when it takes back others' marks too. "Ask the
author" and "Raise a problem" open a comment box right under the button that was pressed, in the chapter or at the end of the page,
and nothing scrolls (R39). The box says which line the comment goes on, with a link to it. For a question that is the changed line with
most of what it names in code, else the line of the place or the side effect it rests on, or the batch when it cites none the
chapter shows. The comment then stands under the question and at its line. Resolving it (anyone can, as today) offers "Looks right"
but doesn't press it. A model
question that rests on no check has no "Looks right"; it is settled once it was asked about and all of that is resolved. So is an author's
message that the code contradicts, which rests on no check either.
A place judged *side effect* or *unclear* that rests on no check has a mark of its own, with the same buttons, shared by
everyone (R34). It goes by what the read says of the place: a new read that says the same keeps it, one that says something
else opens the place again, and its mark goes when that read is stored. Explore has no such marks, so it doesn't list these places. *Copes* and *ignores it* without a
check are not open.
"Why this change exists", or the line saying no reason is given, has "Ask the author" too, and so has a place judged *side
effect* or *unclear*, at its marked line (R25): there the box begins with the verdict's words and "Is that meant?" (R29). While a
comment that asks about something open is unresolved, "Asked, waiting for an answer" stands beside its buttons, and it stays
open. After "Looks right" that goes, and the comment is still listed as awaiting an answer (R30). The box says what posting does: it is a
comment on that line, and the author sees it when they open the review (R26). Checks a model judged Confirm stay hidden and never reach a prompt.

### 5.5 What happens to today's workspace

It stays reachable as **Explore all code**, unchanged, for AI reviews. Old addresses keep working. `/r/{id}` opens the
guided read. Reviews made before this keep the old page until re-run. Once the guided read has proved itself, a
separate decision can remove parts of Explore.

### 5.6 Why this change exists

Added 2026-12-25, after the owner judged the first trial: "The motivation behind the change is not clear. How did the
developer know that a change was needed, who complained and what, or what realization from the dev triggered it."

Every chapter that has a reason opens with it, before Before and Now; one without any says so in one line after them,
with what the author would be asked (R18). It answers four things, each only when a source does:

- **What triggered it:** what made somebody act now: a bug, a complaint, a request, a change elsewhere that this one
  follows, a finding, or something the author says they realized. A purpose given for somebody else's change is the
  trigger of the parts that bring it in.
- **Who noticed:** the person, team or project the source names.
- **How it came about:** the older change or circumstance that made the old code wrong. It never counts as a trigger: it
  doesn't tell how anybody came to know (R59).
- **What went wrong before,** or would have. A stated rule that the old code broke counts.

Each answer is one sentence with the source's own words under it, quoted exactly; the server checks that the quote is in
the source and shows the whole sentence around it. A second, independent call then judges each answer against that
sentence and the description. A reason it doesn't confirm, or leaves out twice, isn't told; one whose wording it doesn't
confirm is shown as the source's own words alone (R57). The sources are the changelist's description and, later, the
creator's answer. A reason read only from the change itself (a comment, a new test) is shown apart, as "Inferred from
the code". Nothing else is a reason: what the code does is never offered as why somebody wanted it.

Under the reasons, code says what a description leaves open about the chapter's own parts, unless the change explains
itself: "Not said: what triggered it, or who noticed.", then what the creator would be asked. It says only what is
known to be unsaid. A trigger for some of those parts leaves "what triggered the rest of it", and "who noticed" isn't
missing when a confirmed passage of any kind names them. With several changelists, each has its own line that names
it. A question to the same author that an earlier batch asks already isn't asked again: the chapter says "Asked in
batch 1", a link. A chapter without any reason from a person's words says "No reason given."; a line can also say
that a description gives one only for other changes in it, or that it may give one that couldn't be confirmed. The
list of what the creator would be asked marks a reason that is "for part of the change" only. Later a chapter has an
"Ask the author" button there, which opens a comment. A quote is the author's whole sentence when that is
shorter than 200 characters; one that begins in the middle of a longer sentence starts with "...".

## 6. The creator

1. Starts a review as today: changelists, with an optional "What is this change for?" (the existing design context).
   **While the review is being built, the creator is asked for the reasons that are missing.** Each changelist's description
   is checked for the things of §5.6 as soon as it is read, and at most two questions per changelist appear on the
   build's page, each with a box and Skip. They name what the change is about, and say what was already found. A change
   that explains itself, such as a typo, gets none. Without AI nothing can judge a description, so there is one plain
   question per changelist: "What made you change this?"
   Nothing waits for an answer. It can be given or edited later from the review, and renews only the chapters it belongs
   to. An answer is shown as it was written, with the name of whoever wrote it; the AI may connect it to the code, never
   reword it. A skipped question leaves "No reason given." for the readers. A link in an answer stays a link: it isn't read.
2. With AI, the review opens as a **draft** only the owner can see. Without AI there is no draft: it is shared at once.
3. On the draft, every AI sentence block can be edited in place, and "Not known" items have an Answer box. An answer
   shows with the owner's name.
4. The creator can rename, merge and reorder batches, and move a changelist's part to another batch.
5. **Share** makes the review visible to the people who can see it today. It is available even when the explanation
   failed.

"The owner" is the workspace owner, the only person who can start a review today. Changelist authors may be other
people: they join once it is shared, and "Ask the author" mentions them by name. An answer or edit is signed with the name
of whoever wrote it, and only a changelist's description is called the author's words.

**After sharing** the owner can still edit, answer and regroup, and changes are live at once. A re-run is live too, with
no return to draft; the page then says "Updated since the owner last checked it" until the owner confirms.

**Regrouping** keeps every sentence that is still about the same code. Chapters whose contents changed are marked "Written
for the old grouping", with one button to rewrite them (it shows the number of AI calls). The owner's grouping survives
a re-run; new changes go in the batch they are most linked to, else in "Other changes".

Edits and answers survive a re-run while the code they describe is unchanged. Otherwise the new text is used, and the
owner sees the old edit beside it to restore or drop. Edited text loses the AI edge. The Rewrite menu
acts on the guided read's blocks; anyone in the review can use it, as today, except on text a person wrote. Saving the
design context offers to rewrite the read, showing the number of calls, and never does it unasked.

## 7. How the explanation is made

The analysis pipeline stays. Stories and threads remain internal working units; the guided read doesn't name them.

| Step | Model | Given | Returns |
|---|---|---|---|
| 1. Batch | strong | Each part of the change with its first changed lines, links between them, changelist texts, design context | Batches of ids, with titles; rules set the order |
| Reasons, once, before step 1 | strong | Changelist texts, each part with its first changed lines | Per changelist: reasons with exact quotes and the parts they belong to, and what to ask the creator |
| 2. Explain, once per batch | strong | Old and new code of its changes, code of the affected callers and readers, call arguments, return values handled, open checks, changelist texts, design context | The chapter's parts |
| 3. Open | strong | The finished chapters, components and the calls between them | Headline, paragraph, system picture |

The parts are the pieces (`pieces.py`; a piece never spans two changelists) and what no piece holds. Stories are given as
groups made by a program, a hint that step 1 may split.

Rules:

- **The model never writes code.** It picks from numbered snippets and links the server offers; the server cuts the
  code and draws the lines.
- Every part cites facts it was given. An invalid part is asked for once more with the reason, then dropped alone.
  A passage, a connection or the opening's text loses only its last sentence when that is its one fault, claims too much
  about all code, and can't limit what stands before it. The page says when something was left out.
- A style slip never discards a true part: it is retried once, then kept.
- "Nobody", "never" and "always" need a fact that covers them, otherwise the text says "in the code this review has read".
  A fact about callers or readers leaves tests out, as the listed places do, so the text says "outside tests" too.
- A place in a function of up to 40 lines is given with the whole function, a comment is never cut in the middle of a
  sentence, and a changed declaration keeps the comment above it. These go first when a prompt is too long.
- The opening's paragraph names the most serious risk the chapters found, in words as strong as theirs and no stronger.
- When a prompt is too long, far callers are cut first, then near ones. The batch's own old and new code is cut last,
  and the chapter says what was left out.
- An unchanged batch reuses its chapter on a re-run.
- With no strong model, the weak one does all three steps.

**Cost:** one call per batch plus four, and at most one retry each (the check of the reasons is asked again only for the
entries it left out; a sentence that is only too long is kept, and is no reason to ask again in any step, R38), so 40 calls at worst
for 6 batches. The read has an allowance of its own, `llm.budget.read_per_review` (40 calls by default), counted for each run of the
review (R42): neither it nor the analysis, whose limit counts all runs together, takes a call from the other, and a re-run always
gets a read. Trying again within a run goes on counting. At most 12
batches; smaller ones join "Other changes". Chapters are written widest reach first, so if calls run out, the least
important batches are the ones showing plain changes. Story accounts, thread names, the introduction and the design text
are no longer generated on a new run, since the read replaces them; Explore shows its existing fixed text there.

**New facts needed:** old bodies of changed functions; the arguments at each affected call; and a rule that a literal
argument can't meet a simple numeric condition (it says nothing in any other case).

## 8. Defects to fix first

- Excerpts of changed code are cut at the old file's line numbers (`impact.py`: the before pass sets the line first).
- Walk-throughs follow a path that the call's literal argument rules out (`walks.py`).
- Hidden Confirm checks are counted and quoted in the introduction prompt.
- The overview says "no comments yet" when a story has comments.

## 9. Constraints

Existing owner decisions stand: AI text is always visible with only a faint edge; claims cite facts; design context
never changes what is flagged; everything is usable on a phone. The repo is public: fixtures and examples use no owner
identifiers.

A reader who comes back to the page asks for the read again, and a large change has 100,000 changed lines. So the server makes the
answer once and keeps those of a few reviews; the store stamps, in the transaction of the change, what it is made from: the read with
its scenes, the boards and changed files, and the findings. The browser names what it has (`ETag`), and gets nothing, and draws
nothing, while that is still so. Who may have it is asked each time, before that, and nothing in it depends on who asks.

**Decisions this replaces for the guided read:** the outline as main navigation, one-line flow rows, and the overview's
order from the 2026-11-02 spec. They still hold inside Explore.

## 10. Order of work

1. **Changes page and the §8 fixes.** Removes the no-AI friction on its own.
2. **Batches and chapters as data,** tried on one real change with a real strong model. **Stop here and look** at how
   many chapters come out right, thin or wrong before building the page. The owner names the change and the model, and
   confirms the code may be sent to it; public libgit2 code from the lab is the default. The owner judges the result.
   Going on needs no false statement in any chapter, and most of them teaching something the diff alone doesn't.
   Added 2026-12-25: the reasons (§5.6) and the creator's questions as data, shown in the report, then a second trial with the
   changelists' full descriptions. The first had only their titles.
3. **The guided read page,** desktop and phone, with the creator's questions during the build (§6).
4. **The creator's draft:** edit, answer, regroup, share.

Each step gets its own plan and can ship alone.

## 11. How we know it works

- The demo changelists 101–105 give the four batches in the mockup, and batch 1 names all three affected functions.
- Every changed line of every fixture is in exactly one batch.
- On one real change, someone who did not write it reads the page, then says what it did before, what could go wrong,
  and what they would ask. This is the test that matters; the rest are guards.

## 12. Left to the builder

Component and file names, schemas, prompt wording, how the lines are drawn, animation, exact limits within those above.
