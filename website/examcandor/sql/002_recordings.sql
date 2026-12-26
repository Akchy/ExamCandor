-- none: no recordings yet. moving, clearing and deleting are half-done file work, finished at the next start.
ALTER TABLE exams ADD files text NOT NULL DEFAULT 'none'
  CHECK (files IN ('none', 'moving', 'ready', 'clearing', 'deleting'));
ALTER TABLE exams ADD source text;  -- the folder in the owner's incoming folder that is being moved

CREATE TABLE students (
  id          text PRIMARY KEY,
  exam_id     text NOT NULL REFERENCES exams ON DELETE CASCADE,
  number      int NOT NULL,
  name        text NOT NULL,
  reviewer_id text REFERENCES users ON DELETE SET NULL,
  UNIQUE (exam_id, number)
);

-- The file is exams/<exam id>/<video id><suffix>, so no path shows a name. Its own name is only here.
CREATE TABLE videos (
  id         text PRIMARY KEY,
  student_id text NOT NULL REFERENCES students ON DELETE CASCADE,
  position   int NOT NULL,
  original   text NOT NULL,
  suffix     text NOT NULL,
  bytes      bigint NOT NULL,
  UNIQUE (student_id, position)
);
