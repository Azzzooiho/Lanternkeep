-- Projects that describe themselves. What a project reports becomes ordinary checks below the check that reads it, so
-- status, history and (later) alerts treat them alike. Their key is "<parent key>/<id the project chose>".
ALTER TABLE checks ADD COLUMN parent_id INTEGER REFERENCES checks ON DELETE CASCADE;
CREATE INDEX checks_parent ON checks (parent_id);
CREATE TABLE reports (
  check_id INTEGER PRIMARY KEY REFERENCES checks ON DELETE CASCADE, at INTEGER NOT NULL,
  version TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
  links TEXT NOT NULL DEFAULT '[]', building TEXT NOT NULL DEFAULT '', colour TEXT NOT NULL DEFAULT '');
CREATE TABLE metrics (
  check_id INTEGER NOT NULL REFERENCES checks ON DELETE CASCADE, key TEXT NOT NULL, label TEXT NOT NULL, unit TEXT NOT NULL,
  value REAL NOT NULL, high REAL, position INTEGER NOT NULL, PRIMARY KEY (check_id, key)) WITHOUT ROWID;
CREATE TABLE project_changes (
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects ON DELETE CASCADE,
  at INTEGER NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL);
CREATE INDEX project_changes_project ON project_changes (project_id, at);
-- Encrypted, and tied to one address, so a token never travels to another machine.
CREATE TABLE tokens (check_id INTEGER PRIMARY KEY REFERENCES checks ON DELETE CASCADE, sealed TEXT NOT NULL);

-- `needs` is a slug: files may name a project that doesn't exist yet.
CREATE TABLE dependencies (project_id INTEGER NOT NULL REFERENCES projects ON DELETE CASCADE, needs TEXT NOT NULL,
  PRIMARY KEY (project_id, needs)) WITHOUT ROWID;
ALTER TABLE projects ADD COLUMN position INTEGER NOT NULL DEFAULT 0;
-- What a project file said before each change in the browser.
CREATE TABLE file_history (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, at INTEGER NOT NULL, who TEXT NOT NULL, before BLOB NOT NULL);
CREATE INDEX file_history_slug ON file_history (slug, id);
