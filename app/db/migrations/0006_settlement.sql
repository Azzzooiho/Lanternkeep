-- Where a project stands in the drawing on the home page, and how the owner wants it to look.
ALTER TABLE projects ADD COLUMN place INTEGER;
ALTER TABLE projects ADD COLUMN building TEXT NOT NULL DEFAULT '';
ALTER TABLE projects ADD COLUMN colour TEXT NOT NULL DEFAULT '';
UPDATE projects SET place = (SELECT count(*) FROM projects q WHERE q.id < projects.id AND q.state != 'archived') WHERE state != 'archived';
