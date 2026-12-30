-- What an objective was started with, kept until it is completed, so that one
-- that was interrupted can be continued. And what it has spent so far, in model
-- tokens and in billionths of a dollar.
ALTER TABLE workspaces ADD COLUMN request TEXT;
ALTER TABLE workspaces ADD COLUMN spent_tokens INTEGER NOT NULL DEFAULT 0;
ALTER TABLE workspaces ADD COLUMN spent_nanodollars INTEGER NOT NULL DEFAULT 0;
