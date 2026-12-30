# Issue, then solution: a review that fits the screen — design

Prototype: `docs/design/review-views-prototype.html` (version 8; the owner, 2026-12-27: "this is the right direction"). Its texts, animations,
example values and AI answers are written by hand. Where this document is silent about look or behaviour, the prototype decides.

Replaces §5.1 to §5.4 of `2026-12-24-guided-read-design.md` (the long page) and §4 and §6 of `2026-12-25-animated-scenes-design.md`. The rest of both
stays: how batches, reasons and facts are made, what is checked, and what a scene is.

## 1. Intent

The owner: "The main purpose of this tool is to help the reviewer review it, they need to be told what the original issue or reason for adding the
new changes is, once they understand that, then they can be shown how the changes help either fix the issue or add new support. If there are issues
with the new changes that should be given to the review creator, not the reviewers of the change."

And of the page before it: "I don't think anyone is going to read such a long document. It should be within the browser viewport and not require
scrolling."

**Goals**

1. A reviewer who half knows the code can say, for each batch, what was wrong or missing and how the change answers it, without leaving the slide.
2. The creator hears of possible problems first, alone, while they can still fix them.
3. The page never scrolls. Panels inside it may: the diff, a long list, a long thread.
4. One way forward. Next never skips anything unread, and never moves.
5. Nothing the product does today is lost (§8).

**Non-goals:** a new analysis, language or version control system; a verdict in place of Swarm's; editing batches by hand (a later plan, §10).

**Anti-goals:** AI findings in front of reviewers; an invented reason; an animation that is wrong; controls far from what they control; buttons that move.

## 2. Approaches considered

| | What it is | Trade-off |
|---|---|---|
| **A. Extend today's chapter and scene** (chosen) | The chapter call also writes the issue and the solution as short parts and ranks its concerns. A scene's Before act is the issue, its Now act the solution | Keeps every check there is on texts and scenes. The prompts change, so they need a new paid test |
| B. A new writer beside the old one | Separate calls for the reviewer's story and the creator's findings | Cleaner prompts, about twice the cost, and two texts on one batch that can disagree |
| C. New page, old texts | Only the page changes | No cost, but the texts are too long, don't start from the issue, and mix findings in |

The owner chose the page itself step by step, through eight prototypes.

## 3. The page

One screen: a row of tabs (Overview, then one per batch), and under it the overview or a batch's slide. It fits at 1280×720 and above. At 820 px and less
a slide has three tabs, Explanation, Animation and Code, with the controls at the bottom.

**Overview.** Headline; the parts of the system with the batches that change them; for each batch its issue or need in one line; Start. Start has
exactly the place and size of Next.

**Slide.** Left: the batch's topics, one open at a time. Right: the animation, with one bar on top of it (moments, Play, Back, Next), and below it the diff,
then the call stack in a split that can be dragged.

- **Next** goes topic by topic, then batch by batch, then to the overview, and names where it leads. **Back** is its reverse. Once the reader has reviewed every batch, a batch leads to the overview, not to another that is done.
- Coming back to a batch by its tab or from the overview, a reviewer finds the topic open that they were at.
- Play is by the button, the picture or Space. Nothing starts by itself. With reduced motion it goes moment by moment.
- The diff holds every file of the batch, and follows the animation. A file's header names the function of the line that was gone to, and once the reader scrolls that of the first line under it, with **Who calls it?** beside; between functions it names none. The answer is for the version that line is of, and its first sentence names the function and says "in the old code" where that is the old one. It opens where it covers neither the line that runs, nor the header it was asked from, nor the header on top: under its own header, else over it, else in the widest place beside them. Where it has no room it scrolls inside itself: **Close** stays, and its lower edge fades while there is more. Once its header is out of sight it goes away, and its button brings it back. Unchanged lines
  open by 5, 10 or all, and close again. Stacked or Side by side is remembered. Full size enlarges the diff in place; Next then leaves full size.
  The panel's bar stands at its foot, so its buttons are in one place in every batch; there **N files** lists the files and changed functions, and leads to them. Its first entry is "Code this change reaches: N places", which leads there.
- A line, old or new, takes a comment or a question to the AI. A topic has Comment and Ask AI; a function has Ask AI.
- **The call stack** shows how the code got to the line now running, with names, arrows and places. A name leads to its line.
- **A caller or a function of the call stack outside the batch** opens in the same panel, at its line, under the batch's files, with "Back to file:line". It says "not changed in this batch" or "not changed in this review". A file that nobody changed is there to read: it takes no comment and no question to the AI. What has no known line, or whose file can't be had, is no button and looks like none.
- **Code this change reaches:** below the batch's own files in the diff, folded, stand the unchanged callers and readers the analysis found, by function,
  with what each does with the result, as far as rules can tell; what is outside the change and near it first, the places of one function in one row that opens, each with its line and what it does. These are facts. No verdict stands there: a verdict is a finding (§5).

**Many batches.** There are at most 12, as today; small ones join "Other changes". With more than 8, tabs other than the current one show only their number and
mark, with the title on hover and to a screen reader. The overview's list scrolls inside its panel when it must.

## 4. The reviewer

Each batch has two topics:

1. **The issue**, or **The need** when nothing was wrong but something was missing or had to follow: a title, at most two sentences on what the old code did, at
   most two on whom that hurt, and the changelist's own words as a quote. The animation runs the old code until it fails or stops short.
2. **The solution**: a title, what the change does, what is different for users of the code, and "Does this solve the issue?". The same picture, with the
   same things in the same places, runs the new code.

By kind of change:

| Kind | First topic | Animation |
|---|---|---|
| Fix | The issue | The old code fails; the new code doesn't |
| New ability | The need | The request stops where support ends; then it goes through. With no old code at all, only the solution's |
| Changed or removed behaviour | The issue or the need, as the description says | Both work; the difference is marked |
| Clean-up, typo | The issue, when the code or somebody says one | None. "No compiled code changes." or "Behaviour should stay the same." |

**Where a reason comes from.** Only from the description, the creator's answer, or, marked "Read from the code. The description gives no reason for this part.",
the change itself. Quotes are exact; code checks them, as today. When nobody says why, the topic says what the old code did and that no reason was given.

**Looks good** marks the batch as reviewed, with the reviewer's name, for everyone to see. The mark goes when the issue, the solution, a quote or the changed
code is another after a re-run, and never because of something only the creator sees. Leaving a batch by Next marks nothing. The overview counts "3 of 7 reviewed" for the reader.
The change's creator has no **Looks good** and isn't asked "Does this solve the issue?": they have nothing to approve. A mark of theirs from before counts for nobody.

**Your N comments**, at the topics, counts all that the reader has said on the batch, on its topics, on its lines and in answers; each press leads to the next.

**No findings.** A reviewer's browser never receives AI or rule findings, open checks, verdicts, risk ratings, the creator's points or what became of them, on this page or
any other. The server lists what a reviewer gets, and leaves out the rest:

- **Explore** gives a reviewer the code, files, changelists, call graph, maps and the course of flows. The AI's and the rules' texts there (stories' accounts, effects, severities, headlines, the
  design overview's prose) speak of risks throughout, so they are for the creator.
- This holds for every review whose analysis runs after this change, also without AI (`without_ai: full`) or without a guided read; those are shared at once and open on Explore. A review last run before keeps
  showing what it shows until it is run again.
- **Older threads on a finding** keep what people wrote. After a re-run a reviewer sees them as "On something only the creator sees", without the finding's words and the AI's replies. New threads on a point are the creator's alone.
- A reviewer can still ask the AI anything. It isn't given findings, nor threads the reviewer can't see. Explanations that are stored for everyone never rest on findings.

**Post review to Swarm** sends, after showing the exact text: the headline and the open comments of the person posting. No verdict, and nothing of who reviewed, for only the creator posts.
As today only the workspace's owner can post, so others don't see the button.

## 5. The creator

The creator is the workspace's owner, as today the only person who can start a review.

**Draft.** A review with AI is a draft until the creator shares it. Others who open it read "Not shared" and the creator's name, and it is marked so in the list of
reviews. **Share with reviewers** is always available, also when the explanation failed. With points still open it asks once: "Still open: 2 to fix. 6 you said you’d fix. Reviewers won’t
see any of it. Share anyway?" Promises alone make it ask only when one is of kind Fix. A review without AI is shared at once. Reviews made before this are shared. A re-run doesn't take a shared review back; its creator can, with
**Stop sharing** in "⋯": reviewers read "Not shared" again, also on a page that is open, as soon as it asks the server for anything or they return to it, and their comments are there when it is shared again. The question before sharing begins with
what is written and not sent, and also counts batches without an explanation (R69). Animations that nobody confirmed are no question: a line under the button says at how
many reviewers will read "Not confirmed by the creator" (R74).

**The creator's side** is the same page with other topics, called points. Overview: "2 to fix, 5 to check, 1 reason missing", most harmful first. **Start with** and **Continue with** lead to
the first open point in that order: Fix, Check, Reason, other places, and within a kind by batch. From there Next goes in the order of the batches and skips nothing unread. A point has a title, what
happens, whom it hurts, the lines, and for some an animation.

| Kind | When | Buttons |
|---|---|---|
| **Fix** | The code shown proves that something goes wrong | I'll fix it, Fine as it is, Ask AI |
| **Check** | It may go wrong; what decides it isn't shown, or only a person can say; or the description says something the code contradicts | the same |
| **Reason** | The description doesn't say why | Write the reason, Nothing to add |
| **Note** | Good to know; nothing to do | Fine as it is |

- **I'll fix it** is a promise, not a thing done: the point isn't struck through, and the overview and the batch's tab count it by itself ("2 to fix"; beside open points of kind Fix "2 you’ll fix"). It isn't open work of the reading, so it doesn't stop "Continue". After a re-run it is gone if the code no longer has it; otherwise it is open again and says so.
- **Fine as it is** settles it, with an optional sentence why, which stands in the box again when it is undone and pressed once more. It also marks the checks the point rests on, as "Looks fine" does today, so Explore agrees.
- **Write the reason** goes into the batch's issue under the creator's name, word for word, and renews that batch's text.
  It stands there at once, for the creator and for reviewers, also on pages that are open, whatever becomes of the model. When it is taken back it goes at once too. An issue that was
  written with it still says so until it is written anew; when that can't be done, its creator is told at the point, on the overview and at the issue: "Batch 3: its issue was written with a reason
  that you took back. Reviewers still read that text. Try again, or run the review again, to have it written without it." That goes by the answers that the text was written with, word for word, whatever else is answered in the batch; so an answer that was changed is told in the same way.
- **An answer or a decision never replaces another that its creator hasn't seen.** The server refuses it; the page shows the other one above what is written, which is kept, and they decide again. One that comes while they write, at a point or on what reviewers see, stands there too.
- **What anybody writes on a comment** that is deleted meanwhile, an answer or an edit, stays where it is: "This comment was deleted. What you wrote is still here." It can be posted as a comment of its own or given up. Was the page shut meanwhile, the list of comments has it under "Not sent yet", to copy.
- **What reviewers see** says so in the line that has the two sides, steadily, and in another colour, so that it can't be taken for one's own points. **Your points** leads back to the point one came from. "Go to it" is only a visit: from there the overview and the tabs are one's own again.
- **Where a reason is written**, the page says that the question is shown with it. A point's title and body name the same missing thing, and a question that several batches could ask is asked in the one whose texts clearly tell more of it, else where most of the changelist’s lines are.
- **Ask the reviewers** (in the point's menu) turns a point into an ordinary comment by the creator, for the rare point they want an opinion on.
- **"Reviewers aren’t told of this. They read: “…”"** stands at a point that a sentence of the issue or the solution goes against, with **Write it again…** beside it, and "The animation they see ends with: “…”" where its last step does. At a point that its creator has put to the reviewers it is "Reviewers read: “…”". A text that the creator had written again and shown is never changed for a point; they only get this line. It is left out while the point is "Fine as it is".
  - While the box is open the sentence stands above it, in the place of the point's question. The box asks what the text should say instead, since a wish that tells of the point is refused. A refusal says why and that, at the point where the wish was made and at no other.
  - Nothing is put in place at a point: "A new text is ready. Go to it" leads to the text, where "Show it" and "Undo" are.
  - On a phone the line stands before whom the point hurts, so that it is in sight.
- **Edit the text…**, first in the ⋯ of an issue or a solution, lets its creator correct it by hand, in its place: a title of at most 60 characters and a text of at most 440. It needs no model and costs no call.
  "Save" puts it in place for everybody at once, "Undo" brings back the text before. Everybody reads "Edited by NAME" under it, and nowhere does it pass for the AI's.
  - Nothing replaces it unseen. When the batch is explained anew the new text waits ("A new text is ready", "Show it"). Only when the code was changed does the new one stand: "The code was changed, so your text was
    replaced.", with "Put mine back". Where the new explanation has no such text, the creator reads the same in its place and on their overview. The server refuses an edit of a text that is another by now; the page shows that one above the draft, which is kept.
  - It rests on the reasons that the text before rested on and that are still given. The lines at points stay for the sentences that it left word for word.
- What no point covers (other open checks, "not judged" findings, "worth checking", "not known", untested functions) stands last in the slide as "12 more places to look over", in the groups of today's
  "Also affected", what can be decided on first, more than three of a kind as one row that opens, each group settled with one press, which says how many places that are and how many weren't opened, and has one Undo
  for exactly those. What the AI suggests as an effect isn't folded, because each says something of its own. The model still can't hide a check by not mentioning it.

**A page that is left open** learns within seconds what was done elsewhere, by its creator or by others: reviewed batches, comments, reasons, and for the creator decisions. It hears only that something
of what it gets is different, so a reviewer's page is told nothing of what the creator settles. Nothing moves under whoever reads or writes, and a new text of the AI's is still only offered. A hidden tab asks when it is looked at again.

**See what reviewers see** shows the reviewer's side to the creator. After sharing, the creator lands on the reviewer's side, with a link back to their points.

**While it is being made** the page shows progress, and the missing-reason questions as soon as they are known. Nothing waits for an answer.

**Animations.** Reviewers see a scene as "Suggested by AI. Not confirmed by the creator" until the creator presses **Confirm** (**Use this** for one that they asked for), in the reviewer's side. **Change something**
takes a sentence and redraws both acts; **Remove** takes the scene away. (The three ideas to choose from become one, with "Another idea": it costs a third.)

## 6. What the AI makes, and how it is held to the truth

| Call | Change |
|---|---|
| Reasons, batches, opening | "Reason" points are made by code, from what today's rules find unsaid and from contradicted messages. Opening: headline and systems only. A batch also gets a short name of at most 22 characters for its tab |
| Chapter, once a batch | Returns `kind`, `issue`, `solution` and at most 3 `points` in place of `before`, `now` and `questions`. Connections, disputes, "worth checking" and "not known" stay as they are and feed the points |
| Point check, once a review | New. An independent look at all points against their code: true or not, and Fix or Check. One that isn't confirmed is dropped, but its checks go to "more places". In the same call it says which sentences of the issue and the solution a point goes against, or claim more than the code bears out, and gives a true one for each. Code puts that in place only if it cites what is shown, keeps the field's limits, and has no word that only the creator is told, no judgement, question or hint. Else a sentence that isn't so is taken out, as any other, and one that is so stands, and only the creator is told |
| Scene, once a batch of kind fix, new or changed | One scene in place of three. Before must end in what the issue says, Now in what the solution says |
| Scene check | As today; it is also asked whether each act shows its topic, and which points the end goes against, which only the creator is told. Whoever draws a scene again after a check that knew the points gets only the place and the kind of each fault, in fixed words |
| Scene for a point | For "Fix" points while calls are left; for others on "Show it" |

Limits, enforced by code: a title 60 characters, a topic's texts 2 sentences each and 220 characters together per text, a scene 3 to 6 steps an act with at most 90 characters each,
4 values. A text that is too long is asked for once more, then cut at its last whole sentence.

**The call stack is never the model's.** The server offers up to three real call paths to each function whose lines a scene can run, taken from the
analysis's calls, from an outer caller that isn't a test. The model picks one by id for each running line, since one act can run several functions. Code checks that the line lies in the path's last function.
Old code gets the old version's calls. The analysis follows callers only so far, and doesn't know calls through function pointers: a path that starts where the search stopped begins with "…", and
without any caller the panel says "Call path not known" and names the function. For a header's line it names a source file that includes it, where one is known; for a build file it says "Build file, no
calls". (The prototype's "Build path" was written by hand; working one out needs new analysis.)

**Values** say "Worked out from the code, not recorded from a run" on hover, and "with example values" beside the list. Sources of steps stay in the data and are shown on hover.

**Budget.** The read keeps its 40 calls. Scenes get an allowance of their own for each run, 48 in the example settings: a batch takes two calls (draw, check), and two more when the drawing had faults. As today it is 0 until a host sets it, so nobody pays unasked. When they run out, the slide shows the diff at full height and says "No animation".
Creator's requests keep their own 20.

## 7. Test before building the page

The risk is again the AI's part: whether it states the issue rightly, stays short, and tells Fix from Check. So a paid test comes before the page, on the public libgit2 change of the prototype:

- The first batch alone, then stop and compute what the rest will cost. Then all seven.
- Two fresh reviewers check every sentence, step and value against the code and the descriptions, without knowing the prototype's texts.
- **Go on when:** no false issue or solution; every quote exact; no false step or value; at least 5 of the 6 batches that need an animation have one that shows its topic; no "Fix" point that isn't
  proven by the code, and the two known ones (the rebase frees the caller's index; five checks test the wrong pointer) are found; every text within its limit.
- Otherwise stop, and show the owner what failed.

**Cost:** I expect $3 to $5 on `claude-opus-5-6`, from what the earlier tests cost. It is an estimate. Suggested limit: $5; the owner sets it. A further $5 for the finished page on the same change (§10, step 4).

## 8. Where everything goes

| Today | Place |
|---|---|
| Comments on lines, replies, edit, delete, resolve | At their line or topic, as threads; a tab with unresolved ones has a mark; "Comments · 4" beside the overview's list opens all of them, those without a place included |
| Kept drafts | As today, by line and topic |
| Ask AI, Explain, @tortoise threads | Ask AI on a line, topic, point and function; the answer is a thread as today |
| Expanding unchanged lines, side by side | In the diff |
| Mark as read | Becomes Looks good |
| Connected code | "Code this change reaches" for facts; verdicts become points |
| Questions, checks, findings, "Looks fine" | Points, creator only |
| Reviewer's marks in Explore's "To check" | Creator only |
| Stories, flows, walk-throughs, call graph, neighbours, maps, design overview, index of files and changelists | **Explore all code** in the ⋯ menu: unchanged for the creator, code and structure without the texts for a reviewer (§4) |
| Old addresses | Keep working. `/r/{id}/b/3` opens batch 3. For a reviewer a finding's address says "Only the review's creator sees this" |
| Changes page (files and changelists without explanations) | ⋯ menu; still the whole review when there is no AI |
| Rewrite an AI text, design context | ⋯ on a topic, for the creator; Design context in the ⋯ menu |
| AI usage, budget, request log | ⋯ menu, as today. The request log only for the creator: it holds findings |
| Re-run, stage notes, workspace drift | ⋯ menu, with its amber dot |
| Refresh, create or choose a Swarm review; post a link to one changelist's review | "Swarm…" in the ⋯ menu; Post review asks which changelist's review when there are several |
| "A new explanation is ready" | A line under the tabs; nothing changes until it is pressed |
| Shortcuts | Space plays; ← → Back and Next; J, K moments; C comments on the line; all under "Single-key shortcuts", where they are listed |
| Themes, sign-in, workspaces, Health, sinks | Unchanged |

Nothing on this list is removed for the creator; a reviewer loses the findings and the texts of §4. The long page of the unmerged branch goes, since it never reached a user.

## 9. Constraints

- The page's text never says thread, story, piece, flow or part (but "CL 104, part"), and shows no internal id. No model's text is shown as HTML, and none of its code runs.
- Works by keyboard, with a screen reader (moments are announced; the steps are also a list), in both themes, with reduced motion.
- Without a model nothing changes.
- The reviewer's side is made by leaving out: one module on the server lists what a reviewer gets, and a test walks every address with a review whose findings carry marker words.
- Public repository: generic names, no owner's identifiers, no keys, no local paths.

## 10. Order of work

1. The AI's part and its paid test. **Stop for the owner.**
2. The reviewer's side, on stored reads.
3. The creator's side: draft, points, sharing, and what reviewers no longer receive.
4. A real run through the app on the public change, a fresh reader for each side, the whole test suite. **Stop for the owner; merge only on their word.**

Later, each with its own plan: renaming, merging and reordering batches; editing texts in place; answers by changelist authors who aren't the owner.

## 11. Left to the builder

Names of fields and files beyond the plan's; exact wording of prompts; how a cut-off title is shown; how the split's size is remembered.

Calls made here that the owner hasn't seen in the prototype: the draft and "Not shared"; that Explore gives reviewers code and structure without its AI texts and findings; "Code this change reaches" without verdicts; that "Looks good"
shows the reviewer's name to all; one scene instead of three ideas; Next leaves full size.
