"""SQLite persistence for reviews, stage outputs, findings, comments, sessions."""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from codetortoise.detectors.base import Finding
from codetortoise.vcs.model import ClMeta

Rows = dict[str, dict]                # stored rows by their key

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, created_by TEXT,
  created_at TEXT, status TEXT, risk TEXT, workspace_id INTEGER, shared_at TEXT, findings_open INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS workspaces(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
  vcs TEXT NOT NULL, p4port TEXT, client TEXT, p4user TEXT NOT NULL, root TEXT NOT NULL UNIQUE,
  compile_commands TEXT NOT NULL, build_root TEXT, swarm_url TEXT, settings TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS review_cls(review_id INTEGER, cl INTEGER, status TEXT, user TEXT,
  description TEXT, swarm_json TEXT, PRIMARY KEY(review_id, cl));
CREATE TABLE IF NOT EXISTS stages(review_id INTEGER, name TEXT, status TEXT, message TEXT,
  started_at TEXT, finished_at TEXT, PRIMARY KEY(review_id, name));
CREATE TABLE IF NOT EXISTS blobs(review_id INTEGER, key TEXT, json TEXT, PRIMARY KEY(review_id, key));
CREATE TABLE IF NOT EXISTS findings(review_id INTEGER, id TEXT, severity TEXT, kind TEXT, title TEXT,
  json TEXT, state TEXT, PRIMARY KEY(review_id, id));
CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY AUTOINCREMENT, review_id INTEGER, parent_id INTEGER,
  author TEXT, body TEXT, anchor_kind TEXT, anchor_json TEXT, resolved INTEGER DEFAULT 0,
  created_at TEXT, edited_at TEXT, was_open INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user TEXT, created_at TEXT, expires_at TEXT);
CREATE TABLE IF NOT EXISTS session_logins(token_hash TEXT, server TEXT, user TEXT, signed_in_at TEXT,
  PRIMARY KEY(token_hash, server));
CREATE TABLE IF NOT EXISTS swarm_posts(review_id INTEGER, cl INTEGER, kind TEXT, swarm_id TEXT, posted_at TEXT);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, json TEXT);
CREATE TABLE IF NOT EXISTS llm_calls(id INTEGER PRIMARY KEY AUTOINCREMENT, review_id INTEGER, user TEXT, purpose TEXT,
  target TEXT, started_at TEXT, finished_at TEXT, prompt_tokens INTEGER, completion_tokens INTEGER, outcome TEXT,
  error TEXT, unwritten INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_llm_calls_review ON llm_calls(review_id);
CREATE INDEX IF NOT EXISTS ix_llm_calls_user ON llm_calls(user, started_at);
CREATE TABLE IF NOT EXISTS llm_requests(id INTEGER PRIMARY KEY AUTOINCREMENT, call_id INTEGER NOT NULL,
  review_id INTEGER, seq INTEGER NOT NULL, sent_at TEXT NOT NULL, elapsed_ms INTEGER, url TEXT, model TEXT,
  status INTEGER, error TEXT, stop_reason TEXT, truncated INTEGER NOT NULL, repair INTEGER NOT NULL,
  max_output_tokens INTEGER, prompt_tokens INTEGER, completion_tokens INTEGER, request BLOB, response BLOB);
CREATE INDEX IF NOT EXISTS ix_llm_requests_call ON llm_requests(call_id);
CREATE INDEX IF NOT EXISTS ix_llm_requests_review ON llm_requests(review_id, sent_at);
CREATE TABLE IF NOT EXISTS llm_budget(review_id INTEGER, budget INTEGER, set_by TEXT, set_at TEXT);
CREATE TABLE IF NOT EXISTS llm_rounds(review_id INTEGER, rounds INTEGER, set_by TEXT, set_at TEXT);
CREATE TABLE IF NOT EXISTS briefs(review_id INTEGER PRIMARY KEY, cache_key TEXT, json TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS ix_briefs_key ON briefs(cache_key);
CREATE TABLE IF NOT EXISTS check_marks(review_id INTEGER, key TEXT, user TEXT, at TEXT, source_line TEXT,
    PRIMARY KEY(review_id, key));
CREATE TABLE IF NOT EXISTS point_marks(review_id INTEGER, key TEXT, state TEXT, user TEXT, at TEXT, text TEXT,
    again INTEGER NOT NULL DEFAULT 0, checks TEXT NOT NULL DEFAULT '[]', PRIMARY KEY(review_id, key));
CREATE TABLE IF NOT EXISTS point_notes(review_id INTEGER, key TEXT, text TEXT, PRIMARY KEY(review_id, key));
CREATE TABLE IF NOT EXISTS reasons_given(review_id INTEGER, cl INTEGER, kind TEXT NOT NULL DEFAULT 'trigger',
    about TEXT NOT NULL DEFAULT '', user TEXT, at TEXT, text TEXT, points TEXT NOT NULL DEFAULT '[]',
    places TEXT NOT NULL DEFAULT '[]', question TEXT NOT NULL DEFAULT '', PRIMARY KEY(review_id, cl, kind, about));
CREATE TABLE IF NOT EXISTS scene_marks(review_id INTEGER, key TEXT, state TEXT, user TEXT, at TEXT, wish TEXT NOT NULL DEFAULT '',
    drawn TEXT, before TEXT, PRIMARY KEY(review_id, key));
CREATE TABLE IF NOT EXISTS scene_requests(review_id INTEGER, key TEXT, job TEXT, state TEXT, why TEXT NOT NULL DEFAULT '',
    asked TEXT NOT NULL DEFAULT '{}', drawn TEXT, PRIMARY KEY(review_id, key));
CREATE TABLE IF NOT EXISTS text_marks(review_id INTEGER, key TEXT, state TEXT, mark TEXT, PRIMARY KEY(review_id, key));
CREATE TABLE IF NOT EXISTS read_ticks(review_id INTEGER, user TEXT, kind TEXT, key TEXT, at TEXT,
    PRIMARY KEY(review_id, user, kind, key));
"""

ANCHOR_KINDS = {"line", "function", "finding", "chapter", "review", "story", "flow", "file", "check", "batch", "scene", "point"}
# What everybody in a review may talk about. The others are what the AI and the rules say of it, which is its creator's alone (spec
# 2026-12-27-issue-then-solution §4): a kind that is new stays with them until somebody puts it here.
PUBLIC_KINDS = frozenset({"line", "function", "review", "file", "batch", "scene"})


def told_anchor(root: dict) -> dict:
    """What the thread that `root` begins is on, as everybody may have it since the review ran again. While it showed everybody what
    was found, one on a batch or a drawing kept words that are the creator's now: a question, a reason, a step of a point's."""
    a = root["anchor"]
    return {**a, "text": ""} if root["was_open"] and root["anchor_kind"] in ("batch", "scene") else a
# a workspace's own columns (spec 2026-10-31 §5): compile_commands is JSON ("auto", a path or a list), settings YAML
WORKSPACE_FIELDS = ("name", "vcs", "p4port", "client", "p4user", "root", "compile_commands", "build_root", "swarm_url",
                    "settings")

# what a run does to the readers' ticks; those on batches stay, since their keys change with what the batch says
_START_OVER = "DELETE FROM read_ticks WHERE review_id=? AND kind<>'batch'"
FINDING_STATES = "finding_states"    # blob: the states people gave findings that drop_analysis deleted

# What an answer that is dear to make was made from, by a name: `Store.stamps`. Triggers keep it, so that no writer can forget to,
# an older version or another process on this database neither, and the stamp changes in the transaction of what it stands for.
_STAMPED = [                          # the name, the table, and which of its rows
    ("read", "blobs", "{row}.key IN ('guided_read', 'guided_scenes')"),
    ("code", "blobs", "({row}.key IN ('board', 'changed_files') OR {row}.key GLOB 'board:*' OR {row}.key GLOB 'changed_file:*')"),
    ("findings", "blobs", "{row}.key = 'reading'"), ("findings", "findings", "1"),
    ("ticks", "read_ticks", "{row}.kind = 'batch'"),       # who reviewed which batch
    ("marks", "check_marks", "1"), ("marks", "point_marks", "1"),
    ("marks", "reasons_given", "1"), ("answers", "reasons_given", "1"), ("scenes", "scene_marks", "1")]


def _stamping() -> str:
    out = ["CREATE TABLE IF NOT EXISTS stamps(review_id INTEGER, what TEXT, stamp TEXT, PRIMARY KEY(review_id, what));"]
    for what, table, when in _STAMPED:
        for event in ("INSERT", "UPDATE", "DELETE"):
            row = "OLD" if event == "DELETE" else "NEW"
            # no INSERT OR REPLACE: the statement that sets a trigger off overrides how its own handle a conflict
            out.append(f"CREATE TRIGGER IF NOT EXISTS stamp_{what}_{table}_{event.lower()} AFTER {event} ON {table} "
                       f"WHEN {when.format(row=row)} BEGIN "
                       f"DELETE FROM stamps WHERE review_id={row}.review_id AND what='{what}'; "
                       f"INSERT INTO stamps(review_id, what, stamp) VALUES({row}.review_id, '{what}', hex(randomblob(16))); END;")
    return "\n".join(out)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _dump(obj: Any) -> str:
    if isinstance(obj, BaseModel):
        return obj.model_dump_json()
    if isinstance(obj, list) and obj and isinstance(obj[0], BaseModel):
        return "[" + ",".join(o.model_dump_json() for o in obj) + "]"
    return json.dumps(obj)


class Store:
    def __init__(self, path: Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = Path(path)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            had_logins = self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_logins'").fetchone() is not None
            self._db.executescript(_SCHEMA)
            self._db.executescript(_stamping())
            cols = {r[1] for r in self._db.execute("PRAGMA table_info(comments)")}
            if "ai_meta" not in cols:                # databases made before @tortoise
                self._db.execute("ALTER TABLE comments ADD COLUMN ai_meta TEXT")
            marks = {r[1] for r in self._db.execute("PRAGMA table_info(check_marks)")}
            if "point" not in marks:                 # databases made before points were settled: whose "Fine as it is" made a mark
                self._db.execute("ALTER TABLE check_marks ADD COLUMN point TEXT NOT NULL DEFAULT ''")
            reasons = {r[1] for r in self._db.execute("PRAGMA table_info(reasons_given)")}
            if "kind" not in reasons:
                with self._db:                       # databases made while a changelist had one answer on why it was made
                    self._db.execute("BEGIN IMMEDIATE")
                    self._db.execute("ALTER TABLE reasons_given RENAME TO reasons_given_before")
                    self._db.execute(next(s for s in _SCHEMA.split(";") if "EXISTS reasons_given(" in s))
                    # an answer may hold the points of other questions, which were taken for the same then
                    self._db.execute("INSERT INTO reasons_given(review_id, cl, user, at, text" + (
                        ", kind, about, points, places) SELECT review_id, cl, user, at, text, iif(about='', 'trigger', ''), about, "
                        "iif(about<>'' AND json_array_length(points)=1, points, '[]'), places" if "about" in reasons else
                        ") SELECT review_id, cl, user, at, text") + " FROM reasons_given_before")
                    self._db.execute("DROP TABLE reasons_given_before")
                self._db.executescript(_stamping())      # its triggers went with the table that was renamed
            elif "question" not in reasons:          # databases made while an answer didn't keep what was asked
                self._db.execute("ALTER TABLE reasons_given ADD COLUMN question TEXT NOT NULL DEFAULT ''")
            asked = {r[1] for r in self._db.execute("PRAGMA table_info(scene_requests)")}
            if "asked" not in asked:                 # databases made while a finished drawing didn't wait for its creator
                self._db.execute("ALTER TABLE scene_requests ADD COLUMN asked TEXT NOT NULL DEFAULT '{}'")
                self._db.execute("ALTER TABLE scene_requests ADD COLUMN drawn TEXT")
            calls = {r[1] for r in self._db.execute("PRAGMA table_info(llm_calls)")}
            if "model" not in calls:                 # databases made before the request log
                self._db.execute("ALTER TABLE llm_calls ADD COLUMN model TEXT")
            if "unwritten" not in calls:             # databases made while a call that the service refused counted like any other
                self._db.execute("ALTER TABLE llm_calls ADD COLUMN unwritten INTEGER NOT NULL DEFAULT 0")
            reviews = {r[1] for r in self._db.execute("PRAGMA table_info(reviews)")}
            if "workspace_id" not in reviews:        # databases made before workspaces (spec 2026-10-31 §12)
                self._db.execute("ALTER TABLE reviews ADD COLUMN workspace_id INTEGER")
            if "shared_at" not in reviews:
                # Databases made before findings were their creator's alone: these reviews are shared, and until its next run each
                # shows everybody what it did (`findings_open`), also what is said in it (`was_open`)
                with self._db:
                    self._db.execute("BEGIN IMMEDIATE")
                    if "shared_at" not in {r[1] for r in self._db.execute("PRAGMA table_info(reviews)")}:    # nobody did it yet
                        self._db.execute("ALTER TABLE reviews ADD COLUMN shared_at TEXT")
                        self._db.execute("ALTER TABLE reviews ADD COLUMN findings_open INTEGER NOT NULL DEFAULT 0")
                        self._db.execute("UPDATE reviews SET shared_at=COALESCE(created_at, ''), findings_open=1")
                        if "was_open" not in {r[1] for r in self._db.execute("PRAGMA table_info(comments)")}:   # made just now
                            self._db.execute("ALTER TABLE comments ADD COLUMN was_open INTEGER NOT NULL DEFAULT 0")
                        self._db.execute("UPDATE comments SET was_open=1")
            if self._db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='swarm_summaries'").fetchone() is None:
                # The Swarm reviews that got a review's summary. A table of its own: the version before this one fills
                # `swarm_posts` by position, after its comment went out, so with a sixth column there each retry posts another
                with self._db:
                    self._db.execute("BEGIN")
                    self._db.execute("CREATE TABLE swarm_summaries(review_id INTEGER, swarm_review TEXT, "
                                     "PRIMARY KEY(review_id, swarm_review))")
                    # one posted before this went, as far as anyone can tell, to the review its changelist has now, and counts for
                    # none without one. A database that was given the sixth column all the same knows it. Filled once: a summary
                    # that an older version posts on this database later isn't in it, so the owner isn't asked before the next
                    known = "swarm_review" in {r[1] for r in self._db.execute("PRAGMA table_info(swarm_posts)")}
                    went = "p.swarm_review" if known else "json_extract(c.swarm_json, '$.id')"
                    self._db.execute(
                        f"INSERT OR IGNORE INTO swarm_summaries(review_id, swarm_review) SELECT p.review_id, {went} "
                        "FROM swarm_posts p LEFT JOIN review_cls c ON c.review_id=p.review_id AND c.cl=p.cl "
                        f"WHERE p.kind='summary' AND {went} IS NOT NULL")
            if not had_logins:                       # sign-ins from before per-server sign-in end (spec 2026-10-31 §12)
                with self._db:
                    self._db.execute("DELETE FROM sessions")

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock, self._db:
            return self._db.execute(sql, params)

    def _all(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, params).fetchall()]

    # ---- reviews ---------------------------------------------------------
    def create_review(self, title: str, created_by: str, cls: list[int], workspace_id: int | None = None,
                      draft: bool = False) -> int:
        """`draft`: nobody but its creator sees it until it is shared (`share`)."""
        now = _now()
        cur = self._exec("INSERT INTO reviews(title, created_by, created_at, status, risk, workspace_id, shared_at) "
                         "VALUES(?,?,?,?,?,?,?)", (title, created_by, now, "queued", None, workspace_id, None if draft else now))
        rid = int(cur.lastrowid)
        for cl in sorted(set(cls)):
            self._exec("INSERT INTO review_cls(review_id, cl, status) VALUES(?,?,?)", (rid, cl, "unknown"))
        return rid

    def share(self, rid: int) -> str:
        """Open a draft to everybody, and say since when it is; only its creator closes it again."""
        self._exec("UPDATE reviews SET shared_at=? WHERE id=? AND shared_at IS NULL", (_now(), rid))
        return self.get_review(rid)["shared_at"]

    def unshare(self, rid: int) -> None:
        """A draft again, for its creator alone. What was said in it stays, and is there when it is shared again."""
        self._exec("UPDATE reviews SET shared_at=NULL WHERE id=?", (rid,))

    def _with_cls(self, r: dict) -> dict:
        r["findings_open"] = bool(r["findings_open"])
        r["cls"] = [row["cl"] for row in self._all("SELECT cl FROM review_cls WHERE review_id=? ORDER BY cl",
                                                    (r["id"],))]
        return r

    def list_reviews(self) -> list[dict]:
        return [self._with_cls(r) for r in self._all("SELECT * FROM reviews ORDER BY id DESC")]

    def get_review(self, rid: int) -> dict | None:
        rows = self._all("SELECT * FROM reviews WHERE id=?", (rid,))
        return self._with_cls(rows[0]) if rows else None

    def adopt_reviews(self, wid: int) -> int:
        """Reviews made before workspaces belong to the seed (spec 2026-10-31 §12); how many there were."""
        return self._exec("UPDATE reviews SET workspace_id=? WHERE workspace_id IS NULL", (wid,)).rowcount

    def review_count(self, wid: int) -> int:
        return self._all("SELECT COUNT(*) AS n FROM reviews WHERE workspace_id=?", (wid,))[0]["n"]

    # ---- workspaces (spec 2026-10-31 §5) -----------------------------------------
    def add_workspace(self, fields: dict, source: str, created_by: str) -> int:
        """A new workspace (`source` "config" for the seed, "ui" for one added on the Workspaces page); a name or root
        another has raises sqlite3.IntegrityError."""
        now = _now()
        cols = WORKSPACE_FIELDS + ("source", "created_by", "created_at", "updated_at")
        cur = self._exec(f"INSERT INTO workspaces({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                         tuple(fields.get(k) for k in WORKSPACE_FIELDS) + (source, created_by, now, now))
        return int(cur.lastrowid)

    def update_workspace(self, wid: int, fields: dict) -> None:
        sets = ", ".join(f"{k}=?" for k in WORKSPACE_FIELDS)
        self._exec(f"UPDATE workspaces SET {sets}, updated_at=? WHERE id=?",
                   tuple(fields.get(k) for k in WORKSPACE_FIELDS) + (_now(), wid))

    def delete_workspace(self, wid: int) -> None:
        self._exec("DELETE FROM workspaces WHERE id=?", (wid,))

    def get_workspace(self, wid: int) -> dict | None:
        rows = self._all("SELECT * FROM workspaces WHERE id=?", (wid,))
        return rows[0] if rows else None

    def list_workspaces(self) -> list[dict]:
        return self._all("SELECT * FROM workspaces ORDER BY name")

    def seed_workspace(self) -> dict | None:
        """The workspace registered from tortoise.yaml."""
        rows = self._all("SELECT * FROM workspaces WHERE source='config' ORDER BY id")
        return rows[0] if rows else None

    def set_review_status(self, rid: int, status: str, risk: str | None = None) -> None:
        if risk is None:
            self._exec("UPDATE reviews SET status=? WHERE id=?", (status, rid))
        else:
            self._exec("UPDATE reviews SET status=?, risk=? WHERE id=?", (status, risk, rid))

    def review_mode(self, rid: int) -> str:
        """What the review's last run was asked for: "changes" (its changelists alone) or "full" (the analysis, as every
        review stored before modes)."""
        return self.get_blob(rid, "mode") or "full"

    def upsert_cl(self, rid: int, meta: ClMeta) -> None:
        self._exec("INSERT INTO review_cls(review_id, cl, status, user, description) VALUES(?,?,?,?,?) "
                   "ON CONFLICT(review_id, cl) DO UPDATE SET status=excluded.status, user=excluded.user, "
                   "description=excluded.description", (rid, meta.cl, meta.status, meta.user, meta.description))

    def set_cl_swarm(self, rid: int, cl: int, swarm: dict | None) -> None:
        self._exec("UPDATE review_cls SET swarm_json=? WHERE review_id=? AND cl=?",
                   (json.dumps(swarm) if swarm is not None else None, rid, cl))

    def list_cls(self, rid: int) -> list[dict]:
        out = []
        for r in self._all("SELECT * FROM review_cls WHERE review_id=? ORDER BY cl", (rid,)):
            r["swarm"] = json.loads(r.pop("swarm_json")) if r.get("swarm_json") else None
            out.append(r)
        return out

    # ---- stages & blobs --------------------------------------------------
    def reset_stages(self, rid: int, names: list[str]) -> None:
        """In one transaction, so that the stages there are always belong to one run."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM stages WHERE review_id=?", (rid,))
            self._db.executemany("INSERT INTO stages(review_id, name, status, message) VALUES(?,?,'pending','')",
                                 [(rid, n) for n in names])

    def start_run(self, rid: int, names: list[str], drop: list[str], puts: dict[str, Any]) -> None:
        """A run's start, in one transaction: its stages wait, the blobs named in `drop` go, and `puts` are stored. So whoever
        looks at the stages to see which run a blob is of never finds one run's stages with the other's blobs. A point that was
        to be fixed before it is open `again` if this run still finds it. From here on what is found is the creator's alone."""
        rows = [(rid, k, _dump(v)) for k, v in puts.items()]
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.executemany("DELETE FROM blobs WHERE review_id=? AND key=?", [(rid, k) for k in drop])
            self._db.executemany("INSERT OR REPLACE INTO blobs(review_id, key, json) VALUES(?,?,?)", rows)
            self._db.execute("UPDATE reviews SET findings_open=0 WHERE id=?", (rid,))
            self._db.execute("UPDATE point_marks SET again=1 WHERE review_id=? AND state='fixing'", (rid,))
            self._db.execute("DELETE FROM stages WHERE review_id=?", (rid,))
            self._db.executemany("INSERT INTO stages(review_id, name, status, message) VALUES(?,?,'pending','')",
                                 [(rid, n) for n in names])

    def stamps(self, rid: int) -> dict[str, str]:
        """Of the review's guided read ("read"), of the boards and changed files ("code") and of its findings ("findings"), each a
        name that no earlier or later content has. One that never changed since stamps are kept has none, which is as good.
        Whoever keeps what they made from these takes the stamp first: a change that comes between makes it one of the past."""
        return {r["what"]: r["stamp"] for r in self._all("SELECT what, stamp FROM stamps WHERE review_id=? ORDER BY what", (rid,))}

    def last_call(self) -> int:
        """The newest AI call in the ledger, of any review; 0: there is none."""
        return self._all("SELECT COALESCE(MAX(id), 0) AS n FROM llm_calls")[0]["n"]

    def waiting_reruns(self, name: str) -> list[int]:
        """Finished reviews (done, degraded) whose stage `name` waits or runs: a re-run of that stage alone, queued by a
        server that stopped before it finished."""
        return [r["id"] for r in self._all(
            "SELECT r.id FROM reviews r JOIN stages s ON s.review_id = r.id WHERE r.status IN ('done', 'degraded') "
            "AND s.name = ? AND s.status IN ('pending', 'running') ORDER BY r.id", (name,))]

    def unfinished_reviews(self) -> list[int]:
        """Reviews whose run waits or goes on, by their status."""
        return [r["id"] for r in self._all("SELECT id FROM reviews WHERE status IN ('queued', 'running') ORDER BY id")]

    def ensure_stage(self, rid: int, name: str) -> None:
        """Give review `rid` a row for stage `name` when it has none, as a run before the stage existed left it."""
        self._exec("INSERT INTO stages(review_id, name, status, message) SELECT ?, ?, 'pending', '' "
                   "WHERE NOT EXISTS (SELECT 1 FROM stages WHERE review_id=? AND name=?)", (rid, name, rid, name))

    def set_stage(self, rid: int, name: str, status: str, message: str = "") -> None:
        if status == "running":
            self._exec("UPDATE stages SET status=?, message=?, started_at=? WHERE review_id=? AND name=?",
                       (status, message, _now(), rid, name))
        else:
            self._exec("UPDATE stages SET status=?, message=?, finished_at=? WHERE review_id=? AND name=?",
                       (status, message, _now(), rid, name))

    def list_stages(self, rid: int) -> list[dict]:
        return self._all("SELECT name, status, message, started_at, finished_at FROM stages WHERE review_id=? "
                         "ORDER BY rowid", (rid,))

    def put_blob(self, rid: int, key: str, obj: Any) -> None:
        self._exec("INSERT OR REPLACE INTO blobs(review_id, key, json) VALUES(?,?,?)", (rid, key, _dump(obj)))

    def put_blob_if(self, rid: int, key: str, obj: Any, check: Callable[[], None]) -> None:
        """Stores a blob unless `check` raises. Nothing, in another process either, is written between the two. `check` only
        reads."""
        self.replace_blobs(rid, [], [], {key: obj}, check)

    def replace_blobs(self, rid: int, keys: list[str], prefixes: list[str], puts: dict[str, Any],
                      check: Callable[[], None] | None = None) -> None:
        """In one transaction: remove the review's blobs named in `keys` or starting with one of `prefixes`, then store
        `puts`. Every value is serialised first, so a value that can't be stored changes nothing. `check`: as in
        `put_blob_if`."""
        rows = [(rid, k, _dump(v)) for k, v in puts.items()]
        with self._lock, self._db:
            if check is not None:
                self._db.execute("BEGIN IMMEDIATE")
                check()
            for k in keys:
                self._db.execute("DELETE FROM blobs WHERE review_id=? AND key=?", (rid, k))
            for p in prefixes:
                self._db.execute("DELETE FROM blobs WHERE review_id=? AND substr(key, 1, ?)=?", (rid, len(p), p))
            self._db.executemany("INSERT OR REPLACE INTO blobs(review_id, key, json) VALUES(?,?,?)", rows)

    def blob_keys(self, rid: int, prefix: str) -> list[str]:
        return [r["key"] for r in self._all("SELECT key FROM blobs WHERE review_id=? AND substr(key, 1, ?)=? ORDER BY key",
                                            (rid, len(prefix), prefix))]

    def blobs_named(self, key: str) -> dict[int, Any]:
        """The blob of this name of every review that has one."""
        return {r["review_id"]: json.loads(r["json"]) for r in
                self._all("SELECT review_id, json FROM blobs WHERE key=? ORDER BY review_id", (key,))}

    def get_blob(self, rid: int, key: str) -> Any:
        rows = self._all("SELECT json FROM blobs WHERE review_id=? AND key=?", (rid, key))
        return json.loads(rows[0]["json"]) if rows else None

    def get_blobs(self, rid: int, keys: list[str]) -> dict[str, Any]:
        """Those of the blobs that the review has, read at one moment, for blobs that belong together."""
        rows = self._all(f"SELECT key, json FROM blobs WHERE review_id=? AND key IN ({','.join('?' * len(keys))})", (rid, *keys))
        return {r["key"]: json.loads(r["json"]) for r in rows}

    def has_blob(self, rid: int, key: str) -> bool:
        """Whether the review has the blob, without reading it."""
        return bool(self._all("SELECT 1 FROM blobs WHERE review_id=? AND key=?", (rid, key)))

    # ---- findings --------------------------------------------------------
    def put_findings(self, rid: int, findings: list[Finding]) -> None:
        """Replace findings; keep ack/dismiss state for findings with the same (kind, title). The states a dropped
        analysis left are applied the same way, once: from then on the rows hold them."""
        with self._lock, self._db:
            old = {(kind, title): state for kind, title, state in self.get_blob(rid, FINDING_STATES) or []}
            old |= self._finding_states(rid)
            self._db.execute("DELETE FROM blobs WHERE review_id=? AND key=?", (rid, FINDING_STATES))
            self._db.execute("DELETE FROM findings WHERE review_id=?", (rid,))
            for f in findings:
                f.state = old.get((f.kind, f.title), f.state)
                self._db.execute(
                    "INSERT INTO findings(review_id, id, severity, kind, title, json, state) VALUES(?,?,?,?,?,?,?)",
                    (rid, f.id, f.severity, f.kind, f.title, f.model_dump_json(), f.state))

    def _finding_states(self, rid: int) -> dict[tuple[str, str], str]:
        return {(r["kind"], r["title"]): r["state"] for r in
                self._all("SELECT kind, title, state FROM findings WHERE review_id=? ORDER BY rowid", (rid,))}

    def drop_analysis(self, rid: int, keep: set[str], keep_prefixes: tuple[str, ...]) -> None:
        """In one transaction: remove the review's findings, risk, read ticks and every blob but those named in `keep` or
        starting with one of `keep_prefixes`. The states people gave findings wait in a blob for the next put_findings."""
        with self._lock, self._db:
            decided = [[kind, title, state] for (kind, title), state in self._finding_states(rid).items()
                       if state != "open"]
            for key in self.blob_keys(rid, ""):
                if key not in keep and key != FINDING_STATES and not key.startswith(keep_prefixes):
                    self._db.execute("DELETE FROM blobs WHERE review_id=? AND key=?", (rid, key))
            if decided:                          # none: an earlier drop's still wait, or every finding was open
                self._db.execute("INSERT OR REPLACE INTO blobs(review_id, key, json) VALUES(?,?,?)",
                                 (rid, FINDING_STATES, _dump(decided)))
            self._db.execute("DELETE FROM findings WHERE review_id=?", (rid,))
            self._db.execute("UPDATE reviews SET risk=NULL WHERE id=?", (rid,))
            self._db.execute(_START_OVER, (rid,))

    def list_findings(self, rid: int) -> list[Finding]:
        out = []
        for r in self._all("SELECT json, state FROM findings WHERE review_id=? ORDER BY rowid", (rid,)):
            f = Finding.model_validate_json(r["json"])
            f.state = r["state"]
            out.append(f)
        return out

    def set_finding_state(self, rid: int, fid: str, state: str) -> bool:
        cur = self._exec("UPDATE findings SET state=? WHERE review_id=? AND id=?", (state, rid, fid))
        return cur.rowcount > 0

    # ---- comments --------------------------------------------------------
    def add_comment(self, rid: int, author: str, body: str, anchor_kind: str, anchor: dict,
                    parent_id: int | None = None) -> dict:
        if anchor_kind not in ANCHOR_KINDS:
            raise ValueError(f"bad anchor kind {anchor_kind}")
        cur = self._exec("INSERT INTO comments(review_id, parent_id, author, body, anchor_kind, anchor_json, created_at, was_open) "
                         "VALUES(?,?,?,?,?,?,?,COALESCE((SELECT findings_open FROM reviews WHERE id=?), 0))",
                         (rid, parent_id, author, body, anchor_kind, json.dumps(anchor), _now(), rid))
        return self.get_comment(int(cur.lastrowid))

    def _comment(self, r: dict) -> dict:
        r["anchor"] = json.loads(r.pop("anchor_json"))
        r["resolved"], r["was_open"] = bool(r["resolved"]), bool(r["was_open"])      # said while everybody saw the findings
        r["ai_meta"] = json.loads(r["ai_meta"]) if r.get("ai_meta") else None
        return r

    def root_of(self, c: dict) -> dict | None:
        """The comment that begins the thread `c` is in; None: it is gone."""
        while c is not None and c["parent_id"] is not None:
            c = self.get_comment(c["parent_id"])
        return c

    def answers_of(self, c: dict) -> list[dict]:
        """The answers to `c`, and those to them."""
        under, every = {c["id"]}, self.list_comments(c["review_id"])
        while more := {x["id"] for x in every if x["parent_id"] in under} - under:
            under |= more
        return [x for x in every if x["id"] in under and x["id"] != c["id"]]

    def end_pending_ai_replies(self, body: str) -> int:
        """At startup: @tortoise replies left pending by a stopped server get `body` and stop being pending."""
        n = 0
        for r in self._all("SELECT id, ai_meta FROM comments WHERE ai_meta IS NOT NULL"):
            meta = json.loads(r["ai_meta"])
            if meta.get("pending"):
                meta.update(pending=False, error="interrupted")
                self.set_ai_reply(r["id"], body, meta)
                n += 1
        return n

    def set_ai_reply(self, cid: int, body: str, meta: dict) -> dict | None:
        """An @tortoise reply's text and its state (pending, round, read, files, calls, error)."""
        self._exec("UPDATE comments SET body=?, ai_meta=? WHERE id=?", (body, json.dumps(meta), cid))
        return self.get_comment(cid)

    def get_comment(self, cid: int) -> dict | None:
        rows = self._all("SELECT * FROM comments WHERE id=?", (cid,))
        return self._comment(rows[0]) if rows else None

    def list_comments(self, rid: int) -> list[dict]:
        return [self._comment(r) for r in self._all("SELECT * FROM comments WHERE review_id=? ORDER BY id", (rid,))]

    def update_comment(self, cid: int, body: str | None = None, resolved: bool | None = None) -> dict | None:
        if body is not None:
            self._exec("UPDATE comments SET body=?, edited_at=? WHERE id=?", (body, _now(), cid))
        if resolved is not None:
            self._exec("UPDATE comments SET resolved=? WHERE id=?", (int(resolved), cid))
        return self.get_comment(cid)

    def delete_comment(self, cid: int, seen: Collection[int] | None = None) -> bool:
        """Delete a comment with its answers, and theirs; with `seen` only if it has no others. Returns whether it is gone."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            under = "WITH RECURSIVE t(id) AS (VALUES(?) UNION SELECT c.id FROM comments c JOIN t ON c.parent_id=t.id) "
            thread = {r["id"] for r in self._db.execute(under + "SELECT id FROM t", (cid,))}
            if seen is not None and thread - {cid, *seen}:
                return False
            self._db.execute(under + "DELETE FROM comments WHERE id IN (SELECT id FROM t)", (cid,))
        return True

    # ---- To check marks (spec 2026-10-07-review-reading §7.4) -------------
    def set_mark(self, rid: int, key: str, user: str, source_line: str) -> dict:
        """Mark a check "looks fine" for everyone viewing the review; `source_line` is the line it was marked at."""
        at = _now()
        self._exec("INSERT OR REPLACE INTO check_marks(review_id, key, user, at, source_line) VALUES(?,?,?,?,?)",
                   (rid, key, user, at, source_line))
        return {"key": key, "user": user, "at": at, "source_line": source_line}

    def set_marks(self, rid: int, user: str, checks: list[tuple[str, str]]) -> list[dict]:
        """All look fine (spec 2026-10-16 §4.3): mark each (key, source_line) and tick it read for `user`, in one
        transaction."""
        at = _now()
        with self._lock, self._db:
            self._db.executemany("INSERT OR IGNORE INTO read_ticks(review_id, user, kind, key, at) VALUES(?,?,?,?,?)",
                                 [(rid, user, "check", key, at) for key, _ in checks])
            self._db.executemany("INSERT OR REPLACE INTO check_marks(review_id, key, user, at, source_line) "
                                 "VALUES(?,?,?,?,?)", [(rid, key, user, at, line) for key, line in checks])
        return [{"key": key, "user": user, "at": at, "source_line": line} for key, line in checks]

    def clear_mark(self, rid: int, key: str) -> None:
        self._exec("DELETE FROM check_marks WHERE review_id=? AND key=?", (rid, key))

    def clear_marks(self, rid: int, keys: list[str]) -> None:
        """Reopen each of `keys` (a flow's places, together), in one transaction: all of them or none."""
        with self._lock, self._db:
            self._db.executemany("DELETE FROM check_marks WHERE review_id=? AND key=?", [(rid, key) for key in keys])

    def list_marks(self, rid: int) -> dict[str, dict]:
        return {r["key"]: r for r in self._all("SELECT key, user, at, source_line FROM check_marks WHERE review_id=? "
                                               "ORDER BY key", (rid,))}

    def prune_marks(self, rid: int, keep: set[str]) -> None:
        """A re-run drops the marks of checks it no longer finds."""
        for key in set(self.list_marks(rid)) - keep:
            self.clear_mark(rid, key)

    # ---- what the creator did with the points (spec 2026-12-27-issue-then-solution §5), for the creator alone -------------
    def point_marks(self, rid: int) -> dict[str, dict]:
        return {r["key"]: r | {"again": bool(r["again"]), "checks": json.loads(r["checks"])} for r in self._all(
            "SELECT key, state, user, at, text, again, checks FROM point_marks WHERE review_id=? ORDER BY key", (rid,))}

    def mark_point(self, rid: int, key: str, state: str, user: str, text: str, lines: dict[str, str],
                   read: str | None, anchor: dict | None = None,
                   same: Callable[[], bool] = lambda: True) -> tuple[bool, int | None]:
        """Settle a point, in one transaction with all that goes with it. `lines`: the checks it rests on and the line of code
        each is at: a `fine` one marks those that look fine to nobody yet. `anchor`: of one that
        is `asked`, the line its comment goes to, which is made once for the same text. `read`: the stamp of the read that all
        this was looked up in; `same`: whether what else it goes by is still so. Whether both are, and nothing is written if not;
        and the comment's id."""
        cid = None
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if self.stamps(rid).get("read") != read or not same():
                return False, None
            was = self.point_marks(rid).get(key)
            if anchor is not None and (was is None or (was["state"], was["text"]) != (state, text)):
                cid = int(self._db.execute(
                    "INSERT INTO comments(review_id, author, body, anchor_kind, anchor_json, created_at, was_open) "
                    "VALUES(?,?,?,'line',?,?,(SELECT findings_open FROM reviews WHERE id=?))",
                    (rid, user, text, json.dumps(anchor), _now(), rid)).lastrowid)
            if state != "fine":
                self._take_back(rid, key)
            self._db.execute("INSERT OR REPLACE INTO point_marks(review_id, key, state, user, at, text, checks) "
                             "VALUES(?,?,?,?,?,?,?)", (rid, key, state, user, _now(), text, json.dumps(sorted(lines))))
            if state == "fine":
                self._look_fine(rid, key, user, lines)
                if text:
                    self._db.execute("DELETE FROM point_notes WHERE review_id=? AND key=?", (rid, key))
        return True, cid

    def point_notes(self, rid: int) -> dict[str, str]:
        """Why a point was fine, by its key, as its creator wrote it before they took that back."""
        return {r["key"]: r["text"] for r in self._all("SELECT key, text FROM point_notes WHERE review_id=? ORDER BY key", (rid,))}

    def widen_point(self, rid: int, key: str, lines: dict[str, str]) -> None:
        """A new read rests a point on these checks: if it is `fine`, those that it didn't rest on before are marked too. One
        that it did, and somebody reopened, stays open."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            was = self.point_marks(rid).get(key)
            if was is not None and was["state"] == "fine" and {*was["checks"]} != lines.keys():
                self._look_fine(rid, key, was["user"], {k: lines[k] for k in lines.keys() - {*was["checks"]}})
                self._db.execute("UPDATE point_marks SET checks=? WHERE review_id=? AND key=?",
                                 (json.dumps(sorted(lines)), rid, key))

    def reopen_point(self, rid: int, key: str, checks: list[str], marked: bool) -> None:
        """Take back what was done with a point, with the check marks that this made, but not a comment. `marked`: whether whoever
        takes it back saw a mark on it. If none, it was settled through its `checks`, so the marks of those go, whoever made them.
        If its mark is gone by now, somebody took it back at the same time, and nothing is left to do."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("INSERT OR REPLACE INTO point_notes(review_id, key, text) "
                             "SELECT review_id, key, text FROM point_marks "
                             "WHERE review_id=? AND key=? AND state='fine' AND text<>''", (rid, key))
            if self._db.execute("DELETE FROM point_marks WHERE review_id=? AND key=?", (rid, key)).rowcount:
                self._take_back(rid, key)
            elif not marked:
                self._db.executemany("DELETE FROM check_marks WHERE review_id=? AND key=?", [(rid, k) for k in checks])

    def drop_point_marks(self, rid: int, keys: Collection[str]) -> None:
        """Of points that are gone. The marks of their checks stay: these are open checks that look fine to somebody."""
        with self._lock, self._db:
            for table in ("point_marks", "point_notes"):
                self._db.executemany(f"DELETE FROM {table} WHERE review_id=? AND key=?", [(rid, k) for k in keys])

    # ---- what the creator did with the animations (guided/marking.py) ------
    def scene_marks(self, rid: int) -> dict[str, dict]:
        """By the scene's key. `drawn` is the version that stands now, or stood before it was removed, `before` the mark before this
        one: both as JSON."""
        return {r["key"]: r | {"drawn": json.loads(r["drawn"]), "before": json.loads(r["before"])} for r in self._all(
            "SELECT key, state, user, at, wish, drawn, before FROM scene_marks WHERE review_id=? ORDER BY at DESC, rowid DESC",
            (rid,))}

    def scene_requests(self, rid: int) -> dict[str, dict]:
        """The drawings that the creator asked for, by the key of the scene, or of the point that had none: one that is being made
        ("drawing"), that waits until its creator puts it in place ("ready", with what was `drawn`), or that brought nothing
        ("failed", with `why`). `asked`: what for."""
        return {r["key"]: r | {"asked": json.loads(r["asked"]), "drawn": json.loads(r["drawn"] or "null")} for r in self._all(
            "SELECT key, job, state, why, asked, drawn FROM scene_requests WHERE review_id=? ORDER BY key", (rid,))}

    def change_scenes(self, rid: int, blob: str, change: Callable[[Any, Rows, Rows], tuple[Any, Rows, Rows] | None],
                      puts: Callable[[Any], dict[str, Any]] = lambda scenes: {}, check: Callable[[], None] | None = None,
                      texts: Callable[[Rows], Rows] | None = None) -> None:
        """In one transaction: the scenes of the review, which the blob `blob` holds, the creator's marks on them and what they
        asked for, as `change` makes these from what they are now (None: there are no scenes), and the blobs that `puts` makes from
        the new scenes. None from `change` leaves everything as it is. `check`: as in `put_blob_if`. `texts`: what becomes of
        what the creator did with the texts (`text_marks`), before `puts` is asked."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if check is not None:
                check()
            had, asked = self.scene_marks(rid), self.scene_requests(rid)
            if (made := change(self.get_blob(rid, blob), had, asked)) is None:
                return
            scenes, marks, requests = made
            if texts is not None:
                self._put_text_marks(rid, texts(self.text_marks(rid)))
            rows = [(rid, k, _dump(v)) for k, v in puts(scenes).items()]
            if scenes is None:
                self._db.execute("DELETE FROM blobs WHERE review_id=? AND key=?", (rid, blob))
            elif (now := _dump(scenes)) != self._raw(rid, blob):
                rows.append((rid, blob, now))
            self._db.executemany("INSERT OR REPLACE INTO blobs(review_id, key, json) VALUES(?,?,?)", rows)
            self._db.executemany("DELETE FROM scene_marks WHERE review_id=? AND key=?",
                                 [(rid, k) for k in had.keys() - marks.keys()])
            self._db.executemany(
                "INSERT OR REPLACE INTO scene_marks(review_id, key, state, user, at, wish, drawn, before) VALUES(?,?,?,?,?,?,?,?)",
                [(rid, k, *(m[f] for f in ("state", "user", "at", "wish")), _dump(m["drawn"]), _dump(m["before"]))
                 for k, m in marks.items() if m != had.get(k)])
            self._db.executemany("DELETE FROM scene_requests WHERE review_id=? AND key=?",
                                 [(rid, k) for k in asked.keys() - requests.keys()])
            self._db.executemany(
                "UPDATE scene_requests SET state=?, why=?, asked=?, drawn=? WHERE review_id=? AND key=?",
                [(r["state"], r["why"], _dump(r["asked"]), r["drawn"] and _dump(r["drawn"]), rid, k)
                 for k, r in requests.items() if r != asked[k]])

    # ---- what the creator did with the texts of a batch (guided/rewriting.py) ------
    def text_marks(self, rid: int) -> Rows:
        """By the batch and the text, "B1:issue": what `rewriting.Rewrite` holds."""
        return {r["key"]: json.loads(r["mark"]) for r in self._all(
            "SELECT key, mark FROM text_marks WHERE review_id=? ORDER BY key", (rid,))}

    def _put_text_marks(self, rid: int, rows: Rows) -> None:
        self._db.execute("DELETE FROM text_marks WHERE review_id=?", (rid,))
        self._db.executemany("INSERT INTO text_marks(review_id, key, state, mark) VALUES(?,?,?,?)",
                             [(rid, k, r["state"], _dump(r)) for k, r in rows.items()])

    def change_texts(self, rid: int, blob: str, change: Callable[[Any, Rows], tuple[Any, Rows] | None]) -> None:
        """In one transaction: the read of the review, which the blob `blob` holds, and what its creator did with its texts, as
        `change` makes these from what they are now. A read of None stays as it is, and None from `change` leaves all as it is."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if (made := change(self.get_blob(rid, blob), self.text_marks(rid))) is None:
                return
            read, rows = made
            if read is not None:
                self._db.execute("INSERT OR REPLACE INTO blobs(review_id, key, json) VALUES(?,?,?)", (rid, blob, _dump(read)))
            self._put_text_marks(rid, rows)

    def texts_under_way(self) -> list[int]:
        """The reviews of which a text is being written."""
        return [r["review_id"] for r in self._all(
            "SELECT DISTINCT review_id FROM text_marks WHERE state='writing' ORDER BY review_id")]

    def _raw(self, rid: int, key: str) -> str | None:
        rows = self._all("SELECT json FROM blobs WHERE review_id=? AND key=?", (rid, key))
        return rows[0]["json"] if rows else None

    def ask_scene(self, rid: int, key: str, job: str, asked: dict, may: Callable[[], None], read: str | None) -> bool | None:
        """Notes that a scene is being drawn for `key`, in place of what was asked for it before; False when one is being drawn
        already. None, and nothing is noted: the read isn't the one with the stamp `read` any more, which `asked` names a batch of.
        `asked`: what for. `may` raises when no more may be drawn."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if self.stamps(rid).get("read") != read:
                return None
            if (was := self.scene_requests(rid).get(key)) is not None and was["state"] == "drawing":
                return False
            may()
            self._db.execute("INSERT OR REPLACE INTO scene_requests(review_id, key, job, state, asked) VALUES(?,?,?,'drawing',?)",
                             (rid, key, job, _dump(asked)))
            return True

    def keep_scene(self, rid: int, key: str, job: str, drawn: Any, read: str | None) -> bool:
        """What a request brought waits for its creator, unless the request has ended already. False, and nothing is kept: the read
        isn't the one with the stamp `read` any more, which gave `drawn` the numbers of its lines."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if self.stamps(rid).get("read") != read:
                return False
            self._db.execute("UPDATE scene_requests SET state='ready', drawn=? WHERE review_id=? AND key=? AND job=? AND "
                             "state='drawing'", (_dump(drawn), rid, key, job))
            return True

    def end_scene(self, rid: int, key: str, job: str, why: str) -> None:
        """The request brought nothing, unless it has ended already."""
        self._exec("UPDATE scene_requests SET state='failed', why=? WHERE review_id=? AND key=? AND job=? AND state='drawing'",
                   (why, rid, key, job))

    def end_all_scenes(self, why: str) -> int:
        """At startup: what was being drawn is lost with the queue of the server that stopped. What was drawn goes on waiting."""
        return self._exec("UPDATE scene_requests SET state='failed', why=? WHERE state='drawing'", (why,)).rowcount

    def _look_fine(self, rid: int, point: str, user: str, lines: dict[str, str]) -> None:
        """Mark these checks for a point, but not one that is marked already, unless its line of code has changed since."""
        at = _now()
        self._db.executemany("INSERT OR IGNORE INTO read_ticks(review_id, user, kind, key, at) VALUES(?,?,'check',?,?)",
                             [(rid, user, k, at) for k in lines])
        self._db.executemany(
            "INSERT INTO check_marks(review_id, key, user, at, source_line, point) VALUES(?,?,?,?,?,?) ON CONFLICT(review_id, key) "
            "DO UPDATE SET user=excluded.user, at=excluded.at, source_line=excluded.source_line, point=excluded.point "
            "WHERE check_marks.source_line<>excluded.source_line", [(rid, k, user, at, line, point) for k, line in lines.items()])

    def _take_back(self, rid: int, point: str) -> None:
        """Take back the check marks that a point's `fine` made. One that another fine point rests on too stays, for that one."""
        for other, m in self.point_marks(rid).items():
            if other != point and m["state"] == "fine":
                self._db.executemany("UPDATE check_marks SET point=? WHERE review_id=? AND key=? AND point=?",
                                     [(other, rid, check, point) for check in m["checks"]])
        self._db.execute("DELETE FROM check_marks WHERE review_id=? AND point=?", (rid, point))

    def give_reason(self, rid: int, user: str, text: str, cl: int, kind: str = "trigger", about: str = "",
                    points: Collection[str] = (), places: Collection[list[str]] = (), question: str = "",
                    same: Callable[[], bool] = lambda: True) -> dict | None:
        """What a creator answers to a question on a changelist (`guided/answers.py` `Question`), in their own words; in place of
        what they answered to it before. `same`: whether what it goes by is still so; None, and nothing is written, if not."""
        at = _now()
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if not same():
                return None
            self._db.execute("INSERT OR REPLACE INTO reasons_given(review_id, cl, kind, about, user, at, text, points, places, "
                             "question) VALUES(?,?,?,?,?,?,?,?,?,?)",
                             (rid, cl, kind, about, user, at, text, json.dumps(list(points)), json.dumps(list(places)), question))
        return {"cl": cl, "kind": kind, "about": about, "text": text, "by": user, "at": at}

    def take_reason_back(self, rid: int, cl: int, kind: str, about: str) -> bool:
        """Whether there was one."""
        return self._exec("DELETE FROM reasons_given WHERE review_id=? AND cl=? AND kind=? AND about=?",
                          (rid, cl, kind, about)).rowcount > 0

    def reasons_given(self, rid: int) -> list[dict]:
        return [r | {k: json.loads(r[k]) for k in ("points", "places")} for r in self._all(
            "SELECT cl, kind, about, user, at, text, points, places, question FROM reasons_given WHERE review_id=? "
            "ORDER BY cl, kind, about", (rid,))]

    # ---- read ticks (spec 2026-10-07-review-reading-phase2 §6) -----------
    def set_tick(self, rid: int, user: str, kind: str, key: str) -> None:
        """`user` has read the story, check or file `key`, which nobody else sees, or reviewed the batch, which everybody does."""
        self._exec("INSERT OR IGNORE INTO read_ticks(review_id, user, kind, key, at) VALUES(?,?,?,?,?)",
                   (rid, user, kind, key, datetime.now(UTC).isoformat(timespec="microseconds")))

    def clear_tick(self, rid: int, user: str, kind: str, key: str) -> None:
        self._exec("DELETE FROM read_ticks WHERE review_id=? AND user=? AND kind=? AND key=?", (rid, user, kind, key))

    def list_ticks(self, rid: int, user: str) -> dict[str, list[str]]:
        rows = self._all("SELECT kind, key FROM read_ticks WHERE review_id=? AND user=? ORDER BY at, key", (rid, user))
        return {"stories": [r["key"] for r in rows if r["kind"] == "story"],
                "checks": [r["key"] for r in rows if r["kind"] == "check"],
                "files": [r["key"] for r in rows if r["kind"] == "file"],
                "batches": [r["key"] for r in rows if r["kind"] == "batch"]}

    def all_ticks(self, rid: int, kind: str) -> dict[str, list[str]]:
        """Everyone's ticks of one kind: what they are on -> who, by name."""
        out: dict[str, list[str]] = {}
        for r in self._all("SELECT key, user FROM read_ticks WHERE review_id=? AND kind=? ORDER BY key, user", (rid, kind)):
            out.setdefault(r["key"], []).append(r["user"])
        return out

    def tick_times(self, rid: int, kind: str) -> dict[str, dict[str, str]]:
        """The same with when: what they are on -> who -> since when."""
        out: dict[str, dict[str, str]] = {}
        for r in self._all("SELECT key, user, at FROM read_ticks WHERE review_id=? AND kind=? ORDER BY key, user", (rid, kind)):
            out.setdefault(r["key"], {})[r["user"]] = r["at"]
        return out

    def clear_ticks(self, rid: int) -> None:
        """A run starts every reader over (§6.5), but for the batches of the guided read that say what they said."""
        self._exec(_START_OVER, (rid,))

    # ---- sessions: one sign-in per Perforce server (spec 2026-10-31 §5) ---------------
    def open_session(self, ttl_days: int = 7) -> str:
        """A browser session with no sign-in yet; its token is the cookie's value."""
        token = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        self._exec("INSERT INTO sessions VALUES(?,?,?,?)",
                   (_hash(token), None, now.isoformat(), (now + timedelta(days=ttl_days)).isoformat()))
        return token

    def renew_session(self, token: str | None, ttl_days: int = 7) -> str:
        """A new token for the session `token` names, carrying its sign-ins, with a new expiry; the old token ends. A
        sign-in never joins a token the browser already held, so one planted there gains nothing from it."""
        carried = self.session_logins(token) or {}
        new = self.open_session(ttl_days)
        for server, user in carried.items():
            self.add_login(new, server, user)
        if token:
            self.delete_session(token)
        return new

    def add_login(self, token: str, server: str, user: str) -> None:
        """The session's sign-in on `server`; signing in there again replaces it."""
        self._exec("INSERT OR REPLACE INTO session_logins VALUES(?,?,?,?)", (_hash(token), server, user, _now()))

    def session_logins(self, token: str | None) -> dict[str, str] | None:
        """server -> user for a live session; None without one (or when it has expired)."""
        if not token:
            return None
        rows = self._all("SELECT expires_at FROM sessions WHERE token_hash=?", (_hash(token),))
        if not rows or datetime.fromisoformat(rows[0]["expires_at"]) < datetime.now(UTC):
            return None
        got = self._all("SELECT server, user FROM session_logins WHERE token_hash=? ORDER BY server", (_hash(token),))
        return {r["server"]: r["user"] for r in got}

    def delete_session(self, token: str) -> None:
        self._exec("DELETE FROM session_logins WHERE token_hash=?", (_hash(token),))
        self._exec("DELETE FROM sessions WHERE token_hash=?", (_hash(token),))

    # ---- swarm posts & kv ------------------------------------------------
    def record_swarm_post(self, rid: int, cl: int, kind: str, swarm_id: str, review: int | str) -> None:
        """`swarm_id`: of what was made there, a comment or a review; `review`: the Swarm review it was made in, or is."""
        with self._lock, self._db:
            self._db.execute("INSERT INTO swarm_posts(review_id, cl, kind, swarm_id, posted_at) VALUES(?,?,?,?,?)",
                             (rid, cl, kind, swarm_id, _now()))
            if kind == "summary":
                self._db.execute("INSERT OR IGNORE INTO swarm_summaries(review_id, swarm_review) VALUES(?,?)", (rid, str(review)))

    def swarm_posts(self, rid: int, cl: int) -> list[dict]:
        return self._all("SELECT kind, swarm_id, posted_at FROM swarm_posts WHERE review_id=? AND cl=?", (rid, cl))

    def summary_posted(self, rid: int, review: int | str) -> bool:
        """Whether review `rid`'s summary went to that Swarm review, from whichever changelist."""
        return bool(self._all("SELECT 1 FROM swarm_summaries WHERE review_id=? AND swarm_review=?", (rid, str(review))))

    # ---- briefs (spec 2026-10-05-two-tier-stories §7.2) ------------------------
    def put_brief(self, rid: int, key: str, brief: BaseModel) -> None:
        self._exec("INSERT INTO briefs VALUES(?,?,?,?) ON CONFLICT(review_id) DO UPDATE SET cache_key=excluded.cache_key, "
                   "json=excluded.json, created_at=excluded.created_at", (rid, key, brief.model_dump_json(), _now()))

    def get_brief(self, rid: int) -> dict | None:
        rows = self._all("SELECT json FROM briefs WHERE review_id=?", (rid,))
        return json.loads(rows[0]["json"]) if rows else None

    def find_brief(self, key: str) -> dict | None:
        """The newest complete brief stored under a cache key, from any review."""
        for r in self._all("SELECT json FROM briefs WHERE cache_key=? ORDER BY created_at DESC", (key,)):
            got = json.loads(r["json"])
            if got.get("complete"):
                return got
        return None

    def kv_get(self, key: str) -> Any:
        rows = self._all("SELECT json FROM kv WHERE key=?", (key,))
        return json.loads(rows[0]["json"]) if rows else None

    def kv_put(self, key: str, obj: Any) -> None:
        self._exec("INSERT OR REPLACE INTO kv VALUES(?,?)", (key, _dump(obj)))

    def kv_delete_scope(self, scope: str) -> None:
        """Every entry kept for one workspace: its keys hold `:<scope>` as a whole segment (spec 2026-10-31 §5)."""
        self._exec("DELETE FROM kv WHERE key LIKE ? OR key LIKE ?", (f"%:{scope}", f"%:{scope}:%"))
