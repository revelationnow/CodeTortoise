# CodeTortoise

Code review for C/C++ Perforce changelists, one or several together. Without an AI configured, a review is the
**Changes** page: each changelist, its files, each file's diff and the comments, with a **Viewed** tick of your own on
each file. It shows no analysis.

With an AI, CodeTortoise also analyses the change, and the AI writes about what it finds. The rest of this introduction
describes such a review; comments and the Swarm actions work without an AI too.

A review with an AI opens on its **guided read**: one screen at a time, and **Next** goes through all of it. The overview
says what the change does as a whole, and shows the parts of the code it lands in and its **batches**, each serving one
purpose. For each batch follow two topics:

- **The issue** (or **The need**, where something was only missing): what was wrong, in whose words, and whom it hurt.
- **The solution**: what the code does now, and what that means for the code that uses it.

Beside them stand the batch's **animation**, if it has one, its code as a diff, **Stacked** or **Side by side**, with the
code it reaches below, and the **call stack**: how the line you look at is reached. **Who calls it?**, beside
the name of the function that you read, lists the callers; a click on a line asks the same of the functions it calls.

Click any line of code to comment on it, or press **Comment** under a topic; **Ask AI** there, on a line or on a function
posts your question as a comment that `@tortoise` answers below it. A comment notifies nobody: everyone who opens the
review can read it there, and nothing is sent to anyone or to Swarm. **Comments** on the overview lists all of them, also
those whose place is gone. **Looks good** marks a batch as reviewed by you, and everybody sees by whom; the change's creator has no such
button. On the overview the owner has **Post review to Swarm**, which shows the text first (the headline, their open
comments and a link) and posts it to the changelist's Swarm review. What the analysis wants checked goes to the creator alone.

The explanation is written after the analysis. Until it is there, the same address shows the Changes page, and says when
the explanation is ready; the page never swaps while you read. **Changes** and **Explore all code** in the `⋯` menu lead
to the Changes page and to everything the analysis found. See
[Guided read](#guided-read) for what it sends and costs, and how to turn it off. With it off, reviews open on Explore,
as do those whose last run promised no explanation: one from before there were guided reads, or one by the
`codetortoise review` command. So does a review whose explanation was stored in a form that this version can't show. To
get one, run the review again (**Re-run**), or make one with the `guided-read` command.

What the AI and the rules find in a change goes to the review's **creator**, the owner of its workspace, who can fix it
before anybody else looks. Everybody else is a **reviewer**: they get the issue and the solution, the code, the map, who
calls what, and the comments on those. A review that the AI explains is a **draft** until its creator shares it: until
then others see it in the list, marked *Not shared*, and can't open it. **Stop sharing…** in the review's `⋯` makes
it a draft again; what reviewers said stays, and is there when it is shared again. A re-run changes nothing of this. A
review without an explanation is open from the start.

A draft opens for its creator on their **points**, the most harmful first: something to **fix**, something to **check**,
a **reason** nobody gave, or a **note**. **I'll fix it** or **Fine as it is** settles one (the latter marks its checks
*Looks fine*, as in Explore), a reason goes into the issue word for word, at once and with what was asked, and **Ask the
reviewers** (in the point's `⋯`) makes a comment of it. Whatever no point covers stands after them as **more places to
look over**. While the explanation is being written, the page asks for the reasons it misses; nothing waits for an
answer. **What reviewers see** shows the review as the server gives it to a reviewer, and **Your points** leads back.
**Share with reviewers** asks once if something you wrote isn't sent, points are still open or batches have no
explanation. A line under it says at how many animations reviewers will read *Not confirmed by the creator*. A reason can be changed or taken back later, in the `⋯` beside it under **What reviewers see**, or at its
point.

The server leaves the findings, checks, verdicts, risk, stories' texts and points out of everything it sends a reviewer, on
every page and in the API, and refuses the addresses that hold nothing else. A reviewer can ask the AI anything; it isn't
given findings for that, nor discussions that the reviewer can't see. Three things to know:

- With `auth.mode: dev` anybody who types the owner's name is the creator. Use it for demos only.
- The page that `guided-read --out` writes holds the AI's raw notes and the findings. It is for the creator alone.
- A comment brought back with **Undo** is a new one, with a new number and time: links to the old one don't find it.

A review that was last run before findings were the creator's shows everybody what it did, until it is run again. From then
on, reviewers read what people said about a finding as *On something only the creator sees*, without the finding and without
the AI's answers. Such a discussion is closed for them: they read what was written before that run and nothing written since, and
can't answer or resolve it. Its creator can go on writing there, for themselves alone. What was written before that run stays as
it is: nobody can edit it, its creator neither, but everybody can delete their own.

**Explore** turns the CLs into a **review board**: a lensed map of the call graph, by architectural layer or by call
depth, with numbered **flows** that trace *entry → change → where the side effect lands*. The board covers contract
changes (new return values a caller ignores), state changes (fields written through local pointer/reference aliases and
who reads them) and signature changes. Changed functions open as diffs with inline annotations and comment threads. Any
other function's code is fetched on demand from your workspace. An LLM (your endpoint, your key) can rewrite the
narratives, and every claim it makes must cite analysis facts.

Explore opens on an overview of the change. Its stories are grouped into **threads**, Thread A, B…, each with a
section of the overview that counts its stories, its open checks and the stories you have read; the outline beside it
opens one thread at a time. A story's **Flows** tab groups its flows by what changed, one line each: a line opens in
place, and its tick box marks the flow's places fine for every reviewer. A group shows eight lines, then
**Show N more**. On that tab J and K move between lines, Enter opens one, and F marks it fine and moves to the next
line still open; while you type, or while a check is open beside the page (where J, K and F step through its places),
the keys leave the tab alone. The **Single-key shortcuts** item in the header's `⋯` menu turns J, K and F off, on the
tab and beside a check; it is on by default and remembered in that browser. F also says "Marked fine" to a screen
reader once its mark has landed. The same menu holds workspace drift, stage notes, AI usage, the help and the owner's
re-runs.

The overview also says **where the change sits**: its components, layer by layer, each with the threads that change it and
the calls and fields that cross into it from another (the `analysis:` setting `components` names them; without it, the
folders do). A thread's **walk-throughs** follow a changed path from where it starts, through the functions it passes, to
where what changed lands, as a drawing and as steps. Each step links to the story it comes from, and a step that is one of
the story's flows has that flow's tick box. When the change adds a condition, a folded row lists the changed lines that
still run when the condition is false, and those that don't. All of it comes from the code alone; `design: false` turns it
off.

With a strong model, the design stage also asks it once for the opening of the overview: a **verdict** that ends in what
to settle, with the checks it names as chips; **what it must get right**, a row per concern with how the change does it,
where, and an assessment (right, note, confirm, ask); an **Is the design right?** fold on which part owns each decision
and what the change leaves undone; a name and a lead for each walk-through; and a name for the condition the overview
folds. A story's crumb names the concerns it answers, each a link to its row. Each part is checked on its own: it cites
only what it was shown, a concern that says to confirm or ask rests on a check the review already has, and a part that
fails keeps its fixed text or is left out. None of it adds a check. A re-run of the same change reuses the model's
answer when every part of it passed, and asks again when one failed; either way it keeps the words readers chose for
it (a rewrite, or the words left showing when a part is unpinned).

A review's owner can give it a **design context**: what the code can't say, such as what the change is for, the
documents behind it (pasted, from a file, or a link), the conditions that matter (added or left out by hand) and a
choice of components. It is entered in Explore's ⋯ menu ("Design context…") or when starting the review, and saving
it runs the design stage again on its own. The AI's opening and the design's parts read it, and so does the next guided
read; stories, flows and checks never do, so it can't change what is flagged. It holds at most 12 000 characters. The
server reads a link only from the sites its host lists under `server.design_links` in tortoise.yaml (none by default),
so a workspace owner can't make it fetch other addresses on its network; it reads only paths under a listed one
(refusing spellings such as `..;` or `%5C` that some web servers resolve elsewhere), follows no redirect and reads at
most 1 MB of text, markdown or a web page (unpacked, when the site sends it gzip- or deflate-packed), within 10 seconds
for the whole read. It trusts the certificates in certifi's bundle, not the system's: for an intranet site whose
certificate your own authority signed, start the server with `SSL_CERT_FILE` naming a bundle that holds that authority
as well as the public ones (the AI's endpoints are then checked against the same bundle). Everyone in the review can
read the context, the text of linked documents included.

Each part of the opening the strong model wrote — the verdict, what the design must get right, the ownership lines, a
walk-through's title and lead, a condition's name — carries a **Rewrite ▾** menu. *Rewrite* asks the strong model for
that part alone again; *Rewrite with an instruction…* adds your words (at most 300 characters) to its prompt. Either is
one AI call on the review's budget, charged to whoever asked, and everyone sees the new words, with the part's source
line naming who asked for them and quoting their instruction; an answer that fails the part's checks, even in one row,
changes nothing. The review's owner can *Pin this text*: later runs of the design stage keep the pinned words while the
review still has what they cite, and a pinned part is not rewritten until it is unpinned.

The web app is the system of record for review discussion. P4 Swarm is a side channel: CodeTortoise reads review state,
can create a Swarm review for a shelved CL and posts a summary link.

- [Quick start (no Perforce needed)](#quick-start-bundled-fixture-no-perforce-needed)
- [Connecting to an existing Perforce server](#connecting-to-an-existing-perforce-server)
- [Enterprise environments](#enterprise-environments)
- [Running it as a service](#running-it-as-a-service)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

## Quick start (bundled fixture, no Perforce needed)

```bash
cd backend && uv sync && cd ..
cd frontend && npm install && npm run build && cd ..
uv run --project backend codetortoise fixture-demo --dir /tmp/tortoise-demo
uv run --project backend codetortoise serve --config /tmp/tortoise-demo/tortoise.yaml
# open http://127.0.0.1:8765, sign in as "demo", and review CLs "101 102" from the landing page
```

The demo has no AI, so the review opens the **Changes** page. To add a model, add an `llm` block with `base_url` and
`model` to `/tmp/tortoise-demo/tortoise.yaml` (see [Every setting](#every-setting)), set `TORTOISE_LLM_KEY` if your
endpoint needs a key, and restart `serve`. **Re-run** a review to analyse it.

To see what the detectors find without an AI, run a review headless. It always runs the full analysis and prints the
findings: `uv run --project backend codetortoise review --config /tmp/tortoise-demo/tortoise.yaml 101 102`

One server hosts any number of workspaces: the one in `tortoise.yaml` is the first, and its owner adds more on the
**Workspaces** page (see [More workspaces on one server](#5-more-workspaces-on-one-server)).

## Connecting to an existing Perforce server

CodeTortoise never changes your depot or workspace. It reads changelists (shelved or submitted) and the files around
them from one **base workspace**: an existing client that is synced to the code the changes are based on. Every
Perforce call goes through a read-only allowlist: `describe`, `print`, `where`, `have`, `client -o`, `info`,
`changes`, `fstat`, `files`, plus `login -p` to check sign-ins.

### 1. Prerequisites

| What | Notes |
|---|---|
| Linux host near the Perforce server | Python ≥ 3.12 with [uv](https://docs.astral.sh/uv/), Node 20.19+ or 22.12+ to build the UI, and the `p4` command-line client on `PATH` (or set `workspace.p4_bin`). |
| A Perforce user for the **owner** | The owner is the person who runs the server and creates reviews. Their `read` access defines everything the app can show (see [Access and protections](#access-and-protections)). |
| A synced **base workspace** on this host | A normal client whose `Root` is on local disk. Sync it to the revisions your changes are based on, typically the head of the branch under review. CodeTortoise compares each CL's base revision with the workspace's have revision and warns about drift. |
| `compile_commands.json` for that workspace | It tells libclang how each file is compiled. See [Compile database](#compile-database). |
| Optional: Swarm URL, LLM endpoint | Neither is required. Without an LLM endpoint, a review is its changes and comments. |

### 2. Prepare the environment the server runs in

CodeTortoise runs `p4` from the workspace root, as the OS user who runs the server, so it sees the same Perforce
settings you see in a terminal there: a P4CONFIG file, environment variables, `p4 set` values and the tickets file.
Set it up once, as that user.

The simplest setup is a P4CONFIG file at the workspace root, which many teams already use:

```bash
export P4CONFIG=.p4config                     # in that user's shell profile
cat > /work/main/.p4config <<'EOF'
P4PORT=ssl:perforce.example.com:1666
P4CLIENT=anoop-main-ws
P4USER=anoop
P4CHARSET=utf8
EOF
```

Then, from inside the workspace:

```bash
cd /work/main
p4 set                                        # shows each value and where it comes from
p4 trust -y                                   # once, for ssl: ports
p4 login -a                                   # a ticket valid from any host
p4 info                                       # User name, Client name and Server address must be right
p4 client -o | grep -E '^(Root|AltRoots)'     # the workspace root you put in tortoise.yaml
```

Plain environment variables (`P4PORT`, `P4CLIENT`, `P4USER`) work too. Values in `tortoise.yaml` win over a P4CONFIG
file, and a P4CONFIG file wins over the environment, as in `p4` itself. Only `P4CHARSET` is needed for Unicode-mode
servers, and `P4TICKETS` only if the service keeps its ticket in a dedicated file.

### 3. Write tortoise.yaml

`tortoise.yaml` tells CodeTortoise how to serve the app and, for its first workspace, who owns it, which workspace to
read and how your code is compiled. Relative paths are resolved against the folder that holds the file. More
workspaces are added in the app (see [More workspaces on one server](#5-more-workspaces-on-one-server)).

#### Start with `codetortoise init`

Run it from anywhere inside the workspace:

```bash
cd /work/main/src
uv run --project /path/to/CodeTortoise/backend codetortoise init --out ~/codetortoise/tortoise.yaml
```

It writes a commented starter file and prints what it found:

- **owner, server address and client:** read the way `p4` reads them. Values from a P4CONFIG file are left to that
  file, so the two stay in sync.
- **Workspace root:** the client's `Root`, from `p4 client -o` (read-only).
- **Compile database:** `compile_commands.json` under the workspace, or in a `build*`/`out*` folder beside it. If it
  finds several, it lists them all.
- **Compiler:** the compiler that the first compile command uses.
- **Server:** this machine only (`127.0.0.1:8765`). Swarm and AI settings stay commented out.

Read every line marked `check:`. If your ticket has expired, `init` can't read the client's Root and tells you to run
`p4 login -a` first. It never overwrites a file unless you pass `--force`.

#### Fill it in step by step

Whether you start from `init` or from scratch, check these values in order.

1. **`owner`: who runs reviews.** Your Perforce user name, from `p4 info` (User name). The owner starts reviews and
   their Perforce access decides what the app can show. Leave it out to use `P4USER`.
2. **`workspace.p4port` and `workspace.client`: which server and workspace.** From `p4 info` (Server address and
   Client name). Leave them out to use your P4CONFIG file or environment.
3. **`workspace.root`: where the workspace is on disk.** It must equal the client's `Root`, or one of its `AltRoots`:
   `p4 client -o | grep -E '^(Root|AltRoots)'`. Symbolic links to it are fine.
4. **`workspace.compile_commands`: how each file is compiled.** The path to `compile_commands.json` for the build you
   review. To create one, see [Compile database](#compile-database).
5. **`toolchain`: usually nothing.** Each file's own compiler, from the compile database, is asked for its built-in
   include paths and macros, and the target comes from the compiler. Set `toolchain.clang` only if that compiler
   isn't installed on this machine, and see [Toolchains and libclang](#toolchains-and-libclang) for mixed targets
   and vendor toolchains. Check one file with `codetortoise check-parse`.
6. **`server`: how people reach the app.** `host: 127.0.0.1` keeps it on this machine. To share it, use `0.0.0.0`,
   set `public_url` to the address colleagues open, and set `tls_cert` and `tls_key` so sign-ins aren't sent in plain
   text. `data_dir` holds the database and caches; back it up.
7. **Optional: `swarm.url` and `llm`.** Add Swarm to read and post Swarm reviews. Add an `llm`
   endpoint for analysed reviews with AI-written text; code is sent to it
   (see [LLM and data egress](#llm-and-data-egress)).

#### Minimal example

With a P4CONFIG file in the workspace, this is a complete configuration:

```yaml
workspace:
  root: /work/main
  compile_commands: /work/main/build/compile_commands.json
```

#### Every setting

```yaml
owner: anoop                        # optional with P4CONFIG or P4USER; the P4 user who creates reviews
server:
  host: 0.0.0.0                     # 127.0.0.1 to keep it local
  port: 8765
  public_url: "https://codetortoise.example.com"   # what shared links and Swarm summaries point to
  data_dir: /var/lib/codetortoise   # SQLite database; workspaces/<id>/ holds each workspace's symbol index and toolchain cache
  # tls_cert: /etc/codetortoise/ct.pem   # both set: serve HTTPS directly (plain HTTP on a network address
  # tls_key: /etc/codetortoise/ct.key    #   is allowed but warned about at startup and in a banner)
  toolchain_folders: [/usr, /opt]   # the only folders a workspace added in the UI runs compilers and loads libclang from
  # design_links: ["https://wiki.example.com/design/"]   # the only sites a design context's link is read from
workspace:
  vcs: p4
  name: main                        # optional: its name in the app (default: the client's name; git: the root folder's name)
  p4port: ssl:perforce.example.com:1666   # optional with P4CONFIG or P4PORT
  client: anoop-main-ws             # optional with P4CONFIG or P4CLIENT
  root: /work/main                  # must equal the client's Root (or one of its AltRoots); symlinks are fine
  compile_commands: /work/main/build/compile_commands.json
  # p4_bin: /opt/perforce/bin/p4
toolchain:
  # clang: /opt/vendor/bin/clang    # optional: query this compiler for every file (default: each file's own compiler)
  # target: armv7m-none-eabi        # optional: for files whose command names none (default: from the compiler)
  # libclang: /opt/vendor/lib/libclang.so   # optional: default is found (see Toolchains and libclang)
  search_paths: [/opt/tools]        # optional: folders to search for a newer libclang
  query_compilers: outside_workspace   # run compilers named in compile databases to learn their includes and
                                    #   macros, except ones inside the workspace; "all" or "off"
  strip_flags: []                   # vendor flags libclang must ignore (unknown ones are learned automatically)
  overrides:                        # optional, first match wins
    - match: "dsp/**"               # workspace-relative glob
      compile_commands: /work/main/build/dsp/compile_commands.json
      clang: /opt/dsp/bin/dsp-clang
      target: dsp
      libclang: /opt/dsp/lib/libclang.so
      system_include_dirs: [/opt/dsp/target/dsp/include]   # optional: more -isystem folders for these
                                    #   files, after the compiler's own (relative ones from the workspace root)
swarm:
  url: "https://swarm.example.com"  # optional
llm:                                # optional; without an AI a review is its changes and comments
  base_url: "https://llm.example.com/v1"
  model: "your-model"
  api: chat                         # chat (OpenAI-compatible /chat/completions), responses (OpenAI Responses API)
                                    #   or messages (Anthropic Messages API, e.g. base_url https://api.anthropic.com/v1)
  # max_output_tokens: 8192         # reply token limit; messages needs one (8192 when unset), others send it only if set
  # max_output_tokens_cap: 32768    # a reply cut off by its limit is sent again at double the limit, up to this
  # request_log: all                # HTTP requests kept for debugging: all, failed (a failed, cut-off or repaired call's) or off
  # request_log_days: 14            # read them with `codetortoise llm-log` or the AI usage view's download link
  api_key_env: TORTOISE_LLM_KEY     # name of the environment variable holding the key
  max_context_tokens: 64000
  concurrency: 4                    # parallel LLM calls
  upfront_flows: 3                  # flow narratives written when a review runs; the rest on demand (Explain)
  upfront_side_effects: 36          # new field writes the AI judges when a review runs (12 a call); red only if a hazard
  budget:                           # AI calls (failed calls count; those that a limit here refuses cost nothing)
    per_review: 200                 # per review, everyone and the pipeline together; the owner can raise it
    per_person_daily: 100           # calls one person can trigger per day (UTC), across reviews
    per_mention: 10                 # rounds one @tortoise answer may take (the answer is 1 call); owners change it per review
    tier1_per_review: 40            # the strong model's calls for the analysis, per review, in all its runs together
    read_per_review: 40             # calls for the guided read, by either model, in each run of a review (one per batch and 5 more,
                                    #   up to four times that at worst); a re-run starts again at 0; 0: no guided read is written;
                                    #   to do without, set analysis.guided_read: false
    scenes_per_review: 48           # the strong model's calls for animations, in each run of a review (at most 4 for each);
                                    #   0, or leaving it out: none are drawn, nor drawn again. What the creator asks for, of
                                    #   animations and texts, has 20 calls of its own for each review, which no setting changes
  # strong:                         # optional: a second, stronger model; see Guided read. Animations need it
  #   base_url: "https://strong.example.com/v1"
  #   model: "your-strong-model"
  #   key_env: TORTOISE_STRONG_KEY  # name of the environment variable holding its key
auth:
  mode: p4                          # sign in with Perforce credentials ("dev" accepts any name: demos only)
analysis:
  tu_budget: 200                    # max translation units parsed per review (changed sources first, then callers and includers)
  index_scope: compile_db           # symbol index: compile_commands.json files and the headers they include
                                    #   ("workspace" indexes every C/C++ file under root)
  workers: 4                        # parallel libclang processes
  entrypoint_patterns: ["main", "*_isr", "*_irq_handler", "*Callback", "*_callback"]
  sink_threshold: 20                # a field more than this many unchanged functions touch is a shared sink; 0 = off
  sink_fields: ["log_t::*", "*::trace_buf"]   # record::field patterns (case-sensitive), always shared sinks
  components:                       # the overview's "Where the change sits" blocks; first match names a file's
    - { name: Driver, globs: ["driver/**"] }   #   (fnmatch on workspace-relative paths; empty: layers.py's modules)
    - { name: HAL, globs: ["hal/**", "include/hal/**"] }
  walk_depth: 2                     # unchanged calls a walk-through shows either side of a changed function
  max_walks: 6                      # walk-throughs per review
  design: true                      # false: no design overview (no walk-throughs, no condition fold)
  guided_read: true                 # false: no guided read (nor animations) after a review's analysis; it opens on Explore
  without_ai: changes               # full: with no AI configured, still run the analysis (built-in text, no AI's)
```

A **shared sink** is a field like a log buffer, a trace ring or a statistics counter that so many functions touch that a
new write to it says nothing about its users. A review leaves its users out: no To check rows, no notes on other
functions, no flows, no story links, and no AI judgement. The overview's folded **Coverage** section lists the sinks it
hid and why; each viewer can **Show** them. The owner can also mark a field as a sink (or unmark it) from a finding, a
To check row, a field's declaration note or the workspace's Health page; marks apply to every review of that workspace from its next run.

### 4. Index, check, run

```bash
cd frontend && npm ci && npm run build && cd ..                          # once per upgrade
export TORTOISE_LLM_KEY=...                                              # never stored or logged
uv run --project backend codetortoise index --config tortoise.yaml       # symbol index (tree-sitter); --full to redo it all
uv run --project backend codetortoise review --config tortoise.yaml 12345   # optional headless smoke test
uv run --project backend codetortoise serve --config tortoise.yaml
```

Open **Workspaces**, then your workspace's **Health**, as the owner. Reviews can only be created when the hard checks pass: workspace root,
`p4 client` (Root matches), `compile_commands`, and libclang. This holds without an AI too. The LLM endpoint, the
driver query and Swarm are warnings only. After a restart, the owner signs in once in the browser; that sign-in also gives CodeTortoise the owner's Swarm
access (the ticket is kept in memory only).

Colleagues open the shared link and sign in with their own Perforce credentials. The app checks them with
`p4 login -p` and then discards the ticket; passwords are never stored. Only a workspace's owner can start reviews in it.

The symbol index finds callers and includers outside the files under review. By default it covers the files in
`compile_commands.json` and the workspace headers they include, so a large workspace with a small build stays small.
Later runs of `codetortoise index` (and the Health page's "Rebuild index") only parse files whose size or
modification time changed; `--full` parses everything again. Results are written as they're parsed, so memory stays
flat however large the workspace is.

### 5. More workspaces on one server

One `codetortoise serve` hosts reviews for any number of workspaces, on one Perforce server or several. The workspace in
`tortoise.yaml` is the first: its name is `workspace.name`, else the client's name (a git workspace: the root folder's
name), the app shows it as "set in tortoise.yaml", and it is edited only there. The file's `server`, `llm`, `auth` and
`analysis` apply to every workspace.

To add one, open **Workspaces** as the owner of any workspace and press **Add workspace**:

- **Name**, **Perforce server (P4PORT)**, **Client** and **User**. The user is who its Perforce reads run as, and its
  owner: whoever signs in to that Perforce server as that user owns the workspace, starts its reviews and opens its
  Health page.
- **Root on this host**: the synced workspace on this machine. **Fill from root** reads the server, client, user and
  compile databases found there, the way `codetortoise init` does.
- **Compile database** (`auto`, or one path per line), **Swarm URL**, and under **Advanced** a build root and the
  `toolchain`, `targets` and `analysis` keys of `tortoise.yaml`, as YAML (its `analysis` keys override the file's).

A workspace is saved even when its checks fail. Its checks run in the background once it is added or saved, and the page
shows it as loading until they finish; then it shows as ready, or as not ready with the reason, and once the host is
fixed, **Recheck** on its Health page loads it again and runs its checks, so a compile database made or a client synced
since counts (while one of its reviews runs, Recheck only runs the checks). A workspace that isn't ready keeps its
finished reviews readable and refuses new reviews and re-runs until its checks pass. Each workspace has its own folder,
`<data_dir>/workspaces/<id>/`, with its symbol index and toolchain cache, and its own shared-sink marks and Swarm URL.
An edit is refused while one of its reviews runs (an index build under way stops, and an edit starts it over), and a
workspace can be removed only while it has no reviews. A workspace with reviews also keeps its Perforce server, so its
reviews stay with those signed in there: only the owner of the workspace in `tortoise.yaml` moves one, and the server
log says when one moves. The owner of the workspace in `tortoise.yaml` sees every workspace on the **Workspaces** page
and can edit or remove any of them, so one saved with a server or user nobody can sign in as is fixed there. A git
workspace (the bundled fixture) can be added only in dev mode.

Sign-in is per Perforce server. With workspaces on several servers, the sign-in page has a **Perforce server** picker,
and the menu under your name lists each sign-in ("`<server>` as `<user>`") with **Sign in to another server**. A link to
a review on a server you aren't signed in to asks you to sign in there, then opens the review.

On the command line, `index`, `review`, `stories-check`, `guided-read` and `check-parse` take `--workspace NAME`; without
it they use the workspace in `tortoise.yaml`, or the only one there is (`stories-check` and `guided-read` use their
review's workspace). `serve` also starts from a file without a `workspace:` section when its data folder already holds a
workspace.

Upgrading a single-workspace server: the first start on its data folder gives the existing reviews and shared-sink marks
to the workspace in `tortoise.yaml`, ends the old sign-ins (everyone signs in again), and rebuilds that workspace's
symbol index once, in its new folder (`<data_dir>/workspaces/<id>/`). The old `<data_dir>/symbols.db`, which can be
large, and `<data_dir>/toolchain/` are no longer used: delete them once that first start has rebuilt the index. Reads now
run as the workspace's `owner` (`p4 -u <owner>`). If `owner` in `tortoise.yaml` isn't the service's `P4USER`, the
service's tickets file needs a ticket for that user too (`p4 -u <owner> login -a`).

### Compile database

libclang needs the exact compile command of each file. Typical ways to get `compile_commands.json`:

| Build system | How |
|---|---|
| CMake | `cmake -DCMAKE_EXPORT_COMPILE_COMMANDS=ON …` |
| Ninja | `ninja -t compdb > compile_commands.json` |
| Make or anything else | [Bear](https://github.com/rizsotto/Bear): `bear -- make -j` |
| Vendor IDEs | most can export it; otherwise wrap the build with Bear |

Regenerate it when the build changes. A changed file missing from it is still parsed, with flags borrowed from the
nearest file of the same database.

**Several databases.** `workspace.compile_commands` takes one path, a list of paths or globs, or `auto`:

```yaml
workspace:
  compile_commands: auto            # every compile_commands.json under build_root
  build_root: /work/main/build      # default: the folder of the first database `codetortoise init` finds
```

A file listed in several databases uses the first one in your list, or with `auto` the deepest (a nested build is
usually the specialised build of that component). To choose for some paths, use `toolchain.overrides` with
`compile_commands`. The Health page lists every database and how many files appear in more than one.

**What CodeTortoise understands in a command.** Compiler wrappers (`ccache`, `sccache`, `distcc`, `icecc`,
`buildcache`, an `env VAR=x` prefix) are skipped; `@file` response files are expanded; relative paths resolve from
the entry's `directory`; MSVC commands (`cl`, `clang-cl`) use clang's `cl` mode. Flags libclang doesn't understand
are stripped and remembered per workspace; the Health page lists them.

### Toolchains and libclang

Each file is parsed for its own toolchain. CodeTortoise asks the file's compiler (or `toolchain.clang`, or an
override's `clang`) for its built-in include paths and macros, once per group of files that share a compiler, target
and target flags. The target comes from the command (`--target`), an override, `toolchain.target`, the compiler's
name (`arm-none-eabi-gcc` means `arm-none-eabi`), or the compiler's `-dumpmachine`. The Health page lists each group,
parses one sample file of it (once per server start), and shows the first error if that fails.

Querying runs the compiler program. CodeTortoise doesn't run compilers that live inside the workspace, since a compile
database or toolchain synced from the depot could name any program there; if your toolchain is checked in, set
`toolchain.query_compilers: all`. `off` never runs a compiler (files then parse without the toolchain's built-in
include paths and macros). Server startup runs no compiler; the Health page and reviews do.

A workspace added in the UI runs compilers and loads libclang only from the folders in `server.toolchain_folders`
(default `/usr` and `/opt`), plus the libraries `fetch-libclang` installs. A path counts by where it really leads, links
followed, and that real file is what runs or loads. A compiler elsewhere isn't run, and the Health page says why; a
library elsewhere is passed over for the next one in the order below.

Nor does such a workspace run or load anything that someone other than you (the account the server runs as) or root
can change. That covers the compiler and every folder and link on the way to it, and the library where it really is
(links to it followed first) with every folder above it. For gcc it also covers each folder gcc names when asked where
it looks (`gcc -print-search-dirs`): no one else may change or add a `cc1`, `cc1plus` or `specs` file there, since a
specs file can have gcc load any program. All of these must belong to you or root, and no one else may write to them.
Two exceptions:
- Your own private group may write. That is a group named after you with no other members, whether listed in it or
  having it as their own group: the default on Debian and Ubuntu. An access list (ACL) that names others takes that
  away, and so does one the server can't read; NFSv4 access lists aren't read.
- Others may write to a folder with the sticky bit set, like `/tmp`, since that bit keeps them from renaming or
  removing what isn't theirs. It doesn't keep them from adding a file gcc looks for, so a folder gcc searches gets no
  such exception.

Otherwise the Health page names the file or folder and the command that fixes it, such as `chmod o-w /opt/tools/bin`.
For a compiler in the `bin` folder of a toolchain installed in a folder of its own inside a toolchain folder (gcc in
`/opt/tools/bin`), it also gives the command that fixes everything in that folder at once, such as `chmod -R go-w
/opt/tools`. It never gives one for a folder programs share, such as `/usr/local`, nor for one that is, lies in or holds
another account's home. For a folder another account owns, moving the toolchain to a folder only you and root can change
is the other way, and for another account's home the only one. Fix it and press Recheck. The server's log says each
refusal as well, once for each workspace and naming it, as soon as a review or the Health page meets it. On most
machines `/usr` and `/opt` belong to root alone, so nothing there is refused. Debian installed before version 10
(buster) is one exception: there `/usr/local` and the folders in it belong to the group `staff`, which may write to
them, so a toolchain under `/usr/local` is refused until `sudo chmod g-w` is run on the folders named (members of
`staff` then can't install there).

The workspace in tortoise.yaml isn't held to any of this, and its own folder never counts as a toolchain folder; a
workspace added in the UI can't overlap one. Two things aren't checked: the shared libraries a compiler or libclang
loads in turn (they usually sit in the same checked folders, where no one else can add or swap a file), and where the
server's own environment and `PATH` point gcc. So list only folders that hold programs you installed.

libclang only parses, so one upstream library handles every standard target (ARM, AArch64, RISC-V, x86, MIPS,
PowerPC). A newer library knows more recent flags. The library for a group is, in order: an override's or
`toolchain.libclang`; the one next to a clang compiler (that toolchain's own, for vendor forks); the newest under
`toolchain.search_paths`; one installed with `codetortoise fetch-libclang`; the newest system LLVM
(`/usr/lib/llvm-*`); the one bundled with CodeTortoise (18.1.1). Groups that need different libraries parse in
separate worker processes.

A toolchain's own library (an override's or `toolchain.libclang`, or the one next to a clang compiler) is told where
that toolchain is installed (`-ccc-install-dir`, the compiler's real folder), so it finds the toolchain's target
headers (`<bin>/../target/<arch>/include` and the like) the way the compiler does, even when compilers may not run.
When the compiler may run, its include paths are added too, but not its macros, which the library defines itself.
Each group gets only its own compiler's paths, so files of one target never see another target's headers. When a
compiler can't be run or misses a folder, name it with an override's `system_include_dirs`.

```bash
uv run --project backend codetortoise fetch-libclang --config tortoise.yaml       # LLVM 23.1.2, ~2 GB streamed, ~230 MB kept
uv run --project backend codetortoise fetch-libclang --config tortoise.yaml \
    --from LLVM-23.1.2-Linux-X64.tar.xz                                          # offline: a copied release archive
uv run --project backend codetortoise check-parse --config tortoise.yaml src/drivers/uart.c
```

`fetch-libclang` checks the archive's SHA-256 against the digest GitHub publishes (or a pinned one, or `--sha256`).
`check-parse` shows how one file is parsed: the compile entry and database used, the compiler, target and library,
the exact arguments, the result and the first errors. Run it on the server when a review's `facts` stage says files
fell back to tree-sitter; the stage message names the most common problem.

Compilers that are neither GCC- nor clang-compatible (IAR, TI `cl6x`, Green Hills, Tasking) aren't supported yet.

## Enterprise environments

### Access and protections

- Everything shown is read **as the owner** of the review's workspace. The owner's ticket must have `read` (not just `list`) on every depot path
  the changelists touch and on the workspace's view. Without it, files appear as warnings and context code can't be
  fetched.
- **Viewers see what the owner's workspace can see.** Anyone who can sign in to a Perforce server can open every
  shared review of every workspace on that server and fetch any synced file in those workspaces; a review on another server
  needs a sign-in on that server. Their own Perforce protections are not yet applied to what they read (per-file access
  is planned). If you host code that is restricted to a subset of users, run a separate instance per audience, or put it
  in a workspace on a Perforce server that only that audience can sign in to, with a view that contains only what that
  audience may read.
- **Workspace owners point the server at this host's folders.** Adding or editing a workspace points the server at
  folders and compile databases on this machine, which it reads as the service user, and that account holds every
  Perforce server's access. Anyone who owns a workspace can add others and make their users owners.
- **Only you choose what runs.** The settings under **Advanced** that name programs or libraries the server runs or
  loads (`toolchain.clang`, `libclang`, `search_paths` and `query_compilers`, and an override's `clang` and `libclang`)
  are set only by the owner of the workspace in tortoise.yaml; another owner editing a workspace keeps what is there.
  Whatever its settings or compile databases name, a workspace added in the UI runs compilers and loads libclang only
  from `server.toolchain_folders`, and only ones that no one but you and root can change; its folder can't overlap one
  (see
  [Toolchains and libclang](#toolchains-and-libclang)). A server started without a workspace in tortoise.yaml has no
  such owner, so these settings can't be set in the UI there.
- Only paths that map into the base workspace are served. Wildcards, revision specifiers and paths outside the client
  view are refused (HTTP 403), binary files are refused (415), and files over 2 MiB are refused (413).
- Restricted changelists can be reviewed only if the owner can `describe` them.

### Tickets and session timeouts

Perforce tickets expire. The default group timeout is 12 hours, and a server with an expired ticket fails every review
with *"Your session has expired, please login again."* Options, best first:

1. Ask your Perforce admins to put the owner (or a dedicated read-only service user that acts as the owner) in a group
   with a longer `Timeout`, for example a week, or a `PasswordTimeout` policy you agree on.
2. Renew from cron with a ticket the service can use from any host: `p4 login -a < /path/to/secret` (keep the secret
   readable only by the service user).
3. Re-run `p4 login -a` by hand after the Health page shows the `p4 client` check failing.

Use `p4 login -a` (all hosts), not a host-locked ticket. The owner's ticket is also presented to Swarm, which runs on
another host.

### SSL, Unicode and network topology

- **SSL ports** (`ssl:host:1666`): run `p4 trust -y` once as the service user. Re-run it when the server's certificate
  changes, otherwise every call fails with a fingerprint mismatch.
- **Unicode-mode servers**: set `P4CHARSET=utf8` (or your server's charset) in the service environment. File contents
  are decoded as UTF-8, and undecodable bytes become replacement characters without shifting line numbers.
- **Proxies (`p4p`)**: fine. `p4 print` benefits from the cache. Point `p4port` at the proxy.
- **Edge and commit servers**: point `p4port` at the server where the changes live. Shelves created on an edge server
  are local to that edge unless they are promoted (`p4 shelve -p`, or `dm.shelve.promote=1` on the edge). Either run
  CodeTortoise against the same edge your developers shelve on, or ask them to promote shelves meant for review.
  Submitted changelists work from any server that has them.
- **Brokers (`p4broker`)**: the broker must allow the read-only commands listed above plus `login -p`.
- **Large servers**: CodeTortoise runs a handful of commands per review (`describe`, one `where`, one `print` per
  changed file revision, `fstat`/`print` for context files on demand). It never runs `sync`, `opened` or wide
  `files //...` queries.

### Scale and performance

- `codetortoise index` scans the workspace with tree-sitter: roughly 1,000 files in a few seconds. Re-run it after
  large syncs (the Health page has a Rebuild button).
- A review parses only the translation units it needs: the changed files, their callers up to `analysis.caller_hops`,
  and a sample for header fan-out. This is capped by `tu_budget` and parsed by `workers` processes. A changed source
  past the budget is still read by tree-sitter, and the `tu_select` stage says so (degraded). For a 5,000-TU codebase,
  start with the defaults and raise `workers` to your core count.
- libclang runs out of process with crash isolation. A file that crashes the parser falls back to tree-sitter facts,
  is marked "degraded", and does not stop the review.

### LLM and data egress

With `llm` configured, snippets of changed functions and their callers, plus the analysis findings, are sent to that
endpoint. `llm.strong` gets such code too, and the [guided read](#guided-read) sends more of it. Use an on-prem or
contractually approved endpoint: any OpenAI-compatible server (vLLM, LM Studio, Azure OpenAI, …) with `api: chat`, the
OpenAI Responses API with `api: responses`, or the Anthropic Messages API with `api: messages`. `llm.strong` takes the
same `api` and `max_output_tokens` keys. Leave `llm` out to keep everything on the host. A review is then its changes
and comments; with `analysis.without_ai: full` it still shows every flow and annotation, in built-in text.

LLM text follows a house style: the Microsoft Writing Style Guide (you, active voice, short sentences, plain words) and
one Diátaxis mode per output (narratives and explanations are explanation, verification steps are a how-to, flow
titles are headlines; facts and evidence stay deterministic reference). Text that breaks a checkable rule is dropped in
favour of the deterministic text, and the LLM stage says how many outputs were dropped (`backend/codetortoise/llm/style.py`).

### AI calls on a budget

A function that newly writes a field other code uses is a *side effect*: normal, and shown neutral. When a review runs
the AI judges up to `upfront_side_effects` of them and marks one red only when the code shows a clear hazard or breaks
an assumption other code makes, with its reason; **Explain** in a side effect's `Explain ▾` menu judges it too. With
`without_ai: full` and no AI, they stay neutral, marked "not yet assessed".

When a review runs, `llm` also writes the change summary, up to `upfront_flows` flow narratives, up to `upfront_stories`
story titles with their summaries, up to `upfront_findings` explanations of high findings, and an account of each story
about behaviour. With `llm.strong`, that model forms the stories, judges their findings, and writes the thread text, the
introduction and the design text. The [guided read](#guided-read) comes after the run. The rest is written when someone
asks, once, and shown to everyone: **Explain** in a flow's or a finding's `Explain ▾` menu, **Summarise** in a changed
file's `Summarise ▾` menu. Type `@tortoise` in any comment (the `@` menu offers it), or pick **Ask a question…** in one
of those menus, to ask the AI about that thread or item; it reads the functions, callers, declarations and files it
needs from this review and the workspace, in up to `per_mention` rounds, and answers in the thread with what it read.
The whole answer counts as one AI call; the owner can change the rounds per review in the AI usage panel.

Every call is recorded and checked against `llm.budget` before it is made. On the review page, **AI calls used · 57 of
200** in the `⋯` menu opens the review's usage (by person, by purpose, every call); the owner raises the review's budget
there. Once 90% of the budget is used, an **AI 180/200** pill in the header opens it too. The Health page shows the
limits and today's total.

### Guided read

The guided read is the page a review with AI opens with: its changes grouped into batches that each serve one purpose, the
issue and the solution of each batch, and an opening for the whole. Each reason stands with the exact words of the
changelist's description, or of a comment in the code, that it rests on. What the description leaves open (what triggered
the change, or who noticed) the change's creator is asked; until they answer, reviewers read that no reason was given.

The server makes one in the background after each run of a review with AI. When it fails, or a batch gets no
explanation, the page says so and the owner can **Try again**. A new one never has less than the one before: a batch
whose text couldn't be written keeps the one it had. An answer or **Try again** doesn't put the changes in other batches,
also when another model is configured by then, which may write the texts otherwise; a re-run of the review may, and so may
`guided-read --fresh`. Only a re-run takes in a changed design context or changed callers: when a file outside the change was
edited since, the page goes on showing its lines as the run found them, and a note names it. Where they aren't in the file as they
were, new animations show none of its lines, and one that is changed goes on with those that it has.
Without a model there is none, and a review opens on its Changes page, or on Explore with `analysis.without_ai: full`.

#### Its two sides

| | The creator | A reviewer |
|---|---|---|
| **Who** | The owner of the review's workspace | Everybody else who signs in |
| **Before sharing** | Their points, and **What reviewers see** | *Not shared*, and whose review it is |
| **After sharing** | The same, and what reviewers get | The issue, the solution, the code and the comments on them |
| **The issue and the solution** | Can have them written again | Read what the creator shows |
| **Animations** | Can confirm, change and remove them | Can play them, and read whether the creator confirmed them |
| **Explore** | All of it | The code, files, changelists, map and call graph |

**Share with reviewers** works at any time, also while the explanation is being written or when it failed. A review that gets
no explanation is open to everybody from the start.

#### Animations

They are off unless `llm.budget.scenes_per_review` is at least 4 and there is an `llm.strong`. That model then draws them
after each guided read: one for each batch that repairs, adds or changes something, those that reach furthest first, and
then one for each point that the creator has to fix. A second call checks each against the code, and one that is wrong goes
back once. They are stored with the review.

Reviewers read under a batch's animation *Suggested by AI. Not confirmed by the creator.* until its creator presses
**Confirm**, or **Use this** for one that they asked for; then it says who confirmed it. Beside that, or in its `⋯`, the creator has:

- **Change something**: it is drawn again as they say, in at most 300 characters.
- **Another idea**: it is drawn again in another way.
- **Remove**: there is none any more, for reviewers neither.
- **Undo**: takes back what was done last.

Where the model's service couldn't be reached or refused, some animations are missing. The creator's overview, and the slide of
each, say so and why. **Draw what is missing** has only those drawn, from the calls that the run has left for animations; without
enough of them, or with animations turned off, there is no button. One that the model declined isn't missing. In a review that was
explained by a version before this one, nothing says which are missing, and there is no button; a new explanation brings both.
Reviewers read nothing of it.

An animation for a point is seen by the creator alone. A point without one has **Animate this point**.

What was drawn on request waits until its creator presses **Show it**, also over a restart. That puts it in place for them
and for reviewers at the same moment; until then only the creator is told of it. While the review is explained again it
can't be shown, and goes on waiting. A page that is open offers what has changed instead of swapping it in. What the creator
did, and a drawing that waits, hold in later runs for as long as the lines that the animation shows are unchanged and its
batch, or its point, is there.

#### The issue or the solution written again

Where a text of a batch is wrong, its creator presses `⋯` under it, in **What reviewers see**, then **Write it again…**, and
says in a sentence, of at most 300 characters, what is wrong with it. This needs an `llm.strong`, and no animations. The model
gets the same code and descriptions as at the first writing, and what it writes goes through the same checks. What the creator
says is no source: when the code shown says otherwise, or nothing shown says it, the text stays, and the page says why. A
reason that stands nowhere belongs in **Write the reason**, among the creator's points.

The new text waits until its creator presses **Show it**, as an animation does; until then only the creator is told of it.
**Undo**, in the `⋯`, brings back the text before, for everybody. Comments on the batch, and who marked it **Looks good**,
stay. A page that is open offers the new text as an **Update**, on the slide that its reader is on.

**Edit the text…**, first in the same `⋯`, lets the creator correct the title and the text by hand. It needs no model, stands for
everybody as soon as it is saved, says who edited it, and is taken back with **Undo**. When the batch is explained anew, the edited text
stays and the AI's waits. When the code of the batch was changed the new text stands, and **Put mine back** brings back theirs.

A text that was written again, and one that waits, hold in later runs for as long as all changed lines of the batch are the
same. When one of them changes, or a creator gives a reason for the batch, it is explained anew instead, and its creator reads
there that their text is gone.

#### The command

The `guided-read` command makes a read without a server, stores it with the review and prints a summary. `--out FILE`
writes it as one HTML file, to read on any device, a phone too, and to judge: each chapter ends with Right, Thin or
Wrong, two short questions and a note, and a button copies all the answers as text. The file holds the code it speaks
of, and the AI's raw notes and findings, so it is for the review's creator alone. The review must have run with its analysis, not as changes only.

```bash
uv run --project backend codetortoise guided-read --config tortoise.yaml 12 --dry-run   # sends nothing: the parts, and an estimate
uv run --project backend codetortoise guided-read --config tortoise.yaml 12 --out read.html
```

#### What is sent

A read sends the changed code, the code that uses it or lies behind it, the changelists' descriptions, the reasons that the
creator gave, the review's design context and the open checks to the strong model, or to `llm` when that is the only one.
With both, `llm` is asked when the strong model fails. An animation sends the same for its batch, with the issue and the
solution or the point that it has to show, and the call paths that lead to the code, to the strong model alone. One that is
drawn again also sends the present animation and what the creator wished for. A text that is written again sends the same as
a read does for its batch, with both of its texts and what the creator said is wrong, to the strong model alone. The check of
the new text sends that text to the same model with all that a read sends for the batch: its code, the code that uses it or
lies behind it, the changelists' descriptions, the reasons that the creator gave, the design context and the open checks. Where
that is too long for one call, the other code goes only as far as the text cites it. Neither the texts that stand nor what the
creator said is wrong go along. Comments made in the review are sent for none of
these, only for an answer of `@tortoise`.

#### How many calls

| For | Calls | Allowance | Off with |
|---|---|---|---|
| The guided read | One for each batch and 5 more | `llm.budget.read_per_review`: 40 in each run | `analysis.guided_read: false` |
| Animations | 2 each, at most 4 | `llm.budget.scenes_per_review`: 0 unless set, in each run | `scenes_per_review: 0`, or without `llm.strong` |
| Animations on request | 2 each, at most 4 | 20 for each review, in all its runs together; no setting | The same |
| A text written again | 2 at most | The same 20 | Leaving `llm.strong` out |
| `@tortoise`, **Explain** and the like | 1 each | `llm.budget.per_review` and `per_person_daily` | Leaving `llm` out |

None of these takes from another's allowance, but for the 20 that animations on request and texts share. A failed call counts,
since it may have cost tokens; only of those 20 a call that the model's service refused before the model wrote anything doesn't. With
`guided_read: false` a new review gets neither an explanation nor animations, opens on Explore and is open to everybody at once. The
reviews that there are lose theirs with their next run, and one that was never shared stays closed to others until its
creator shares it. A review that still has its explanation can have its animations drawn again and its texts written again.
With `read_per_review: 0` nothing is sent for an explanation, but a new review is still a draft that waits for its creator
to share it. No animation is started with fewer than 4 calls left, and no text with fewer than 2; what is being drawn or
written keeps the calls that it may still need. When too few of the 20 are left, confirming, removing, **Show it** and
undoing still work.

The guided read has one step for the reasons, one that checks them, one for the batches, one for each batch's issue and
solution, one that checks what was written, and one for the opening. A step usually takes one call, and two when its answer
has to be put right or completed; in a large change the checks can take more. At worst a step takes four: the strong model,
the strong model again from the start, then `llm`, and one more for the same reason (three with only one model). So a change
in 6 batches takes 11 calls, or all 40 at worst. `--dry-run` estimates what a change of yours sends.

Measured once, on a public change of 4 changelists in 6 batches, with a price of $4 for a million tokens in and $20 for a
million out:

| For | Calls | Tokens in | Tokens out | About |
|---|---|---|---|---|
| The guided read | 17 | 582,000 | 38,000 | $3.10 |
| The 7 animations that are drawn by themselves: 5 batches, 2 points to fix | 14 | 554,000 | 78,000 | $3.80 |
| A text written again | 1 to 2 | | | $0.02 to $0.16 |
| An animation changed | 2 | | | $0.39 to $0.53 |

Each call counts against `llm.budget.read_per_review`, which is the read's alone: 40 calls by default for each run of the
review. Running the review again starts a new count, while Try again and this command go on with the last run's, also
with `--fresh`. So each run can cost up to 40 calls for the read, besides what is left of the analysis's own
`llm.budget.tier1_per_review`, which counts all runs of a review together. Raise the read's for changes in many batches; with
0 nothing is asked for a read. When it is reached, or the only model can't be reached, the batches that reach least stay unexplained.
The model's replies are kept with the review as they arrive, so running it again, also after Ctrl-C, asks only about
what changed; `--fresh` asks for everything again. A review can have only one guided read in the making at a time. With
the Anthropic Messages API:

```yaml
llm:
  strong:
    base_url: "https://api.anthropic.com/v1"
    model: "claude-opus-5-6"
    api: messages
    temperature: null               # leaves it out of requests; some models reject it
    max_output_tokens: 16000        # the default of 8192 can cut a long chapter short
    key_env: TORTOISE_STRONG_KEY    # name of the environment variable holding the key
```

### Swarm

Set `swarm.url`. When the owner signs in, CodeTortoise can read the Swarm review attached to each CL, create a Swarm
review for a shelved CL, and post a summary comment with a link back to the review. The owner reads the text before it
is sent. In what the AI, the code or an author wrote, an `@name` gets a space, so that it notifies nobody, and so does what
would make a link. The owner is asked again when this review's summary already went to that Swarm review. When Swarm doesn't answer in
time the comment may have arrived, or the review may have been made, all the same: look there before you try again.
Swarm is never required: if it is down or the owner hasn't signed in, reviews still run.

## Running it as a service

Run it as a dedicated OS user that owns the workspace, the tickets file and `data_dir`. A systemd unit, for example:

```ini
# /etc/systemd/system/codetortoise.service
[Unit]
Description=CodeTortoise review server
After=network-online.target

[Service]
User=codetortoise
WorkingDirectory=/opt/codetortoise
EnvironmentFile=/etc/codetortoise/env     # P4PORT, P4USER, P4CLIENT, P4TICKETS, P4CHARSET, TORTOISE_LLM_KEY
ExecStart=/usr/local/bin/uv run --project /opt/codetortoise/backend codetortoise serve --config /etc/codetortoise/tortoise.yaml
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

The app speaks plain HTTP unless `server.tls_cert` and `server.tls_key` are set. On a network address over plain HTTP
it prints a warning at startup and every page shows a "Not encrypted" banner. Beyond a trusted LAN or VPN, set the
certificate or put it behind a TLS-terminating reverse proxy (nginx, Caddy, your ingress), and set `server.public_url`
to the HTTPS address. Proxy `/api/reviews/*/events` without buffering
(server-sent events), for example `proxy_buffering off;` in nginx. Sessions are HTTP-only cookies. There is no built-in
sign-in rate limit; Perforce's own login policies apply.

Back up `data_dir` (`tortoise.db` holds reviews and comments). To upgrade: pull, `uv sync`, `npm ci && npm run build`,
restart. Reviews keep working across upgrades, and re-running a review rebuilds its board with the new analysis.
To go back to a version before reviews were shared, restore the backup from before the upgrade: a review that such a version
makes in the newer database is not shared once you upgrade again, until its creator presses "Share with reviewers".

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `config error: owner is not set` (or `workspace.p4port`, `workspace.client`) | The value isn't in `tortoise.yaml`, the P4CONFIG file or the environment. The message says where it looked. Run `p4 set` in the workspace as the service user, or put the value in `tortoise.yaml`. |
| Health shows the wrong server or client | A P4CONFIG file or environment variable you didn't expect is in effect. The Health page lists where each value came from; `p4 set` in the workspace shows the same. |
| `ingest failed: … Your session has expired, please login again` | The service user's ticket expired. Run `p4 login -a` and see [Tickets and session timeouts](#tickets-and-session-timeouts). |
| Health: `p4 client` fails with `Root=…` | `workspace.root` is not the client's `Root` or an `AltRoots` entry. Fix the config or the client spec. |
| `The authenticity of '…' can't be established` / fingerprint mismatch | Run `p4 trust -y` (again) as the service user. |
| `Unicode server permits only unicode enabled clients` | Set `P4CHARSET` in the service environment. |
| `CL … is pending with no shelved files` | The CL isn't shelved, or it was shelved on another edge server. See [SSL, Unicode and network topology](#ssl-unicode-and-network-topology). |
| Files listed as warnings ("content unavailable", "not in client view") | The owner lacks `read` on those paths, or the client view doesn't map them. |
| `facts` stage degraded, "fell back to tree-sitter" | Run `codetortoise check-parse` on one of the files: it shows the compile entry, compiler, target, library and first errors. Common causes: the build's compiler isn't on this machine (set `toolchain.clang`), a missing generated header, a target libclang doesn't know (set `toolchain.target`, or a vendor `libclang`). See [Toolchains and libclang](#toolchains-and-libclang). |
| Board warns about workspace drift, or the review page's `⋯` menu has an amber dot and a **Workspace drift · N** item (its panel lists the files) | The workspace isn't at the CL's base revision. Sync it, or expect context code to differ from what was analysed. |
| `llm` stage degraded | The endpoint is unreachable or rejected the request. Reviews are complete without it. Check `llm.base_url` and the key variable. |
| Swarm actions missing | The owner hasn't signed in since the server started, or `swarm.url` is wrong. |

## Development

```bash
cd backend && uv run pytest && uv run ruff check codetortoise tests
cd frontend && npm test && npx tsc --noEmit && npx tsc --noEmit -p e2e && npm run build && npm run e2e
```

A local Perforce + Swarm + libgit2 lab for end-to-end checks lives in `lab/` (see `lab/README.md`).
Design: `docs/superpowers/specs/2026-09-29-codetortoise-design.md` (M1) and
`docs/superpowers/specs/2026-10-01-review-board-design.md` (review board, themes, landing page).
