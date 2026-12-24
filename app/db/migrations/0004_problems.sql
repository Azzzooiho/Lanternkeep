-- One incident per cause. `project_id` and the words belong to the check that most likely started it.
CREATE TABLE incidents (
  id INTEGER PRIMARY KEY, opened_at INTEGER NOT NULL, started_at INTEGER NOT NULL, ended_at INTEGER,
  level TEXT NOT NULL CHECK (level IN ('urgent', 'minor', 'off')), status TEXT NOT NULL,
  project_id INTEGER REFERENCES projects ON DELETE SET NULL, name TEXT NOT NULL, label TEXT NOT NULL, affects TEXT NOT NULL DEFAULT '',
  message TEXT NOT NULL, args TEXT NOT NULL DEFAULT '{}', flips INTEGER NOT NULL DEFAULT 0);
CREATE INDEX incidents_ended ON incidents (ended_at);
CREATE TABLE incident_checks (
  incident_id INTEGER NOT NULL REFERENCES incidents ON DELETE CASCADE, check_id INTEGER NOT NULL REFERENCES checks ON DELETE CASCADE,
  status TEXT NOT NULL, failed_at INTEGER NOT NULL, recovered_at INTEGER, PRIMARY KEY (incident_id, check_id)) WITHOUT ROWID;
CREATE INDEX incident_checks_check ON incident_checks (check_id);
CREATE TABLE incident_events (
  id INTEGER PRIMARY KEY, incident_id INTEGER NOT NULL REFERENCES incidents ON DELETE CASCADE, at INTEGER NOT NULL, kind TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '',
  args TEXT NOT NULL DEFAULT '{}', who TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '');
CREATE INDEX incident_events_incident ON incident_events (incident_id, id);

-- No project means everything.
CREATE TABLE maintenance (
  id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects ON DELETE CASCADE,
  started_at INTEGER NOT NULL, ends_at INTEGER NOT NULL, who TEXT NOT NULL);

-- Ways of sending alerts, with their addresses encrypted, and what still has to be sent. Written down before sending, so a
-- restart never repeats a message.
CREATE TABLE channels (
  name TEXT PRIMARY KEY, sealed TEXT NOT NULL, sent_at INTEGER, failing_since INTEGER, error TEXT NOT NULL DEFAULT '',
  tries INTEGER NOT NULL DEFAULT 0, next_at INTEGER NOT NULL DEFAULT 0);
CREATE TABLE messages (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('start', 'end', 'digest')),
  incident_id INTEGER REFERENCES incidents ON DELETE CASCADE, created_at INTEGER NOT NULL, due_at INTEGER NOT NULL, body TEXT NOT NULL DEFAULT '[]');
CREATE INDEX messages_incident ON messages (incident_id);
CREATE TABLE deliveries (
  message_id INTEGER NOT NULL REFERENCES messages ON DELETE CASCADE, channel TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'sending', 'sent', 'unsure', 'dropped')), at INTEGER,
  PRIMARY KEY (message_id, channel)) WITHOUT ROWID;
CREATE INDEX deliveries_state ON deliveries (state);

-- The owner's own choice per project: '' lets the check decide.
ALTER TABLE projects ADD COLUMN alerts TEXT NOT NULL DEFAULT '';
