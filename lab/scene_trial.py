#!/usr/bin/env python3
"""Tries animated scenes on public bug fixes, before anything of them is built into CodeTortoise (spec
2026-12-25-animated-scenes §8). Picks the changes by rule, asks the model as the product would, and makes one page to judge
them by. See lab/README.md, "Animated scenes on public changes".

  lab/scene_trial.py pick|dry-run|run|wish|page --out DIR [--config FILE] [--repos DIR] [--only ID] [--limit 15]
                     [--no-stills] [--texts-from DIR]

Only `run` and `wish` send anything. The key comes from the environment variable that the config names, and is never written
anywhere. Everything the page is made of stays in DIR, which is no place for commits.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
import yaml  # noqa: E402

from codetortoise.board import is_test_path  # noqa: E402
from codetortoise.config import ConfigError, LlmBudget, StrongLlmConfig, load_config  # noqa: E402
from codetortoise.cparse import CallSite, FuncDef, ParsedFile, parse_source  # noqa: E402
from codetortoise.gates import Sources  # noqa: E402
from codetortoise.guided.background import Hit, Used, declared_type, how_used, record_of, with_background  # noqa: E402
from codetortoise.guided.blobs import REPLIES  # noqa: E402
from codetortoise.guided.facts import ChapterFacts  # noqa: E402
from codetortoise.guided.model import Batch, BatchCl, Chapter, Snippet  # noqa: E402
from codetortoise.guided.source import _call_of, _Code, _declared_by, _within  # noqa: E402
from codetortoise.linediff import edits, lines, matched_opcodes  # noqa: E402
from codetortoise.llm import chapter_prompt, request_log, scene_prompt  # noqa: E402
from codetortoise.llm.chapter_words import sentences  # noqa: E402
from codetortoise.llm.chapters import PURPOSE as CHAPTER  # noqa: E402
from codetortoise.llm.chapters import write_chapter  # noqa: E402
from codetortoise.llm.client import LlmClient  # noqa: E402
from codetortoise.llm.ledger import Ledger, Refused  # noqa: E402
from codetortoise.llm.replies import Asker  # noqa: E402
from codetortoise.llm.scene_judge import checked  # noqa: E402
from codetortoise.llm.scene_prompt import Subject, files_of  # noqa: E402
from codetortoise.llm.tiers import TiersFailed  # noqa: E402
from codetortoise.scenes.check import rows  # noqa: E402
from codetortoise.scenes.model import Scene  # noqa: E402
from codetortoise.store import Store  # noqa: E402

PROJECTS = ["git/git", "lwip-tcpip/lwip", "facebook/zstd", "facebook/rocksdb", "FreeRTOS/FreeRTOS-Kernel"]
TYPO_IN = "git/git"
CHOSEN, SPARES = 2, 5                 # of each project
CODE = (".c", ".h", ".cc", ".cpp")
TESTS = "t/"                          # where git keeps its tests, which `is_test_path` doesn't know
CHANGED, FILES, SENTENCES, TYPO_LINES = (5, 150), 4, 2, (1, 3)
FILES_READ = 40                       # files looked through for the declaration of a plain name
WHOLE, AROUND, HEAD, NEAR = 120, 200, 3, 3       # lines: of a changed function; of all the functions round it; of a long one's
                                                 # start; and round a change outside functions
CALL_NEAR = 12                        # and round a call in a long function

IN, OUT, CACHED, CACHE_WRITE = 4.0, 20.0, 0.2, 8.0         # dollars per million tokens of claude-opus-5-6; no cache is asked for
IMAGE_TOKENS = 4784                   # the most that model sees of one image
OVERHEAD = 2000                       # tokens a request may have beyond its text
LIMIT_USD = 15.0
TIMEOUT = 900.0                       # seconds: replies don't stream, and one that times out is paid for and lost
JOBS = 3
OVERLOADED = (503, 529)               # answers that say that nothing was done; after another 5xx nobody knows

BY_HAND = "it was stopped by hand"
LEFT = "largest: the run ended before the reply"
FAILING = "the server can't be reached or keeps failing"

SCRIPT = ROOT / "frontend" / "dist-scenes" / "scenes.js"
BUILD = "cd frontend && npx vite build --config vite.scenes.config.ts"


def die(msg: str) -> None:
    print(f"{Path(sys.argv[0]).stem}: {msg}", file=sys.stderr)
    sys.exit(1)


def write_json(path: Path, value: object) -> None:
    """Whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    new.write_text(json.dumps(value, ensure_ascii=False, indent=1).encode("utf-8", "replace").decode())
    new.replace(path)


def read_json(path: Path, otherwise: object = None) -> object:
    return json.loads(path.read_text()) if path.exists() else otherwise


# ------------------------------------------------------------------ git
class Missing(Exception):
    """Something isn't in the clone."""


class Git:
    """Reads a clone, and never fetches what isn't in it."""

    def __init__(self, repo: Path):
        self.repo = repo
        self.env = os.environ | {"GIT_NO_LAZY_FETCH": "1", "GIT_LITERAL_PATHSPECS": "1", "GIT_TERMINAL_PROMPT": "0"}

    def __call__(self, *args: str) -> bytes:
        r = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, env=self.env)
        if r.returncode:
            raise Missing(f"git {args[0]}: {r.stderr.decode(errors='replace').strip()[:300]}")
        return r.stdout

    def grep(self, *args: str) -> bytes:
        """What `git grep` finds, which ends with 1 and no word when that is nothing."""
        r = subprocess.run(["git", "-C", str(self.repo), "grep", *args], capture_output=True, env=self.env)
        if r.returncode > 1 or r.returncode and r.stderr:
            raise Missing(f"git grep: {r.stderr.decode(errors='replace').strip()[:300]}")
        return r.stdout

    def branch(self) -> str:
        """The default branch, as its server names it, or else what is checked out."""
        with contextlib.suppress(Missing):
            self("rev-parse", "--verify", "-q", "origin/HEAD^{commit}")
            return "origin/HEAD"
        return "HEAD"

    def log(self, start: str) -> Iterator[Commit]:
        """Newest first."""
        with subprocess.Popen(["git", "-C", str(self.repo), "log", "-z", "--format=%H %P%n%B", start], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=self.env) as p:
            left = b""
            try:
                while block := p.stdout.read(1 << 16):
                    *done, left = (left + block).split(b"\0")
                    yield from map(Commit.read, done)
                if left:
                    yield Commit.read(left)
            finally:
                p.stdout.close()
                p.terminate()


@dataclass
class Commit:
    sha: str
    parents: list[str]
    message: str

    @classmethod
    def read(cls, raw: bytes) -> Commit:
        head, _, message = raw.decode(errors="replace").partition("\n")
        sha, *parents = head.split()
        return cls(sha, parents, message.strip())

    @property
    def subject(self) -> str:
        return self.message.partition("\n")[0].strip()

    @property
    def body(self) -> str:
        """Without the subject, and the trailers at the end."""
        out = self.message.split("\n")[1:]
        while out and _TRAILER.fullmatch(out[-1]):
            out.pop()
        return "\n".join(out).strip()


_TRAILER = re.compile(r"\s*|\(cherry picked from .*\)|(?:[A-Z][a-z]+(?:-[A-Za-z]+)+|(?:Reviewed|Pulled|Tested|Imported) By|"
                      r"Differential Revision|Pull Request resolved|fbshipit-source-id|Fixes|Closes|Resolves|Refs?|Bug|Link|"
                      r"C[Cc])\s*:.*")
_FIX = re.compile(r"\b(?:bug|hot)?fix(?:e[sd]|ing)?\b", re.I)


@dataclass
class Changed:
    """One code file of a commit. Its path is the new one, or the old one if it is gone."""
    path: str
    old: str                          # blob ids; "": there is none
    new: str
    count: int                        # lines added and removed


def changed_files(git: Git, c: Commit) -> list[Changed]:
    """The code files, without tests. Raises Missing."""
    args = ("diff-tree", "-r", "-M", "-z", "--no-commit-id", "--no-ext-diff", "--no-textconv")
    count: dict[str, int] = {}
    left = iter(git(*args, "--numstat", c.parents[0], c.sha).decode(errors="replace").split("\0"))
    for row in left:
        if row:
            added, removed, path = row.split("\t", 2)
            if not path:                                   # renamed: the old path and the new one follow
                _, path = next(left), next(left)
            count[path] = 0 if added == "-" else int(added) + int(removed)
    out = []
    left = iter(git(*args, "--raw", "--abbrev=64", c.parents[0], c.sha).decode(errors="replace").split("\0"))
    for row in left:
        if row:
            *_, old, new, status = row.split()
            path = next(left)
            if status[0] in "RC":
                path = next(left)
            if PurePosixPath(path).suffix in CODE and not is_test_path(path) and not path.startswith(TESTS) and count.get(path):
                out.append(Changed(path, *("" if set(i) == {"0"} else i for i in (old, new)), count[path]))
    return out


def texts(git: Git, f: Changed) -> tuple[str, str]:
    return tuple(git("cat-file", "blob", i).decode(errors="replace") if i else "" for i in (f.old, f.new))


# ------------------------------------------------------------------ the choice (§8), by rule and not by taste
def said(body: str) -> int:
    """How many sentences it has. A heading, a number or an address is none."""
    return sum(len(s.split()) > 2 for p in re.split(r"\n\s*\n", body) for s in sentences(" ".join(p.split())))


def passed_over(git: Git, c: Commit) -> str:
    """Why a commit isn't chosen; "" when it is."""
    if len(c.parents) > 1:
        return "a merge"
    if not c.parents:
        return "its parent isn't in the clone"
    if re.match(r"Revert\b", c.subject) or "This reverts commit" in c.message:
        return "a revert"
    if not _FIX.search(c.message):
        return 'doesn\'t say "fix"'
    if said(c.body) < SENTENCES:
        return f"its body has fewer than {SENTENCES} sentences"
    try:
        files = changed_files(git, c)
        n = sum(f.count for f in files)
        if not files:
            return "changes no code outside tests"
        if n < CHANGED[0]:
            return f"changes fewer than {CHANGED[0]} lines of code"
        if n > CHANGED[1]:
            return f"changes more than {CHANGED[1]} lines of code"
        if len(files) > FILES:
            return f"changes more than {FILES} code files"
        for f in files:
            texts(git, f)
    except Missing:
        return "not all of it is in the clone"
    return ""


def is_typo(git: Git, c: Commit) -> bool:
    if len(c.parents) != 1 or not re.search(r"\btypos?\b", c.subject, re.I) or re.match(r"Revert\b", c.subject):
        return False
    try:
        files = changed_files(git, c)
        return len(files) == 1 and TYPO_LINES[0] <= files[0].count <= TYPO_LINES[1] and any(texts(git, files[0]))
    except Missing:
        return False


def change_id(project: str, sha: str) -> str:
    return f"{project.rsplit('/', 1)[-1].lower()}-{sha[:8]}"


def link(project: str, sha: str) -> str:
    return f"https://github.com/{project}/commit/{sha}"


def pick_from(git: Git, project: str) -> tuple[list[tuple[str, Commit]], Counter[str]]:
    """The project's changes, each with its state, and how many commits before the last of them were passed over for what."""
    out: list[tuple[str, Commit]] = []
    why: Counter[str] = Counter()
    for c in git.log(git.branch()):
        if reason := passed_over(git, c):
            why[reason] += 1
            continue
        out.append(("chosen" if len(out) < CHOSEN else "spare", c))
        if len(out) == CHOSEN + SPARES:
            break
    return out, why


class Clones:
    def __init__(self, folder: Path | None):
        self.folder = folder

    def __getitem__(self, project: str) -> Git:
        if self.folder is None:
            die("where are the clones? Give --repos DIR, or scene_trial.repos in the config")
        owner, name = project.split("/")
        for at in (name, f"{name}.git", f"{owner}/{name}"):
            if (self.folder / at).is_dir():
                return Git(self.folder / at)
        die(f"there is no clone of {project} in the folder of clones: it should be in {name}/. Nothing is cloned for you")


def pick(out: Path, clones: Clones) -> None:
    if (out / "changes.json").exists():
        print("Already picked (delete changes.json to pick again):")
        return show(out, clones)
    found: list[dict] = []
    gits = {p: clones[p] for p in PROJECTS}                # a missing clone is told before the long search
    for project, git in gits.items():
        picked, why = pick_from(git, project)
        found += [{"id": change_id(project, c.sha), "project": project, "sha": c.sha, "state": state} for state, c in picked]
        print(f"{project}: {len(picked)} of {CHOSEN + SPARES} found; passed over: "
              + (", ".join(f"{n} {reason}" for reason, n in why.most_common()) or "none"))
    git = gits[TYPO_IN]
    typo = next((c for c in git.log(git.branch()) if is_typo(git, c)), None)
    if typo:
        found.append({"id": change_id(TYPO_IN, typo.sha), "project": TYPO_IN, "sha": typo.sha, "state": "typo"})
    else:
        print(f"{TYPO_IN}: no typo found")
    write_json(out / "changes.json", found)
    print()
    show(out, clones)


def show(out: Path, clones: Clones) -> None:
    for c in changes(out):
        print(f"{c['state']:<7} {c['id']}  {commit(clones[c['project']], c).subject}\n        {link(c['project'], c['sha'])}")


def changes(out: Path, only: str | None = None) -> list[dict]:
    found = read_json(out / "changes.json")
    if found is None:
        die("nothing is picked yet: run `pick` first")
    if only is None:
        return found
    if not (one := [c for c in found if c["id"] == only]):
        die(f"there is no change {only}: changes.json has {', '.join(c['id'] for c in found)}")
    return one


def commit(git: Git, change: dict) -> Commit:
    return Commit.read(git("log", "-1", "--format=%H %P%n%B", change["sha"]))


# ------------------------------------------------------------------ what the model is given
def _spans(numbers: Iterable[int]) -> list[tuple[int, int]]:
    """Runs of line numbers. One line between two of them is taken along."""
    out: list[list[int]] = []
    for n in sorted(numbers):
        if out and n - out[-1][1] <= 2:
            out[-1][1] = n
        else:
            out.append([n, n])
    return [(a, b) for a, b in out]


def _near(at: Iterable[int], first: int, last: int, most: int) -> set[int]:
    """A function's lines: all, or its start and as many round `at` as `most` allows, the same number round each."""
    if last - first < most:
        return set(range(first, last + 1))
    head, at = set(range(first, first + HEAD)), [n for n in at if first <= n <= last]
    keep = head | {*at[:most - HEAD]}
    for near in range(1, most):
        more = head | {m for n in at for m in range(max(first, n - near), min(last, n + near) + 1)}
        if sum(b - a + 1 for a, b in _spans(more)) > most:
            break
        keep = more
    return keep


def name_only(parsed: ParsedFile) -> None:
    """Behind a macro, a function may be read with its type before its name, on a line of its own. The type is dropped."""
    def last(name: str) -> str:
        return (name.split() or [""])[-1]
    parsed.functions = [replace(f, qualname=last(f.qualname), name=last(f.name)) for f in parsed.functions]
    parsed.calls = [replace(c, caller=last(c.caller) if c.caller else c.caller) for c in parsed.calls]


def _scope(qualname: str) -> str:
    return qualname.rpartition("::")[0]


class _File:
    """Both versions of a file, and its functions."""

    def __init__(self, path: str, old: str, new: str):
        self.path = path
        self.text = {"before": old, "after": new}
        self.rows = {"before": lines(old), "after": lines(new)}
        self.parsed: dict[str, ParsedFile] = {"before": parse_source(path, old, "auto"), "after": parse_source(path, new, "auto")}
        for parsed in self.parsed.values():
            name_only(parsed)
        ops = [o for o in matched_opcodes(self.rows["before"], self.rows["after"]) if o[0] != "equal"]
        self.changed = {"before": {n + 1 for _, a, b, _, _ in ops for n in range(a, b)},
                        "after": {n + 1 for _, _, _, a, b in ops for n in range(a, b)}}
        self.edited = {side: sorted({n for a, b in edits(old, new, side) for n in range(a, b + 1)}) for side in ("before", "after")}

    def holder(self, side: str, n: int) -> FuncDef | None:
        """The innermost function a line is in."""
        return min((f for f in self.parsed[side].functions if f.start_line <= n <= f.end_line),
                   key=lambda f: f.end_line - f.start_line, default=None)

    def names(self) -> set[str]:
        """The changed functions. One that reads the same in both versions is none, whatever the diff takes its end for."""
        def bodies(side: str, name: str) -> list[list[str]]:
            return [self.rows[side][d.start_line - 1:d.end_line] for d in self.parsed[side].functions if d.qualname == name]
        held = {h.qualname for side in ("before", "after") for n in self.changed[side] if (h := self.holder(side, n))}
        return {name for name in held if bodies("before", name) != bodies("after", name)}

    def snippet(self, sid: str, side: str, first: int, last: int, label: str) -> Snippet:
        got = self.rows[side][first - 1:last]
        return Snippet(id=sid, path=self.path, side=side, first=first, rows=got, cls=[None] * len(got), label=label,
                       changed=[n for n in range(first, first + len(got)) if n in self.changed[side]])


def facts_of(git: Git, c: Commit) -> ChapterFacts:
    """A commit in the shape of a chapter's input. What only the analysis gives, its effects, places and checks, stays empty.
    The code behind the change is found by the rules of the product, in the commit's whole tree."""
    files = [_File(f.path, *texts(git, f)) for f in changed_files(git, c)]
    code: list[Snippet] = []
    whole: list[str] = []
    names: dict[str, set[str]] = {}                        # by path: the changed functions
    for f in files:
        names[f.path] = f.names()
        for side in ("before", "after"):
            count = len(f.rows[side])
            mine = [d for d in f.parsed[side].functions if d.qualname in names[f.path]]
            loose = [n for n in f.changed[side] if (h := f.holder(side, n)) is None or h.qualname not in names[f.path]]
            keep = {m for n in loose for m in range(max(1, n - NEAR), min(count, n + NEAR) + 1)}
            for d in mine:
                got = _near(f.edited[side], d.start_line, d.end_line, WHOLE)
                keep |= got
                whole += [d.qualname] * (side == "after" and len(got) == d.end_line - d.start_line + 1)
            for a, b in _spans(keep):
                label = ", ".join(dict.fromkeys(d.qualname for d in mine if d.start_line <= b and a <= d.end_line))
                code.append(f.snippet(f"C{len(code) + 1}", side, a, b, label))
    batch = Batch(id="B1", title=c.subject, parts=["P1"], cls=[BatchCl(cl=1, author_text=c.message)], files=[f.path for f in files])
    facts = ChapterFacts(batch=batch, code=code, whole=list(dict.fromkeys(whole)), around=_around(files, names),
                         texts={f.path: (f.rows["before"], f.rows["after"]) for f in files})
    return with_background(facts, Tree(git, c, files))


class Tree:
    """`background.Lookup` for a commit in a clone. No compiler has read it, so a field is known by its name alone, and a
    global, or a field that C++ code names without its object, by a declaration outside functions."""

    def __init__(self, git: Git, c: Commit, files: list[_File]):
        self.git, self.sha, self.files = git, c.sha, files
        old_new = {f.path: SimpleNamespace(before=f.text["before"], after=f.text["after"]) for f in files}
        self.src = Sources(SimpleNamespace(texts=old_new), self.read)
        self.codes: dict[tuple[str, str], _Code] = {}

    def read(self, path: str) -> str | None:
        with contextlib.suppress(Missing):
            return self.git("cat-file", "blob", f"{self.sha}:{path}").decode(errors="replace")
        return None

    def code(self, path: str, side: str = "after") -> _Code:
        if (path, side) not in self.codes:
            self.codes[path, side] = _Code(self.src, path, path, side)
        return self.codes[path, side]

    def grep(self, *what: str) -> list[str]:
        """The code files outside tests with a line that matches."""
        found = self.git.grep("-I", "-l", "-z", *what, self.sha)
        paths = [row.split(":", 1)[1] for row in found.decode(errors="replace").split("\0") if ":" in row]
        return [p for p in paths if PurePosixPath(p).suffix in CODE and not is_test_path(p) and not p.startswith(TESTS)]

    def used(self) -> list[Used]:
        out: dict[str, Used] = {}
        wrote: set[str] = set()
        for f in self.files:
            for side in ("after", "before"):
                code = self.code(f.path, side)
                for n in _within(code.tree.root_node, {"field_identifier", "identifier"}):
                    if code.point(n.start_point)[0] not in f.changed[side] or _declared_by(n) is not None \
                            or _call_of(n) is not None:
                        continue
                    name = n.text.decode(errors="replace")
                    member = n.parent.type == "field_expression" and n.parent.child_by_field_name("field").id == n.id
                    if not member and (name in out or not self.outside(n, name, code)):
                        continue
                    records = frozenset({record_of(n, code.src)} - {""}) if member else frozenset()
                    if name in out:
                        records |= out[name].records
                    out[name] = Used(name, kind="field" if member else "global", records=records)
                    if how_used(n, code.src, name) == "writes":
                        wrote.add(name)
        return sorted(out.values(), key=lambda u: u.name not in wrote)

    def outside(self, node, name: str, code: _Code) -> bool:
        """Whether a plain name is that of a global or a member: something outside functions declares it."""
        fn = node
        while fn is not None and fn.type != "function_definition":
            fn = fn.parent
        if name.isupper() and len(name) > 1 or fn is None or declared_type(fn, name, code.src) is not None:
            return False
        others = sorted(self.grep("-w", "-F", "-e", name), key=lambda p: (not p.endswith(".h"), p))
        for path in dict.fromkeys([code.path, *others[:FILES_READ]]):
            there = self.code(path)
            for line, row in enumerate(there.rows, 1):
                if name in row and any(self.declares(m) for m in there.mentions(name, line)):
                    return True
        return False

    @staticmethod
    def declares(node) -> bool:
        up = _declared_by(node)
        while up is not None and up.type in ("init_declarator", "pointer_declarator", "array_declarator", "reference_declarator"):
            up = up.parent
        if up is None or up.type not in ("declaration", "field_declaration"):
            return False
        while up is not None and up.type != "function_definition":
            up = up.parent
        return up is None

    def resolved(self, u: Used) -> tuple[list[Hit], set[tuple[str, int]]]:
        return [], set()

    def naming(self, u: Used) -> list[str]:
        return self.grep("-w", "-F", "-e", u.name)

    def defining(self, name: str) -> list[str]:
        """Where it stands before a bracket on a line that doesn't end a statement, or behind `#define`."""
        return self.grep("-E", "-e", rf"(^|[^A-Za-z0-9_]){name}[[:space:]]*\(([^;]*$|.*\{{)", "-e",
                         rf"^[[:space:]]*#[[:space:]]*define[[:space:]]+{name}([^A-Za-z0-9_]|$)")


_COMMENT = re.compile(r'("(?:\\.|[^"\\\n])*")|//[^\n]*|/\*.*?\*/', re.S)


_KEYWORDS = {"return", "else", "do", "case", "throw", "co_return", "co_await", "co_yield", "not", "and", "or"}


def _called(files: list[_File], f: _File, caller: FuncDef, call: CallSite) -> tuple[_File, FuncDef] | None:
    """The function of these files, as they are now, that a call means. None when that isn't sure: a neighbour that is missing
    does less harm than a false one, which the model is given as a fact."""
    rows, name = f.rows["after"], re.escape(call.callee)
    before: list[str] = []
    for n, row in enumerate(rows[call.line - 1:call.line + 4], call.line):         # the name may stand below the call's start,
        above = "".join(f"{r}\n" for r in rows[caller.start_line - 1:n - 1])       # and what it is called on, above the name
        before = [_COMMENT.sub(lambda c: c[1] or " ", above + row[:m.start()]).rstrip()
                  for m in re.finditer(rf"(?<!\w){name}\s*(?:<[^;()]*>\s*)?(?:\(|$)", row)]
        if before:
            break
    body = "\n".join(rows[caller.start_line - 1:caller.end_line])
    own = caller.signature.partition("(")[2]
    if not before or re.search(rf"\b{name}\b", own) or re.search(rf"\b{name}\s*=[^=]|\(\s*\*\s*{name}\s*\)", body) \
            or any(m.name == call.callee for g in files for m in g.parsed["after"].macros):
        return None                                        # a parameter, a variable or a macro has the name
    all_ = [(g, d) for g in files for d in g.parsed["after"].functions if d.name == call.callee]
    found = []
    for text in before:                                    # of each call by this name on the line
        inside = [_scope(caller.qualname)]
        if re.search(r">\s*::$", text):                    # of a template
            return None
        if m := re.search(r"((?:\w+\s*::\s*)*\w+)?\s*::$", text):
            of = re.sub(r"\s", "", m[1] or "")
            of = "" if of in _KEYWORDS else of             # `return ::name()`: of the outermost scope
            fits = [(g, d) for g, d in all_ if _scope(d.qualname) == of or of and _scope(d.qualname).endswith(f"::{of}")]
        elif re.search(r"(?:\.|->)$", text) and not re.search(r"\bthis\s*->$", text):
            return None                                    # on an object, whose class only a compiler knows
        else:
            fits = [(g, d) for g, d in all_ if _scope(d.qualname) == inside[0]]
            while not fits and inside[-1]:                 # outside its class, only when no other class has the name
                inside.append(_scope(inside[-1]))
                fits = [(g, d) for g, d in all_ if _scope(d.qualname) == inside[-1]]
                if any(_scope(d.qualname) not in inside for _, d in all_):
                    return None
        fits = [(g, d) for g, d in fits if g is f or not d.is_static]
        found.append([(g, d) for g, d in fits if g is f] or fits)
    if any(len(fits) != 1 for fits in found) or len({id(fits[0][1]) for fits in found}) != 1:
        return None                                        # overloads, or versions under #if
    return found[0][0]


def _around(files: list[_File], names: dict[str, set[str]]) -> list[Snippet]:
    """The unchanged functions of the same files that call the changed ones, then those they call, as they are now."""
    callers: dict[int, dict[str, list[int]]] = defaultdict(dict)           # by the id of a function: whom it calls, and where
    callees: dict[int, list[str]] = defaultdict(list)                      # and who calls it
    for f in files:
        for call in f.parsed["after"].calls:
            caller = f.holder("after", call.line)
            if caller is None or not (got := _called(files, f, caller, call)):
                continue
            g, d = got
            mine, its = caller.qualname in names[f.path], d.qualname in names[g.path]
            if its and not mine:
                callers[id(caller)].setdefault(d.qualname, []).append(call.line)
            elif mine and not its:
                callees[id(d)].append(caller.qualname)
    every = [(f, d) for f in files for d in f.parsed["after"].functions]
    found = [(f, d, f"calls {', '.join(callers[id(d)])}", [n for at in callers[id(d)].values() for n in at])
             for f, d in every if id(d) in callers]        # those that call first: they show what the change means to others
    found += [(f, d, f"is called by {', '.join(dict.fromkeys(callees[id(d)]))}", [])
              for f, d in every if id(d) in callees and id(d) not in callers]
    out: list[Snippet] = []
    room = AROUND
    for f, d, how, at in found:
        spans = [(d.start_line, d.end_line)]
        if d.end_line - d.start_line >= min(room, AROUND // 2) and at:       # a long one: its start, and round the calls
            near = {m for n in at for m in range(max(d.start_line, n - CALL_NEAR), min(d.end_line, n + CALL_NEAR) + 1)}
            spans = _spans(near | {*range(d.start_line, d.start_line + HEAD)})
        size = sum(b - a + 1 for a, b in spans)
        if size <= room:
            room -= size
            out += [f.snippet(f"L{len(out) + n}", "after", a, b, f"{d.qualname}, {how}") for n, (a, b) in enumerate(spans, 1)]
    return out


# ------------------------------------------------------------------ money
def _largest(body: dict) -> float:
    """What a request may cost at most: a token is at least a byte of text, and the reply ends at its limit."""
    text = images = 0
    todo: list[object] = [body]
    while todo:
        v = todo.pop()
        if isinstance(v, dict):
            kind = v.get("type")
            if kind in ("image", "image_url", "input_image"):
                images += 1
                continue
            todo += v.values()
        elif isinstance(v, list):
            todo += v
        elif isinstance(v, str):
            text += len(v.encode("utf-8", "replace"))
    most = LlmClient._sent(body)
    if not most:
        raise Refused("a request without an output limit has no largest cost")
    return ((text + images * IMAGE_TOKENS + OVERHEAD) * IN + most * OUT) / 1e6


def _reported(answer: bytes) -> tuple[float, dict] | None:
    """The cost of a reply by the tokens it reports; None when it reports none. Tokens spent on thinking are part of the
    output's in all three APIs. The Messages API counts what it reads from a cache or writes to one beside the input."""
    try:
        u = json.loads(answer)["usage"]
        sent, got = (int(u.get(a) if u.get(a) is not None else u[b]) for a, b in
                     (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens")))
        read, wrote = (int(u.get(k) or 0) for k in ("cache_read_input_tokens", "cache_creation_input_tokens"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return (sent * IN + read * CACHED + wrote * CACHE_WRITE + got * OUT) / 1e6, \
        {"input": sent, "cache_read": read, "cache_written": wrote, "output": got}


class Budget:
    """What was spent, in a file with two rows for each request, one before it is sent and one after. A request that has only
    the first, after a crash, counts with its largest cost. Once one is refused, no more are sent."""

    def __init__(self, path: Path, limit: float = LIMIT_USD):
        self.path, self.limit, self.refused = path, limit, ""
        self.room = threading.Condition()
        self.largest: dict[int, float] = {}                # of those on their way
        self.rows: dict[int, dict] = {}
        text = path.read_text() if path.exists() else ""
        self.torn = bool(text) and not text.endswith("\n")     # the next row starts on a new line
        for line in text.splitlines():
            if not line:                                   # after a row that failed once and got there after all
                continue
            try:
                row = json.loads(line)
            except ValueError:
                row = self._torn(line)
            if row:
                self.rows.setdefault(row["request"], {}).update(row)
        for n, row in self.rows.items():
            if "cost" not in row:
                self.leave(n)

    def leave(self, n: int) -> None:
        """A request whose run ends before its reply: it counts with its largest cost, and the file goes on without one."""
        self.largest.pop(n, None)
        self.rows[n] |= {"cost": self.rows[n]["largest"], "how": LEFT}

    def _torn(self, line: str) -> dict | None:
        """What a half-written row counts as. The end of a request is nothing: its start counts with its largest cost. A start
        counts as much as the largest so far, for its own can't be read."""
        n = re.match(r'\{"request": (\d+),', line)
        if int(n[1]) in self.rows if n else any("cost" not in r for r in self.rows.values()):
            return None
        return {"request": int(n[1]) if n else max(self.rows, default=0) + 1, "change": "", "what": "",
                "largest": max((r["largest"] for r in self.rows.values()), default=1.0)}

    @property
    def spent(self) -> float:
        return sum(r["cost"] for r in self.rows.values() if "cost" in r)

    def of(self, change: str) -> float:
        return sum(r.get("cost", 0) for r in self.rows.values() if r["change"] == change)

    def write(self, row: dict) -> None:
        """Adds a row. When that fails, nothing more is sent: what can't be written down can't be limited."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as f:
                f.write("\n" * self.torn + json.dumps(row) + "\n")
                f.flush()
                os.fsync(f.fileno())
        except BaseException as e:
            self.torn = True                               # part of it may be there
            self.stop(f"{self.path.name} can't be written: {e or type(e).__name__}")
            raise
        self.torn = False
        self.rows.setdefault(row["request"], {}).update(row)

    def reserve(self, change: str, what: str, largest: float, **more: object) -> int:
        """Counts a request before it is sent, or raises Refused. It waits when those on their way may yet leave room."""
        with self.room:
            while not self.refused and self.spent + sum(self.largest.values()) + largest > self.limit:
                if self.spent + largest > self.limit:
                    self.refused = (f"${self.spent:.2f} is spent, and the next request may cost ${largest:.2f}, which could pass "
                                    f"the limit of ${self.limit:.2f}")
                    self.room.notify_all()
                    break
                self.room.wait()
            if self.refused:
                raise Refused(self.refused)
            n = max(self.rows, default=0) + 1
            self.write({"request": n, "at": datetime.now(UTC).isoformat(timespec="seconds"), "change": change, "what": what,
                        "largest": round(largest, 6), **more})
            self.largest[n] = largest
            return n

    def stop(self, why: str) -> None:
        """No more requests are sent, for whatever change."""
        with self.room:
            self.refused = self.refused or why
            self.room.notify_all()

    def book(self, n: int, cost: float | None, how: str, **more: object) -> None:
        """`cost` None: nobody knows, so it is the largest."""
        with self.room:
            row = {"request": n, "cost": round(self.rows[n]["largest"] if cost is None else cost, 6), "how": how, **more}
            self.rows[n] |= row                            # it counts, whether or not it can be written
            self.largest.pop(n, None)
            self.room.notify_all()
            self.write(row)


class Metered(httpx.BaseTransport):
    """Sends one change's requests, each only when the budget has room for it. So a fresh try, a repair or a retry that the
    client makes by itself is counted too."""

    def __init__(self, inner: httpx.BaseTransport, budget: Budget, change: str, key: str):
        self.inner, self.budget, self.change, self.key, self.what = inner, budget, change, key, ""

    def reserve(self, request: httpx.Request) -> tuple[int, httpx.Request]:
        """Its number in the budget, and the request to send."""
        return self.budget.reserve(self.change, self.what, _largest(json.loads(request.content))), request

    def cost(self, n: int, answer: bytes) -> tuple[float, dict] | None:
        """What a reply cost, and its tokens; None when it doesn't say."""
        return _reported(answer)

    def lost(self, n: int, why: str) -> None:
        """No reply came, and nobody knows whether it is paid for."""
        self.budget.book(n, None, why)

    def booked(self, n: int, answer: bytes) -> None:
        """Called once the cost of a reply is written down."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        n, request = self.reserve(request)
        try:
            r = self.inner.handle_request(request)
            answer = r.read()
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
            self.budget.book(n, 0, f"never sent: {type(e).__name__}")
            raise
        except BaseException as e:
            self.lost(n, f"largest: no reply came ({type(e).__name__})")
            raise
        self.settle(n, r, answer)
        self.booked(n, answer)
        answer = self.hidden(answer, r.status_code >= 400)
        return httpx.Response(r.status_code, headers={"content-type": r.headers.get("content-type", "application/json")},
                              content=answer, request=request)

    def settle(self, n: int, r: httpx.Response, answer: bytes) -> None:
        """Writes down what an answer cost."""
        if got := self.cost(n, answer):
            self.budget.book(n, got[0], "reported", status=r.status_code, **got[1])
        elif unbilled := r.extensions.get("unbilled"):
            self.budget.book(n, 0, unbilled, status=r.status_code)
        elif 400 <= r.status_code < 500 or r.status_code in OVERLOADED:         # turned away before any model saw it
            self.budget.book(n, 0, "turned away", status=r.status_code)
        else:
            self.budget.book(n, None, "largest: the reply reports no tokens", status=r.status_code)

    def hidden(self, answer: bytes, refused: bool = True) -> bytes:
        """An answer without the key. A server that refuses a request may repeat only the start and end of it."""
        if self.key:
            answer = answer.replace(self.key.encode(), b"<key>")
        return re.sub(rb"\bsk-[\w*.\-]+", b"<key>", answer) if refused else answer

    def close(self) -> None:
        self.inner.close()


class _Calls(Ledger):
    """The app's own ledger, which also tells the budget what a request is for."""

    def __init__(self, store: Store, sender: Metered):
        super().__init__(store, LlmBudget(per_review=10_000, tier1_per_review=10_000, read_per_review=10_000,
                                          scenes_per_review=10_000))
        self.sender = sender

    def call(self, llm, rid, user, purpose, target, fn):
        self.sender.what = f"{purpose} {target}"
        return super().call(llm, rid, user, purpose, target, fn)


# ------------------------------------------------------------------ the pictures
class Browser:
    """One Chromium for a whole run (lab/scene_stills.mjs), which draws a sheet for each scene."""

    def __init__(self, tmp: Path):
        self.tmp, self.process, self.lock = tmp, None, threading.Lock()

    def __enter__(self) -> Browser:
        return self

    def __exit__(self, *_: object) -> None:
        if self.process:
            self.process.stdin.close()
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()

    def sheets(self, drawings: list[dict]) -> list[bytes]:
        """A PNG for each drawing, as the page is given them. Raises when any can't be drawn."""
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self.tmp.mkdir(parents=True, exist_ok=True)
                self.process = subprocess.Popen(["node", str(ROOT / "lab" / "scene_stills.mjs"), str(SCRIPT)], text=True,
                                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                start_new_session=True,        # Ctrl-C is for this script alone
                                                env=os.environ | {"TMPDIR": str(self.tmp.resolve())})
            self.process.stdin.write(json.dumps(page_data("Sheets", [{"heading": "", "scenes": drawings}])) + "\n")
            self.process.stdin.flush()
            answer = json.loads(self.process.stdout.readline() or '{"error": "the browser ended"}')
        if "error" in answer:
            raise RuntimeError(answer["error"])
        return [base64.b64decode(p) for p in answer["sheets"]]


def drawing(scene: Scene, facts: ChapterFacts, notes: Iterable[str] = (), marked: bool = True) -> dict:
    return {"scene": scene.model_dump(mode="json"), "rows": [r.model_dump() for r in rows(scene, files_of(facts))],
            "notes": list(notes), "marked": marked}


# ------------------------------------------------------------------ asking
Sender = Callable[[str], httpx.BaseTransport]


def send(_: str) -> httpx.BaseTransport:
    """Keeps the line open while a reply is written, which takes minutes in which nothing comes."""
    alive = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1), (socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 60),
             (socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 60)]
    return httpx.HTTPTransport(socket_options=alive)


def older_texts(folder: Path) -> dict[str, dict[str, dict]]:
    """The replies to chapter prompts that a folder of earlier runs kept, by change and then by key. Read from a copy: even a
    reader of the database would write beside it."""
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("trial.db", "trial.db-wal"):
            if (folder / name).exists():
                shutil.copy(folder / name, tmp)
        with contextlib.closing(sqlite3.connect(Path(tmp) / "trial.db")) as db:
            found = db.execute("SELECT r.title, b.key, b.json FROM blobs b JOIN reviews r ON r.id = b.review_id "
                               "WHERE substr(b.key, 1, ?) = ?", (len(REPLIES), REPLIES)).fetchall()
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for change, key, text in found:
        if (reply := json.loads(text)).get("purpose") == CHAPTER:
            out[change][key] = reply
    return out


class Trial:
    """What `run` and `wish` share. `looks`: the judge sees pictures. `texts`: chapter replies of an older folder
    (`older_texts`), None when none was named. `sender`: for tests."""

    def __init__(self, out: Path, model: StrongLlmConfig, cap: int, key: str, limit: float, browser: Browser,
                 clones: Clones, sender: Sender = send, looks: bool = True, texts: dict[str, dict[str, dict]] | None = None):
        self.looks, self.texts = looks, texts
        self.out, self.model, self.cap, self.key, self.browser, self.clones, self.sender = \
            out, model, cap, key, browser, clones, sender
        self.budget = Budget(out / "costs.jsonl", limit)
        self.store = Store(out / "trial.db")
        self.rids = {r["title"]: r["id"] for r in self.store.list_reviews()}
        self.lock = threading.Lock()
        self.failing = False                               # the server: no other change is started

    def asker(self, change: str) -> tuple[Asker, int]:
        with self.lock:
            if change not in self.rids:
                self.rids[change] = self.store.create_review(change, "trial", [])
        m, metered = self.model, Metered(self.sender(change), self.budget, change, self.key)
        client = LlmClient(m.base_url, self.key, m.model, timeout=max(m.timeout_s, TIMEOUT), temperature=m.temperature, api=m.api,
                           max_output_tokens=m.max_output_tokens or 16384, cap=self.cap, transport=metered)
        return Asker(client, _Calls(self.store, metered), self.rids[change], store=self.store), self.rids[change]

    def take_over(self, change: str, rid: int) -> None:
        """Puts the older folder's chapter replies where `Asker` looks for them. It uses one only for the very same prompt."""
        for key, reply in (self.texts or {}).get(change, {}).items():
            if not self.store.has_blob(rid, key):
                self.store.put_blob(rid, key, reply)

    def chapter_requests(self, change: str) -> int:
        return sum(r["change"] == change and r["what"].startswith(f"{CHAPTER} ") for r in list(self.budget.rows.values()))

    def stills(self, change: str, facts: ChapterFacts, name: str) -> Callable[[Scene], bytes] | None:
        """Draws the sheets, and keeps them as the judge sees them. None when it is to see none."""
        if not self.looks:
            return None
        looks = iter(range(1, 100))

        def draw(scene: Scene) -> bytes:
            look = next(looks)
            [png] = self.browser.sheets([drawing(scene, facts)])
            folder = self.out / change / "sheets"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{name}-look{look}.png").write_bytes(png)
            return png
        return draw

    def safe(self, e: BaseException) -> str:
        said = f"{type(e).__name__}: {e}"[:500]
        return said.replace(self.key, "<key>") if self.key else said

    def facts(self, change: dict) -> ChapterFacts:
        """Also keeps them, and what the page tells of the change, so that the page needs no clone."""
        git = self.clones[change["project"]]
        c = commit(git, change)
        facts = facts_of(git, c)
        folder = self.out / change["id"]
        write_json(folder / "change.json", {"subject": c.subject, "body": c.body, "message": c.message})
        write_json(folder / "facts.json", facts.model_dump(mode="json"))
        return facts

    def ended(self, asker: Asker) -> dict:
        """How the work of one change came out, and what in it brought no usable answer."""
        self.failing |= asker.down
        if asker.stopped and self.budget.refused:
            return {"state": "stopped", "why": self.budget.refused}
        return {"state": "failed" if asker.stopped or asker.unanswered else "done", "unanswered": asker.unanswered}

    def each(self, todo: list[dict], work: Callable[[dict], None], jobs: int = 1) -> None:
        """Does the work side by side. Ctrl-C waits for the replies on their way, which are paid for, and sends no more."""
        begun: list[str] = []

        def one(it: dict) -> None:
            if not self.budget.refused and not self.failing:
                begun.append(it["id"])
                work(it)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            all_ = [pool.submit(one, it) for it in todo]
            try:
                for f in all_:
                    f.result()
            except KeyboardInterrupt:
                self.budget.stop(BY_HAND)
                pool.shutdown(wait=False, cancel_futures=True)
                print("Stopping. Replies on their way are paid for, so they are waited for", flush=True)
        if self.failing and (left := len(todo) - len(begun)):
            print(f"Stopped: {FAILING}, so {left} {'change was' if left == 1 else 'changes were'} not started")

    def keep_calls(self, change: str) -> None:
        """Each request and its reply as files, to be read."""
        if change in self.rids:
            for name, data in request_log.files(request_log.rows(self.store, self.rids[change])).items():
                path = self.out / change / "calls" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)

    def one(self, change: dict) -> None:
        """One change. Whatever goes wrong in it is told on the page, and costs no other."""
        cid = change["id"]
        result: dict = {"state": "failed", "model": self.model.model, "notes": []}
        try:
            facts = self.facts(change)
            asker, rid = self.asker(cid)
            self.take_over(cid, rid)
            before = self.chapter_requests(cid)
            try:
                chapter, notes = write_chapter(asker, facts)
                if self.texts is not None:
                    print(f"{cid}: its chapter text is " + (
                        "used again" if self.chapter_requests(cid) == before else "written anew: "
                        + ("the older one doesn't answer today's prompt" if cid in self.texts else "the older folder has none")
                    ), flush=True)
                result |= {"chapter": chapter.model_dump(mode="json"), "notes": notes}
                drawn = checked(asker, Subject(facts, chapter), self.stills(cid, facts, "scene"))
                result |= self.ended(asker) | {"none_because": drawn.none_because, "notes": [*notes, *drawn.notes],
                           "scenes": [drawn.scene.model_dump(mode="json")] if drawn.scene else []}
            except Refused as e:
                result |= {"state": "stopped", "why": self.budget.refused, "notes": [e.reason]}
            except TiersFailed:
                self.failing |= asker.down
                raise
        except Exception as e:
            result["notes"].append(self.safe(e))
        result["cost"] = round(self.budget.of(cid), 4)
        self.keep_calls(cid)
        write_json(self.out / cid / "result.json", result)
        why = f": {'; '.join(result['notes'])}" if result["state"] != "done" else ""
        came = "a scene" if result.get("scenes") else "no scene"
        print(f"{cid}: {result['state']}, {came}, ${result['cost']:.2f}{why}", flush=True)

    def wish(self, w: dict) -> None:
        """A scene drawn again as somebody wishes, and checked, as the product does it."""
        cid = w["id"]
        facts = ChapterFacts.model_validate(read_json(self.out / cid / "facts.json"))
        chapter = Chapter.model_validate(read_json(self.out / cid / "result.json")["chapter"])
        try:
            asker, _ = self.asker(cid)
            drawn = checked(asker, Subject(facts, chapter), self.stills(cid, facts, f"wish{w['number']}"),
                            was=Scene.model_validate(w["scene"]), wish=w["wish"])
            w |= {"again": drawn.scene and drawn.scene.model_dump(mode="json"), "changed": drawn.changed, "notes": drawn.notes}
            w |= self.ended(asker)
        except Exception as e:
            w |= {"state": "failed", "notes": [*w.get("notes", []), self.safe(e)]}
        self.keep_calls(cid)
        print(f"{cid}: wish {w['number']} {w['state']}, {'drawn again' if w.get('again') else 'no new drawing'}"
              + (f": {'; '.join(w['notes'])}" if w["notes"] else ""), flush=True)


def wishes(trial: Trial, only: str | None, text: str | None) -> None:
    """Keeps a new wish, then sends each that has no answer yet."""
    path = trial.out / "wishes.json"
    all_ = read_json(path, [])
    if text:
        if not only:
            die("which change is the wish for? Give --only ID")
        changes(trial.out, only)
        result = read_json(trial.out / only / "result.json", {})
        [scene] = result.get("scenes") or die(f"{only} has no scene to draw again")
        if not any(w["id"] == only and w["wish"] == text and w["scene"] == scene for w in all_):
            all_.append({"number": len(all_) + 1, "id": only, "wish": text, "scene": scene, "state": "new", "notes": []})
        write_json(path, all_)

    def one(w: dict) -> None:
        trial.wish(w)
        write_json(path, all_)
    trial.each([w for w in all_ if w["state"] != "done" and only in (None, w["id"])], one)


# ------------------------------------------------------------------ before anything is sent
def dry_run(out: Path, clones: Clones, only: str | None) -> None:
    """What `run` would send, and what that may cost. The replies' lengths are guesses until a change has run."""
    def tokens(text: str) -> float:
        return len(text) / 3
    budget = Budget(out / "costs.jsonl")
    ran = [budget.of(c["id"]) for c in changes(out) if (read_json(out / c["id"] / "result.json") or {}).get("state") == "done"]
    total = 0.0
    print(f"{'change':<28} {'chapter':>9} {'scene':>9}   estimate   (characters of the prompts)")
    for c in changes(out, only):
        if c["state"] == "spare" and not only:
            continue
        facts = facts_of(git := clones[c["project"]], commit(git, c))
        first = chapter_prompt.SYSTEM + chapter_prompt.prompt(facts).text
        second = scene_prompt.SYSTEM + scene_prompt.prompt(Subject(facts, Chapter(batch="B1")))
        for name, text in (("chapter", first), ("scene", second)):
            path = out / c["id"] / "dry-run" / f"{name}.txt"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        # the chapter; the scene; a look with its sheet; and for half of the changes a new drawing and another look
        sent = tokens(first) + tokens(second) * (1 + 1 + 0.5 + 0.5) + 1.5 * (IMAGE_TOKENS + 2000)
        got = 5000 + 10000 + 4000 + 0.5 * (10000 + 4000)
        cost = (sent * IN + got * OUT) / 1e6
        total += cost
        print(f"{c['id']:<28} {len(first):>9,} {len(second):>9,}     ${cost:.2f}")
    print(f"Together about ${total:.2f}. This guesses 4,000 to 10,000 tokens for a reply. Nothing was sent.")
    if ran:
        print(f"Really spent on the {len(ran)} done so far: ${sum(ran) / len(ran):.2f} each; in all ${budget.spent:.2f}.")


# ------------------------------------------------------------------ the page
ABOUT = ["Bug fixes from public projects, each explained in words and in an animated scene. For each one, say whether the scene is "
         "clearer than the text.",
         "The texts and scenes were made by AI{by} from public code. The projects have not reviewed them.",
         "The AI was given each author's message, the changed functions, and functions in the same files that call them or are "
         "called by them. From the whole project it was also given functions that the message names, and some of those that use "
         "the same fields as the changed lines. "
         f"Of a changed function longer than {WHOLE} lines it was given {WHOLE} at most, those round the changes. "
         "A second AI call checked each scene against the code. Where that could not be done, the change says so.",
         "CodeTortoise's usual analysis of effects on other files was not run, so the AI was not told of any."]


def page_data(title: str, items: list[dict], about: Iterable[str] = (), key: str = "") -> dict:
    return {"title": title, "items": [{"paragraphs": [], **i} for i in items], "about": list(about), "key": key}


def unwrapped(text: str) -> list[str | dict]:
    """Paragraphs, whose lines are joined unless they are a list, a table or code. {"code"}: what stood between fences."""
    out: list[str | dict] = []
    held: list[str] = []
    fence = ""                                             # the one that is open

    def end() -> None:
        code = "\n".join(held).strip("\n")
        if fence and code:
            out.append({"code": code})
        elif code.strip():
            listed = any(re.match(r"\s+|[-*+•>|] ?|\d+[.)] ", row) for row in held)
            out.append("\n".join(r.rstrip() for r in held) if listed else " ".join(r.strip() for r in held))
        held.clear()
    for row in text.split("\n"):
        mark = re.match(r"\s*(```|~~~)[^`]*$", row)
        if mark and (not fence or row.strip() == fence):
            end()
            fence = "" if fence else mark[1]
        elif fence or row.strip():
            held.append(row)
        else:
            end()
    end()
    return out


_FROM = re.compile(r"^(?:second look at )?(?:the )?(?:scene of|chapter) B1(?:, drawn again)?: ")
_LEFT = re.compile(r'^".*" (?:is left out|was given up|came back unchanged)', re.S)


def status(result: dict) -> str:
    """Why the work on a change, or on a wish, isn't whole; "" when it is."""
    if result["state"] == "done":
        return ""
    if result["state"] == "stopped":
        by = "by hand" if result.get("why") == BY_HAND else "by the spending limit"
        return f"This one was stopped {by}. What was done until then is shown."
    said = []
    for name in dict.fromkeys(result.get("unanswered", [])):
        said.append("The scene could not be checked, so it is left out." if name.startswith("second look")
                    else "The scene could not be drawn again." if name.endswith("drawn again")
                    else "The AI was asked for a scene in vain.")
    if not said:
        return "Something went wrong here. What was done until then is shown."
    return f"{' '.join(said)} No usable answer came."


def places_taken(all_: list[dict]) -> dict[str, str]:
    """What the page says of spares, by id. The first of each project were chosen by the rule, whatever their state is now."""
    out: dict[str, str] = {}
    for project in dict.fromkeys(c["project"] for c in all_):
        mine = [c for c in all_ if c["project"] == project and c["state"] != "typo"]
        gone = [c["id"] for c in mine[:CHOSEN] if c["state"] == "spare"]
        came = [c["id"] for c in mine[CHOSEN:] if c["state"] == "chosen"]
        out |= {c["id"]: "This is a spare, shown beside the chosen ones." for c in mine[CHOSEN:]}
        for old, new in zip(gone, came, strict=False):
            out |= {old: f"{new} took its place.", new: f"This was a spare. It took the place of {old}."}
    return out


def item(out: Path, change: dict, wished: list[dict], mark: str = "") -> dict:
    """What the page tells of one change, from what is kept of it."""
    folder = out / change["id"]
    about = read_json(folder / "change.json")
    result = read_json(folder / "result.json")
    base = {"id": change["id"], "link": link(change["project"], change["sha"]), "project": change["project"], "mark": mark}
    if about is None or result is None:
        return base | {"heading": (about or {}).get("subject", change["id"]), "status": "Not run yet.", "scenes": []}
    facts = ChapterFacts.model_validate(read_json(folder / "facts.json"))
    chapter = Chapter.model_validate(result["chapter"]) if result.get("chapter") else None
    told = [{"name": name, "text": f"{said.title}. {said.what} {said.hit}".rstrip()} for name, said in
            ((("The issue", chapter.issue), ("The solution", chapter.solution)) if chapter else ()) if said]
    told += [{"name": "A question", "text": p.ask or p.title} for p in (chapter.points if chapter else ()) if p.kind != "reason"]
    told = [{"name": "A question for the author", "text": d.asks()} for d in (chapter.disputes if chapter else ())] + told
    told += [{"name": name, "text": s.text} for name, all_ in
             ((("Worth checking", chapter.to_check), ("Not known", chapter.unknown))
              if chapter else ())
             for s in all_]
    notes = [_FROM.sub("", n) for n in result["notes"]]
    left = [n for n in notes if _LEFT.match(n)]
    scenes = [Scene.model_validate(s) for s in result.get("scenes", [])]
    of = [[n for n in notes if n not in left and n.startswith(f'"{s.name}"')] for s in scenes]
    none = result.get("none_because", "")
    if not scenes and result["state"] == "done" and not none:
        none = "The scene did not hold up when it was checked." if left else "No scene came back."
    redrawn = [w for w in wished if w["state"] != "new"]
    # an answer belongs to what was judged: another text or drawing asks for another
    judged = json.dumps([told, none, result.get("scenes"), [w["again"] for w in redrawn if w.get("again")]], sort_keys=True)
    return base | {
        "shown": hashlib.sha256(judged.encode("utf-8", "replace")).hexdigest()[:12],
        "heading": about["subject"], "message": unwrapped(about["body"]), "told": told, "status": status(result), "none": none,
        "left": left,
        "more": [n for n in notes if n not in left and not any(n in own for own in of)],
        "scenes": [drawing(s, facts, own) for s, own in zip(scenes, of, strict=True)],
        "wishes": [{"wish": w["wish"], "changed": w.get("changed", ""), "notes": [_FROM.sub("", n) for n in w["notes"]],
                    "status": status(w), "first": drawing(Scene.model_validate(w["scene"]), facts),
                    "again": drawing(Scene.model_validate(w["again"]), facts) if w.get("again") else None}
                   for w in redrawn]}


def html(data: dict) -> str:
    """One file with all in it. "<" in the data is written so that no text can end the script it stands in."""
    if not SCRIPT.exists():
        die(f"the player isn't built yet: {BUILD}")
    script = SCRIPT.read_text()
    if re.search(r"</script|<!--", script, re.I):
        die("the built player can't stand in a page: it has </script or <!-- in it")
    held = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").encode("utf-8", "replace").decode()
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"></head><body>'
            f'<script type="application/json" id="data">{held}</script><script>{script}</script></body></html>')


def make_page(out: Path) -> Path:
    """The chosen changes, the typo, and each spare that was run."""
    all_, wished = changes(out), read_json(out / "wishes.json", [])
    shown = [c for c in all_ if c["state"] != "spare" or (out / c["id"] / "result.json").exists()]
    models = sorted({r["model"] for c in shown if (r := read_json(out / c["id"] / "result.json"))})
    by = f" ({', '.join(models)})" if models else ""
    marks = places_taken(all_)
    items = [item(out, c, [w for w in wished if w["id"] == c["id"]], marks.get(c["id"], "")) for c in shown]
    key = f"{len(all_)}-{all_[0]['sha'][:12]}" if all_ else "none"
    path = out / "page.html"
    path.write_text(html(page_data("Animated scenes for public bug fixes", items, [a.format(by=by) for a in ABOUT], key)))
    return path


# ------------------------------------------------------------------ the command
def settings(path: Path | None) -> dict:
    """The config's own section, `scene_trial`."""
    if path is None:
        return {}
    try:
        return (yaml.safe_load(path.read_text()) or {}).get("scene_trial") or {}
    except (OSError, yaml.YAMLError, AttributeError) as e:
        die(f"cannot read the config: {type(e).__name__}")


def model_of(path: Path | None) -> tuple[StrongLlmConfig, int, str]:
    """The strong model, the most tokens it may write, and the key, which is then taken out of the environment: neither git nor
    the browser gets it."""
    if path is None:
        die("which model? Give --config FILE")
    try:
        cfg = load_config(path)
    except ConfigError as e:
        die(str(e))
    if cfg.llm.strong is None:
        die("the config names no strong model (llm.strong)")
    return cfg.llm.strong, cfg.llm.max_output_tokens_cap, key_of(cfg.llm.strong.key_env)


def key_of(name: str) -> str:
    """The key in this environment variable, which is gone from there then."""
    key = os.environ.pop(name, "")
    if not key:
        die(f"the key is missing: {name} is not set")
    if not re.fullmatch(r"[!-~]+", key):                   # else a header's error message would show it
        die(f"{name} holds something that can't be a key: a blank, a line break or a special letter")
    return key


@contextlib.contextmanager
def alone(out: Path) -> Iterator[None]:
    """Two runs at once would each spend up to the limit."""
    out.mkdir(parents=True, exist_ok=True)
    with (out / ".lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            die("another run is using this folder")
        yield


def main(argv: list[str] | None = None, sender: Sender = send) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["pick", "dry-run", "run", "wish", "page"])
    ap.add_argument("--out", type=Path, required=True, help="the folder that keeps everything")
    ap.add_argument("--config", type=Path, help="a tortoise.yaml with llm.strong; lab/scene-trial.yaml.template")
    ap.add_argument("--repos", type=Path, help="the folder with a clone of each project")
    ap.add_argument("--only", metavar="ID", help="one change of changes.json, a spare too")
    ap.add_argument("--limit", "--limit-usd", dest="limit", type=float, metavar="DOLLARS",
                    help=f"for all runs in this folder together, instead of the config's limit_usd (default {LIMIT_USD:g})")
    ap.add_argument("--no-stills", action="store_true", help="run, wish: a scene is checked without a picture of it")
    ap.add_argument("--texts-from", type=Path, metavar="DIR",
                    help="run: an older --out folder, whose chapter texts are used again where the prompt is the same")
    ap.add_argument("--jobs", type=int, choices=range(1, JOBS + 1), default=1, help="changes side by side")
    ap.add_argument("--again", action="store_true", help="run: also what is done; usable replies to unchanged prompts are kept")
    ap.add_argument("--text", help="wish: what to change, in plain words; without it, the wishes with no answer yet are sent")
    args = ap.parse_args(argv)
    own = settings(args.config)
    repos = args.repos or (args.config.parent / own["repos"] if own.get("repos") else None)
    clones = Clones(repos)
    if args.command == "pick":
        return pick(args.out, clones)
    if args.command == "dry-run":
        return dry_run(args.out, clones, args.only)
    if args.command == "page":
        return print(make_page(args.out))
    if not SCRIPT.exists():
        die(f"the player isn't built yet: {BUILD}")
    model, cap, key = model_of(args.config)
    limit = args.limit if args.limit is not None else float(own.get("limit_usd", LIMIT_USD))
    if not (math.isfinite(limit) and limit > 0):           # nothing is ever more than "nan"
        die(f"{limit:g} is no limit: give an amount in dollars")
    texts = None
    if args.texts_from:
        if not (args.texts_from / "trial.db").exists() or args.texts_from.resolve() == args.out.resolve():
            die(f"{args.texts_from} is no older folder of this script")
        texts = older_texts(args.texts_from)
    with alone(args.out), Browser(args.out / "tmp") as browser:
        trial = Trial(args.out, model, cap, key, limit, browser, clones, sender, not args.no_stills, texts)
        print(f"The limit is ${limit:.2f} for all runs in this folder; ${trial.budget.spent:.2f} of it is spent"
              + ("; scenes are checked without pictures" if args.no_stills else ""), flush=True)
        if args.command == "wish":
            wishes(trial, args.only, args.text)
        else:
            todo = [c for c in changes(args.out, args.only) if args.only or c["state"] != "spare"]
            trial.each([c for c in todo if args.again
                       or (read_json(args.out / c["id"] / "result.json") or {}).get("state") != "done"], trial.one, args.jobs)
        spent = trial.budget
        unknown = sum(r.get("how", "").startswith("largest") for r in spent.rows.values())
        print(f"Spent in all ${spent.spent:.2f} of ${limit:.2f}, in {len(spent.rows)} requests"
              + (f"; {unknown} of them reported no tokens and are counted with their largest possible cost" if unknown else ""))
        if spent.refused:
            print(f"Stopped: {spent.refused}")
        print(make_page(args.out))
        if spent.refused == BY_HAND:
            sys.exit(130)


if __name__ == "__main__":
    main()
