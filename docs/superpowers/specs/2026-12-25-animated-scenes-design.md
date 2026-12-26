# Animated scenes: showing what a change does

Prototype: `docs/design/scene-prototype.html` (approved in look and feel, 2026-12-25; its two changes, ideas and redraws are
written by hand). Extends `2026-12-24-guided-read-design.md`.

## 1. Intent

The owner: "animation/video does a much better job at explaining an issue and helping the reviewer visualize what is going on
under the hood." Not function calls alone, "but also a domain specific explainer of the underlying change": commits and files on
disk for a version control tool, transmissions on the channel for a Wi-Fi change. For "any code review on any code base".
And made with the review's creator: the agent "can give seed ideas to the creator and the creator can then provide feedback",
fleshed out enough "so that most creators can have a visual idea of what is being suggested".

**Goals**

1. A reviewer who half knows the field can say, after one viewing, what went wrong before and what happens now.
2. A creator gets a good scene in about a minute: watch three ideas, pick one, say what to change in plain words.
3. Nothing in the format, the player or the prompts knows of any one field or code base.
4. A reviewer can always tell what was checked against the code from what somebody vouches for.

**Non-goals:** video files or narration; scenes drawn by hand in an editor; running the reviewed code; a new language or
version control system for the analysis (it reads C and C++ from Perforce today; the scene format must not depend on that).

**Anti-goals:** a pretty scene that is wrong; animation where a sentence does better; a creator's screen that feels like homework;
code written by a model running in a reviewer's browser.

## 2. Approaches considered

| | What it is | Why not / why |
|---|---|---|
| **A. Scenes as data, one player** (chosen) | The model writes things, moves, steps, code lines and values; CodeTortoise draws them | Every step can be checked, stopped, linked to code and commented on. Limited to what the player can draw |
| B. The model writes animation code | A small program per scene | Draws anything, but can't be checked, looks different each time, and runs a model's code in the browser |
| C. Rendered video | Frames, perhaps with a voice | Easy to share, but slow, dear, not linked to code, and stale at the next edit. An export of A can come later |

Within A, positions: the model picks a **layout** and slots in it, never pixels. Models place pixels badly, and code can then
guarantee that labels fit and that things at rest cover each other only where one is meant to be inside the other. Things that pass over
each other while moving are left to the look at the stills (§7).

## 3. What a scene is

A scene belongs to one chapter of the guided read. It has a name, a one-sentence pitch, and two acts, **Before** and **Now**, on the
same layout. When everything is new there is only Now.

- **Layout:** `lanes` (time from left to right, a row for each actor), `graph` (nodes and links), `places` (named areas that things
  move between: queues, files, memory, machines), `grid` (many equal cells filled over time). One may be joined by one
  **panel** of text, such as what a command prints.
- **Things:** box, dot, bar, label, link; each with a name, a slot and a look: plain, main, new, good, bad, waiting, faded.
- **Moves:** appear, disappear, go to a slot, grow, change look, change label; each with a start and a duration.
- **Steps:** three to eight sentences, each with a start and a source (§5). Every move, running line and value belongs to one step.
- **Run:** which line of the code shown runs from when, and which thing it acts on; "none" while nothing of it runs. There is one track for
  each actor that runs code (a station, a thread, a process), up to four, so two lines can be lit at once, each with its actor's name.
- **State:** values by name over time, and by actor where there are several. Code variables and things of the field ("topic, on disk",
  "channel") stand in one list; each says which code name it stands for, if any.
- **To confirm:** one to four sentences on the field that the scene relies on and the code doesn't say.

Limits: 30 seconds an act, 60 things, 8 state rows, 14 code lines (cut from the chapter's own numbered code, with the diff's marks).
The player is a pure function of the scene and the moment, so any moment can be shown, linked to and drawn as a still.

## 4. The creator

1. When a chapter is written, the model decides whether a scene teaches what its text can't. Most small changes get none. At most
   three chapters of a review get ideas unasked, those with the widest reach first; any other chapter has "Suggest a picture".
2. The build's page, which also asks for missing reasons, shows **three ideas** for such a chapter as soon as that chapter is written,
   playing small; they stay in the draft afterwards. The build never waits for an answer. The ideas must differ
   in what they show, not in colour: for example the mechanism, one item's life, the effect on a user. One is marked as suggested.
3. Opening one shows the whole scene with its code and state, and the "to confirm" sentences under "Is this right? The code doesn't
   say".
4. **Use this** confirms the scene with the creator's name. **Change something** takes a sentence; the model redraws, says what it
   changed, and the first drawing stays one tap away. **None of these** asks "What would you draw instead?" and gives three new
   ideas from the answer. A value or sentence can also be corrected in place.
   "Use this" vouches for the "to confirm" sentences only, not for the code steps. A wish or correction that changes a code step or value is
   checked again. If the check disagrees, the creator sees why, and can take it back or keep it; kept, it reads "From the creator".
5. Nothing waits for this. **Skip**, or no answer, leaves the suggested scene for reviewers, marked "Suggested by AI. Not confirmed by
   the creator". The creator can remove a scene at any time.

Creator means whoever may edit the draft in the guided read's §6. The model may use the design context and the creator's words;
these go to the configured model as the design context does today.

## 5. What is true, and how a reader can tell

Each step and value has one source, shown with it:

- **From the code.** Code rejects what it can: a line that isn't in that act's version or among the lines shown; a code name that isn't in
  the code shown; Before running an added line or Now a removed one; a literal value that differs from the one its line assigns. Code can't
  prove that a value is right or that the lines run in this order, as the lines shown leave out branches, other actors and crashes. So a
  second, independent model call judges each step, value and order against the code, as for the reasons (guided read §5.6). Nothing is cut
  out of a scene, since the rest would no longer fit together: a scene with a step or value that isn't confirmed is redrawn once with the
  objections, checked again, and dropped if it still fails. With fewer than three ideas left the creator sees those; with none, no scene.
- **From the field.** Neither code nor a model can vouch for these. They are the "to confirm" sentences and the steps resting on them,
  "Confirmed by the creator" or "Not confirmed".
- **From the creator.** A code step or value the creator kept against the check (§4).
- **Illustration.** Counts and inputs chosen only to show the effect, such as "20 stations".

Values are worked out by reading, not by running: the list says "Worked out from the code, not recorded from a run".

A scene keeps the text of the lines it rests on: those shown, and those of the functions given to the model with them. When a re-run
changes one, the scene is marked "Drawn for older code", with Redraw for the creator; its confirmation lapses. A change elsewhere can
still make a scene false, so a scene says for which build of the review it was drawn.

A scene belongs to its lines, not to a chapter's number. After a re-run or regrouping it goes to the chapter that holds most of them; if
none does, only the creator sees it, with Redraw and Remove. Every drawing is kept as a version. A comment keeps its version, act and
step's sentence, and after a redraw it reads "On an earlier drawing" and can open it.

## 6. The reviewer

The scene opens the chapter, after "Why this change exists" and before Before and Now, which stay. As in the prototype: play, pause,
step, seek, half speed; Before, Now or Both; the running line and the thing it acts on in the same yellow; tapping a line goes to its
moment, in the other act too; changed values flash; code **Stacked** or **Side by side**, remembered in the browser. A comment on a
step remembers act and step and shows in the chapter's threads.

It doesn't start by itself. With reduced motion it goes step by step. The steps are also there as a plain list, for screen readers and
for people who would rather read. It works on a phone, in the dark theme, and by keyboard. Without AI there are no scenes.

## 7. How a scene is made

| Call | Given | Returns |
|---|---|---|
| 1. Ideas, once per chosen chapter | The chapter with its facts and numbered code, reasons, design context | "None", or three scenes |
| 2. Check, once | The checked scenes and the code; stills of each step drawn by the player, small, on one sheet per scene | Per step and value: confirmed or not; per scene: what can't be read or doesn't show its sentence |
| 3. Redraw, per wish | The scene, the creator's words, the same code | The new scene and what changed; then call 2 for it |

Code turns slots into positions, and checks limits and §5. A scene that fails goes back once. A model that can't read images gets call 2
without the stills; then only code checks the look, and the build says so.

Scenes have their own allowance, so they never take calls from the chapters: `budget.scenes_per_review` calls a review for the ideas (0 by
default, which makes none, until a page shows scenes; 12 is enough for three chapters at up to four calls), spent only after a chapter is
written, and 20 for the creator's wishes (five to ten). When it is used up the creator is told, and can still use, correct a "to confirm"
sentence, remove or skip. All calls use the strong model and kept replies, like the guided read. With no strong model there are no scenes.

## 8. Test first

The risk is not the player. It is whether a model proposes good, true pictures in fields nobody prepared it for. So before anything is
built into CodeTortoise's own pages:

- **Ten real changes from five unrelated public C or C++ projects**, two each: version control, a network stack, a compression library, a
  database, a real-time kernel or audio library. Picked by rule, not by taste: merged bug fixes of 5 to 150 changed lines with a message
  that says why, the newest ones first. When the answer is "none" and both reviewers agree, the next change on the list takes its place, up to
  five times; a "none" they disagree with counts as a failure. One extra change is a typo, where the right answer is "none".
- The projects are not brought into Perforce or analysed. A script puts each change, the functions around it and its message in the shape of a
  chapter's input, without the facts only the analysis gives; the guided read's own chapter call writes the text to compare with. Then
  calls 1 and 2 run as they would in the product, and one page shows each text and its scenes. This tests the pictures, not the
  fit with the build, which step 3 of §9 tests.
- For five of the changes the script also sends one written wish and shows the redraw. The page uses the player of §9 step 1.
- Two fresh reviewers check every step, value and field sentence, against the code and the project's own documentation. The owner judges
  whether the pictures help.

**Go on when** at least 8 of the 10 changes have an idea that is true and that the owner finds clearer than the text; no false code step or
value is left after the checks; at least 4 of 5 redraws do what was asked; the typo gets none. Otherwise stop and look at what failed.

**Cost:** about $0.80 a change (chapter text, ideas, check, some sent back), and about $0.30 a wish: roughly $10 for the ten, the typo, five wishes
and a few replacements, on `claude-opus-5-6`. This is an estimate, not a measurement: the script runs one change first and reports its real
cost. Suggested limit: $15, separate from the guided read's. The owner sets it before the run.

## 9. Order of work

1. The scene format, its checks, layouts and the player, as a page made from data; the prototype's six scenes are rewritten in it.
2. The test of §8. **Stop for the owner to judge.**
3. Scenes in the guided read page, for reviewers (with that design's step 3).
4. The creator's ideas, wishes and confirmation (with its step 4 and the questions of its §6).

Each step gets its own plan and can stop there.

## 10. Left to the builder

Slot names and sizes; easing and timing; the words of the prompts; how stills are drawn for call 2; the storage shape.
