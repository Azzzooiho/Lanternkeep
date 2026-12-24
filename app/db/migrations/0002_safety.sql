-- Two-step login. The secret is encrypted; `totp_step` stops a code from being used twice.
ALTER TABLE users ADD COLUMN totp_sealed TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN totp_step INTEGER NOT NULL DEFAULT 0;
CREATE TABLE recovery_codes (user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, code_hash TEXT NOT NULL,
  PRIMARY KEY (user_id, code_hash)) WITHOUT ROWID;
-- The password was right, the code still has to come.
CREATE TABLE half_logins (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
  expires_at INTEGER NOT NULL) WITHOUT ROWID;
-- Who did what and when. Never holds passwords, codes, tokens or private links.
CREATE TABLE activity (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL,
  args TEXT NOT NULL DEFAULT '{}', address TEXT NOT NULL DEFAULT '');
