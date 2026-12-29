"""Repo-wide tree-sitter symbol index stored in SQLite (heuristic, name-based)."""
from __future__ import annotations

import multiprocessing as mp
import os
import sqlite3
import threading
import weakref
from collections.abc import Callable, Collection, Iterator
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from codetortoise.cparse import ParsedFile, is_header, is_source, parse_source
from codetortoise.paths import canon

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sym_meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS sym_files(path TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS sym_defs(name TEXT, qualname TEXT, path TEXT, line INTEGER);
CREATE TABLE IF NOT EXISTS sym_calls(caller TEXT, callee TEXT, path TEXT, line INTEGER);
CREATE TABLE IF NOT EXISTS sym_includes(path TEXT, inc TEXT, base TEXT);
CREATE TABLE IF NOT EXISTS sym_members(name TEXT, fn TEXT, path TEXT, line INTEGER, is_write INTEGER);
CREATE TABLE IF NOT EXISTS sym_inc_resolved(path TEXT, target TEXT);
CREATE INDEX IF NOT EXISTS ix_inc_target ON sym_inc_resolved(target);
CREATE INDEX IF NOT EXISTS ix_defs_name ON sym_defs(name);
CREATE INDEX IF NOT EXISTS ix_calls_callee ON sym_calls(callee);
CREATE INDEX IF NOT EXISTS ix_inc_base ON sym_includes(base);
CREATE INDEX IF NOT EXISTS ix_members_name ON sym_members(name);
CREATE TABLE IF NOT EXISTS sym_stat(path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER);
CREATE INDEX IF NOT EXISTS ix_defs_path ON sym_defs(path);
CREATE INDEX IF NOT EXISTS ix_calls_path ON sym_calls(path);
CREATE INDEX IF NOT EXISTS ix_includes_path ON sym_includes(path);
CREATE INDEX IF NOT EXISTS ix_members_path ON sym_members(path);
"""
_PER_FILE = ("sym_files", "sym_defs", "sym_calls", "sym_includes", "sym_members", "sym_stat")


@dataclass(frozen=True)
class DefRow:
    qualname: str
    path: str
    line: int


@dataclass(frozen=True)
class CallRow:
    caller: str | None
    path: str
    line: int


@dataclass(frozen=True)
class MemberRow:
    fn: str | None
    path: str
    line: int
    is_write: bool


def _parse_file(path: str) -> tuple[str, ParsedFile | None]:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return path, parse_source(path, fh.read())
    except OSError:
        return path, None


def iter_source_files(root: Path, cancel: threading.Event | None = None, also: tuple[str, ...] = ()) -> list[str]:
    """The C/C++ files under `root`, and those with an extension of `also`; the walk ends early once `cancel` is set (its
    build then stops)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        if cancel is not None and cancel.is_set():
            break
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in filenames:
            p = os.path.join(dirpath, f)
            if is_source(p) or f.lower().endswith(also):
                out.append(canon(p))
    return sorted(out)


def _stat(path: str) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _find(base: str, inc: str, files: set[str]) -> str | None:
    """The indexed file `base/inc` names, or None. `files` holds realpaths, so without a `..` (which realpath applies
    after symlinks, normpath before) a set lookup and an lstat decide most cases; realpath runs only for a path that
    exists but goes through a symlink."""
    p = os.path.join(base, inc)
    if os.pardir not in inc.split(os.sep):
        p = os.path.normpath(p)
        if p in files:
            return p
        if not os.path.lexists(p):
            return None
    p = canon(p)
    return p if p in files else None


def _resolve(path: str, inc: str, files: set[str], by_base: dict[str, list[str]],
             include_dirs: list[str] | None, memo: dict[str, list[str]]) -> list[str]:
    """Files an `#include` of `path` may name. Order: relative to the includer, then include dirs, then path-suffix
    match (a unique match when include dirs are known; every candidate when they are not). Past the first step the
    answer doesn't depend on the includer, so it is kept in `memo` (one per `files`)."""
    local = _find(os.path.dirname(path), inc, files)
    if local:
        return [local]
    if inc not in memo:
        hit = next((c for d in include_dirs or [] if (c := _find(d, inc, files))), None)
        if hit:
            memo[inc] = [hit]
        else:
            inc_n = os.path.normpath(inc)
            cands = [c for c in by_base.get(os.path.basename(inc), []) if c.endswith(os.sep + inc_n)]
            memo[inc] = cands if include_dirs is None or len(cands) == 1 else []
    return memo[inc]


BUILDING = "building:"     # an index's stamp while a build for that stamp hasn't ended (never a stamp itself)


class SymbolIndex:
    """One connection serves every thread: reviews, explanations and page requests read while a build writes. sqlite3 gives two
    threads with the same SQL the same prepared statement, so a statement and the fetch of its rows are one step under `_lock`
    (`_read`), and so is each transaction (`_writes`): nobody reads what is half written. No parsing, no resolving of includes
    and no look at the disk is done under it, and no cursor leaves it. Readers do wait for a transaction, longest for the last one
    of a build, which puts all resolved includes in anew: some 0.7 s for 40,000 files. Builds don't overlap: a workspace's jobs run
    in one queue."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.db_path), check_same_thread=False)
        # closed once nothing holds the index (a bundle an edit or a Recheck replaced): sqlite3 keeps a connection in a
        # cycle with its statement cache, so it would otherwise stay open until a garbage collection
        weakref.finalize(self, self._db.close)
        self._db.executescript(_SCHEMA)
        self.skipped: list[str] = []  # files whose parse crashed in the last build

    def _read(self, sql: str, params: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, params).fetchall()

    @contextmanager
    def _writes(self) -> Iterator[sqlite3.Connection]:
        """One transaction, whole for whoever reads."""
        with self._lock, self._db:
            yield self._db

    def _meta(self, key: str) -> str | None:
        rows = self._read("SELECT value FROM sym_meta WHERE key=?", (key,))
        return rows[0][0] if rows else None

    def generation(self) -> int:
        return int(self._meta("generation") or 0)

    def stamp(self) -> str | None:
        """What its last whole build was for (Services.index_stamp); BUILDING + that while a build for it hasn't ended;
        None for an index from before such stamps."""
        return self._meta("stamp")

    def root(self) -> str | None:
        """The root its last whole build was for; None before its first."""
        return self._meta("root")

    def set_stamp(self, stamp: str) -> None:
        with self._writes() as db:
            db.execute("INSERT OR REPLACE INTO sym_meta VALUES('stamp', ?)", (stamp,))

    def close(self) -> None:
        with self._lock:                                     # not under somebody's statement
            self._db.close()

    def build(self, root: Path, workers: int = 0, include_dirs: list[str] | None = None,
              parser: Callable[[str], tuple[str, ParsedFile | None]] = _parse_file, *,
              seeds: list[str] | None = None, full: bool = False, batch: int = 256,
              cancel: threading.Event | None = None, stamp: str | None = None) -> int:
        """Bring the index up to date. Returns the number of files in it.

        Scope: every C/C++ file under `root`, or with `seeds` (the compile database's files) those files plus the
        workspace headers they include, transitively. Incremental: only files whose size or modification time changed
        are parsed again (`full` re-parses everything); files that left the scope are dropped. Results are written in
        batches of `batch` files as they are parsed, so memory stays flat at any workspace size. `include_dirs`
        (canonical, from the compile DB) resolve `#include` targets. Once `cancel` is set (an edit or a remove of the
        workspace, final review M3 of spec 2026-10-31) the build stops at the next parsed file, or before or during its
        walk, a round of headers or its clean-up (review of branch minors, M8): what is written stays, nothing more is,
        and the next build parses the rest. A build that ends records `stamp`, what it was built for; until then the
        index reads as being built for it, so one stopped part way never reads as built for any settings (final review
        of branch deferred-minors, M1). Nor does one over a root that isn't there (a client not yet synced: final review
        of branch deferred-minors-2, M3): it ends at once, its files kept, and the next load builds it.
        """
        root = Path(root)

        def stopped() -> bool:
            return cancel is not None and cancel.is_set()
        if stopped():
            return self._count()
        if stamp is not None:
            self.set_stamp(BUILDING + stamp)
        if not root.is_dir():
            return self._count()
        if full:
            with self._writes() as db:
                for t in _PER_FILE:
                    db.execute(f"DELETE FROM {t}")
        stored = {p: (m, z) for p, m, z in self._read("SELECT path, mtime_ns, size FROM sym_stat")}
        everything = iter_source_files(root, cancel)
        if seeds is None:
            queue, headers = everything, None
        else:
            prefix = canon(str(root)).rstrip("/") + "/"
            queue = sorted({c for f in seeds if (c := canon(f)).startswith(prefix) and os.path.isfile(c)})
            headers = {f for f in everything if is_header(f)}
            by_base: dict[str, list[str]] = {}
            for h in headers:
                by_base.setdefault(os.path.basename(h), []).append(h)
            memo: dict[str, list[str]] = {}
        self.skipped = []
        scope: set[str] = set()
        while queue:
            if stopped():
                return self._count()
            scope.update(queue)
            includes: dict[str, list[str]] = {}
            stale = []
            for f in queue:
                st = _stat(f)
                if st is not None and stored.get(f) == st:
                    includes[f] = [r[0] for r in self._read("SELECT inc FROM sym_includes WHERE path=?", (f,))]
                else:
                    stale.append(f)
            pending: list[tuple[str, ParsedFile | None]] = []
            for path, pf in self._parse_stream(stale, workers, parser):
                if stopped():
                    return self._count()
                includes[path] = pf.includes if pf is not None else []
                pending.append((path, pf))
                if len(pending) >= batch:
                    self._write(pending)
                    pending = []
            self._write(pending)
            if headers is None:
                break
            found = {t for f, incs in includes.items() for inc in incs
                     for t in _resolve(f, inc, headers, by_base, include_dirs, memo)}
            queue = sorted(found - scope)
        if stopped():
            return self._count()
        gone = [p for (p,) in self._read("SELECT path FROM sym_files UNION SELECT path FROM sym_stat") if p not in scope]
        resolved = self._resolve_includes(include_dirs, set(gone))
        if stopped():
            return self._count()
        with self._writes() as db:
            for p in gone:
                for t in _PER_FILE:
                    db.execute(f"DELETE FROM {t} WHERE path=?", (p,))
            db.execute("DELETE FROM sym_inc_resolved")
            db.executemany("INSERT INTO sym_inc_resolved VALUES(?,?)", resolved)
            db.execute("INSERT OR REPLACE INTO sym_meta VALUES('generation', ?)", (str(self.generation() + 1),))
            db.execute("INSERT OR REPLACE INTO sym_meta VALUES('root', ?)", (str(root),))
            if stamp is not None:
                db.execute("INSERT OR REPLACE INTO sym_meta VALUES('stamp', ?)", (stamp,))
        return self._count()

    def _count(self) -> int:
        return self._read("SELECT COUNT(*) FROM sym_files")[0][0]

    def _write(self, results: list[tuple[str, ParsedFile | None]]) -> None:
        """Replace the rows of each parsed file in one transaction; a file that could not be parsed is removed."""
        stats = {path: _stat(path) for path, pf in results if pf is not None}
        with self._writes() as db:
            for path, pf in results:
                for t in _PER_FILE:
                    db.execute(f"DELETE FROM {t} WHERE path=?", (path,))
                if pf is None:
                    continue
                db.execute("INSERT INTO sym_files VALUES(?)", (path,))
                db.executemany("INSERT INTO sym_defs VALUES(?,?,?,?)",
                               [(f.name, f.qualname, path, f.start_line) for f in pf.functions])
                db.executemany("INSERT INTO sym_calls VALUES(?,?,?,?)",
                               [(c.caller, c.callee, path, c.line) for c in pf.calls])
                db.executemany("INSERT INTO sym_includes VALUES(?,?,?)",
                               [(path, inc, os.path.basename(inc)) for inc in pf.includes])
                db.executemany("INSERT INTO sym_members VALUES(?,?,?,?,?)",
                               [(m.field, m.fn, path, m.line, int(m.is_write)) for m in pf.members])
                st = stats[path]
                if st is not None:
                    db.execute("INSERT INTO sym_stat VALUES(?,?,?)", (path, *st))

    def _parse_stream(self, files: list[str], workers: int, parser) -> Iterator[tuple[str, ParsedFile | None]]:
        """Parse results one by one, a window at a time. With workers, parsing runs in a process pool and a native
        crash on one file skips only that file (recorded in `skipped`)."""
        if not workers or workers <= 1:
            for f in files:
                yield parser(f)
            return
        ctx = mp.get_context("forkserver" if "forkserver" in mp.get_all_start_methods() else "spawn")
        window = max(1, workers) * 256
        for i in range(0, len(files), window):
            part = files[i:i + window]
            done: set[str] = set()
            try:
                with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as pool:
                    for path, pf in pool.map(parser, part, chunksize=32):
                        done.add(path)
                        yield path, pf
            except BrokenProcessPool:
                pass
            for f in part:
                if f in done:
                    continue
                try:
                    with ProcessPoolExecutor(max_workers=1, mp_context=ctx) as pool:
                        yield f, pool.submit(parser, f).result()[1]
                except BrokenProcessPool:
                    self.skipped.append(f)
                    yield f, None

    def files(self) -> list[str]:
        return [r[0] for r in self._read("SELECT path FROM sym_files ORDER BY path")]

    def defs(self, name: str) -> list[DefRow]:
        return [DefRow(*r) for r in self._read(
            "SELECT qualname, path, line FROM sym_defs WHERE name=?", (name,))]

    def callers_of(self, name: str) -> list[CallRow]:
        return [CallRow(*r) for r in self._read(
            "SELECT caller, path, line FROM sym_calls WHERE callee=?", (name,))]

    def member_refs(self, field_name: str) -> list[MemberRow]:
        return [MemberRow(r[0], r[1], r[2], bool(r[3])) for r in self._read(
            "SELECT fn, path, line, is_write FROM sym_members WHERE name=?", (field_name,))]

    def _resolve_includes(self, include_dirs: list[str] | None, gone: Collection[str] = ()) -> list[tuple[str, str]]:
        """(includer, target) pairs for every include of every indexed file (see `_resolve`), but for those that are `gone`."""
        files = {f for f in self.files() if f not in gone}
        by_base: dict[str, list[str]] = {}
        for f in files:
            by_base.setdefault(os.path.basename(f), []).append(f)
        memo: dict[str, list[str]] = {}
        return [(path, t) for path, inc in self._read("SELECT path, inc FROM sym_includes") if path not in gone
                for t in _resolve(path, inc, files, by_base, include_dirs, memo)]

    def includers_of(self, header: str) -> list[str]:
        rows = self._read("SELECT path FROM sym_inc_resolved WHERE target=?", (canon(header),))
        return sorted({r[0] for r in rows})

    def transitive_includers(self, header: str, limit: int = 1_000_000) -> set[str]:
        seen: set[str] = set()
        frontier = [header]
        while frontier and len(seen) < limit:
            h = frontier.pop()
            for p in self.includers_of(h):
                if p not in seen:
                    seen.add(p)
                    frontier.append(p)
        return seen

    def include_edges(self) -> list[tuple[str, str]]:
        """Resolved (includer, included_file) pairs for files present in the index."""
        return self._read("SELECT path, target FROM sym_inc_resolved")

    def call_edges_by_path(self) -> list[tuple[str, str]]:
        """(caller_path, callee_def_path) for callees with a unique definition."""
        return self._read(
            "SELECT c.path, d.path FROM sym_calls c JOIN "
            "(SELECT name, MIN(path) AS path FROM sym_defs GROUP BY name HAVING COUNT(*) = 1) d "
            "ON d.name = c.callee")
