-- An exam can have several professors, who may all do the same.
CREATE TABLE exam_professors (
  exam_id text NOT NULL REFERENCES exams ON DELETE CASCADE,
  user_id text NOT NULL REFERENCES users,
  PRIMARY KEY (exam_id, user_id)
);
INSERT INTO exam_professors SELECT id, owner_id FROM exams;
ALTER TABLE exams DROP COLUMN owner_id;

-- The folders that an admin copies to the server stay where they are, and are only read. source: the folder this exam uses, by its
-- name. The file of a video is then <the recordings folder>/<source>/<videos.original>. NULL: the videos came from a browser.
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM exams WHERE files = 'moving') THEN
    RAISE EXCEPTION 'Recordings are half moved. Start the version before this one once, so that it finishes, and then update.';
  END IF;
END $$;
UPDATE exams SET source = NULL;
ALTER TABLE exams ADD CONSTRAINT one_exam_for_each_folder UNIQUE (source);
ALTER TABLE exams DROP CONSTRAINT exams_files_check;
ALTER TABLE exams ADD CONSTRAINT exams_files_check CHECK (files IN ('none', 'uploading', 'ready', 'clearing', 'deleting'));

-- Who may use a folder that no exam uses yet. When an exam uses it, they become the professors of that exam.
CREATE TABLE folder_professors (
  folder  text NOT NULL,
  user_id text NOT NULL REFERENCES users,
  PRIMARY KEY (folder, user_id)
);
