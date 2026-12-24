-- When the power, the host or this machine was off. `before` lists the checks that were fine just before.
CREATE TABLE power_events (
  id INTEGER PRIMARY KEY, started_at INTEGER NOT NULL, ended_at INTEGER, back_at INTEGER,
  kind TEXT NOT NULL CHECK (kind IN ('cut', 'machine', 'restart', 'unsure')), source TEXT NOT NULL CHECK (source IN ('ups', 'estimate')),
  host_known INTEGER NOT NULL DEFAULT 0, before TEXT NOT NULL DEFAULT '[]');
CREATE INDEX power_events_started ON power_events (started_at);
