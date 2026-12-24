CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
  created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL);
CREATE TABLE login_attempts (address TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX login_attempts_at ON login_attempts (at);
CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);

-- What is watched. A copy of the project files, which are the truth.
CREATE TABLE projects (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL UNIQUE, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  link TEXT NOT NULL DEFAULT '', grp TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL CHECK (state IN ('active', 'paused', 'archived')),
  file_hash TEXT NOT NULL, problem TEXT NOT NULL DEFAULT '', added_at INTEGER NOT NULL);
CREATE TABLE checks (
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects ON DELETE CASCADE,
  key TEXT NOT NULL, type TEXT NOT NULL, label TEXT NOT NULL, affects TEXT NOT NULL DEFAULT '',
  every INTEGER NOT NULL, config TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0,
  gone_at INTEGER, UNIQUE (project_id, key));
-- A project file can name any address, but nothing is contacted before the owner agreed to it.
CREATE TABLE approved_addresses (
  project_id INTEGER NOT NULL REFERENCES projects ON DELETE CASCADE, host TEXT NOT NULL, port INTEGER NOT NULL,
  approved_at INTEGER NOT NULL, PRIMARY KEY (project_id, host, port)) WITHOUT ROWID;
CREATE TABLE push_links (
  check_id INTEGER PRIMARY KEY REFERENCES checks ON DELETE CASCADE, token_hash TEXT NOT NULL UNIQUE,
  created_at INTEGER NOT NULL, last_at INTEGER, last_status TEXT);

-- What happened. `streak` counts results in a row that disagree with `status`.
CREATE TABLE check_state (
  check_id INTEGER PRIMARY KEY REFERENCES checks ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'unknown', since INTEGER NOT NULL, last_run INTEGER, last_good INTEGER,
  message TEXT NOT NULL DEFAULT '', args TEXT NOT NULL DEFAULT '{}', detail TEXT NOT NULL DEFAULT '',
  streak INTEGER NOT NULL DEFAULT 0);
CREATE TABLE status_changes (
  id INTEGER PRIMARY KEY, check_id INTEGER NOT NULL REFERENCES checks ON DELETE CASCADE,
  at INTEGER NOT NULL, status TEXT NOT NULL, message TEXT NOT NULL DEFAULT '', args TEXT NOT NULL DEFAULT '{}');
CREATE INDEX status_changes_check ON status_changes (check_id, at);
-- Times when nobody was watching. They count as unknown, never as up or down.
CREATE TABLE own_gaps (id INTEGER PRIMARY KEY, started_at INTEGER NOT NULL, ended_at INTEGER NOT NULL, cause TEXT NOT NULL);

CREATE TABLE series (
  id INTEGER PRIMARY KEY, check_id INTEGER NOT NULL REFERENCES checks ON DELETE CASCADE,
  key TEXT NOT NULL, unit TEXT NOT NULL DEFAULT '', UNIQUE (check_id, key));
CREATE TABLE points (series_id INTEGER NOT NULL REFERENCES series ON DELETE CASCADE, at INTEGER NOT NULL, value REAL NOT NULL,
  PRIMARY KEY (series_id, at)) WITHOUT ROWID;
CREATE TABLE points_hour (series_id INTEGER NOT NULL REFERENCES series ON DELETE CASCADE, at INTEGER NOT NULL,
  n INTEGER NOT NULL, low REAL NOT NULL, high REAL NOT NULL, total REAL NOT NULL, PRIMARY KEY (series_id, at)) WITHOUT ROWID;
CREATE TABLE points_day (series_id INTEGER NOT NULL REFERENCES series ON DELETE CASCADE, at INTEGER NOT NULL,
  n INTEGER NOT NULL, low REAL NOT NULL, high REAL NOT NULL, total REAL NOT NULL, PRIMARY KEY (series_id, at)) WITHOUT ROWID;
