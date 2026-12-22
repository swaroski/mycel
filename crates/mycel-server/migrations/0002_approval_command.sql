-- The exact command a person is asked to approve. NULL on approvals
-- requested before the command was recorded.
ALTER TABLE approvals ADD COLUMN command TEXT;
