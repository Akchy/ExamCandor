-- An exam that a professor deletes stays, hidden, until an admin removes it for good. See deleted.py.
ALTER TABLE exams ADD deleted_at timestamptz;
ALTER TABLE exams ADD deleted_by text REFERENCES users;
ALTER TABLE exams ADD removing_at timestamptz;  -- an admin removed it for good at this moment. It really goes a few seconds later
ALTER TABLE exams ADD CONSTRAINT deleted_before_removed CHECK (removing_at IS NULL OR deleted_at IS NOT NULL);
-- "deleting" was an exam whose files were half gone when the website stopped. Its removal goes on.
UPDATE exams SET files = 'ready', deleted_at = now(), removing_at = now() WHERE files = 'deleting';
ALTER TABLE exams DROP CONSTRAINT exams_files_check;
ALTER TABLE exams ADD CONSTRAINT exams_files_check CHECK (files IN ('none', 'uploading', 'ready', 'clearing'));
