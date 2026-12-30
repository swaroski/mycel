-- An objective and a note can belong to a project. A note with no project
-- is for every objective.
ALTER TABLE workspaces ADD COLUMN project TEXT;
ALTER TABLE knowledge ADD COLUMN project TEXT;
