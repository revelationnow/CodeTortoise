-- The database that the version before findings were their creator's alone made: its tables, indexes and triggers, from sqlite_master.
CREATE TABLE reviews(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, created_by TEXT,
  created_at TEXT, status TEXT, risk TEXT, workspace_id INTEGER);
CREATE TABLE workspaces(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
  vcs TEXT NOT NULL, p4port TEXT, client TEXT, p4user TEXT NOT NULL, root TEXT NOT NULL UNIQUE,
  compile_commands TEXT NOT NULL, build_root TEXT, swarm_url TEXT, settings TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE review_cls(review_id INTEGER, cl INTEGER, status TEXT, user TEXT,
  description TEXT, swarm_json TEXT, PRIMARY KEY(review_id, cl));
CREATE TABLE stages(review_id INTEGER, name TEXT, status TEXT, message TEXT,
  started_at TEXT, finished_at TEXT, PRIMARY KEY(review_id, name));
CREATE TABLE blobs(review_id INTEGER, key TEXT, json TEXT, PRIMARY KEY(review_id, key));
CREATE TABLE findings(review_id INTEGER, id TEXT, severity TEXT, kind TEXT, title TEXT,
  json TEXT, state TEXT, PRIMARY KEY(review_id, id));
CREATE TABLE comments(id INTEGER PRIMARY KEY AUTOINCREMENT, review_id INTEGER, parent_id INTEGER,
  author TEXT, body TEXT, anchor_kind TEXT, anchor_json TEXT, resolved INTEGER DEFAULT 0,
  created_at TEXT, edited_at TEXT, ai_meta TEXT);
CREATE TABLE sessions(token_hash TEXT PRIMARY KEY, user TEXT, created_at TEXT, expires_at TEXT);
CREATE TABLE session_logins(token_hash TEXT, server TEXT, user TEXT, signed_in_at TEXT,
  PRIMARY KEY(token_hash, server));
CREATE TABLE swarm_posts(review_id INTEGER, cl INTEGER, kind TEXT, swarm_id TEXT, posted_at TEXT);
CREATE TABLE kv(key TEXT PRIMARY KEY, json TEXT);
CREATE TABLE llm_calls(id INTEGER PRIMARY KEY AUTOINCREMENT, review_id INTEGER, user TEXT, purpose TEXT,
  target TEXT, started_at TEXT, finished_at TEXT, prompt_tokens INTEGER, completion_tokens INTEGER, outcome TEXT,
  error TEXT, model TEXT);
CREATE INDEX ix_llm_calls_review ON llm_calls(review_id);
CREATE INDEX ix_llm_calls_user ON llm_calls(user, started_at);
CREATE TABLE llm_requests(id INTEGER PRIMARY KEY AUTOINCREMENT, call_id INTEGER NOT NULL,
  review_id INTEGER, seq INTEGER NOT NULL, sent_at TEXT NOT NULL, elapsed_ms INTEGER, url TEXT, model TEXT,
  status INTEGER, error TEXT, stop_reason TEXT, truncated INTEGER NOT NULL, repair INTEGER NOT NULL,
  max_output_tokens INTEGER, prompt_tokens INTEGER, completion_tokens INTEGER, request BLOB, response BLOB);
CREATE INDEX ix_llm_requests_call ON llm_requests(call_id);
CREATE INDEX ix_llm_requests_review ON llm_requests(review_id, sent_at);
CREATE TABLE llm_budget(review_id INTEGER, budget INTEGER, set_by TEXT, set_at TEXT);
CREATE TABLE llm_rounds(review_id INTEGER, rounds INTEGER, set_by TEXT, set_at TEXT);
CREATE TABLE briefs(review_id INTEGER PRIMARY KEY, cache_key TEXT, json TEXT, created_at TEXT);
CREATE INDEX ix_briefs_key ON briefs(cache_key);
CREATE TABLE check_marks(review_id INTEGER, key TEXT, user TEXT, at TEXT, source_line TEXT,
    PRIMARY KEY(review_id, key));
CREATE TABLE read_ticks(review_id INTEGER, user TEXT, kind TEXT, key TEXT, at TEXT,
    PRIMARY KEY(review_id, user, kind, key));
