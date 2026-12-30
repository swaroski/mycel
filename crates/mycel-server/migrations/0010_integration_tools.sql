-- The tools of a service the operator asked to keep, as a JSON list of
-- names and name prefixes. Empty keeps them all.
ALTER TABLE integrations ADD COLUMN only_tools TEXT NOT NULL DEFAULT '[]';
