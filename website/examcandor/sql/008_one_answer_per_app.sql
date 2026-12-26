-- A flag is now one student and one app, with a picture for each time it was seen. People answer the whole flag, and the
-- answer is kept with every moment in it, so that it survives if the grouping changes.
-- Nobody had answered anything under the old way, where each time had its own answer.
DROP TABLE answers;
CREATE TABLE answers (
  video_id text NOT NULL REFERENCES videos ON DELETE CASCADE,
  t        real NOT NULL,
  app      text NOT NULL,   -- if checking again finds another app here, the answer no longer counts
  answer   text NOT NULL CHECK (answer IN ('confirmed', 'dismissed', 'unsure')),
  user_id  text NOT NULL REFERENCES users,
  at       timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (video_id, t)
);
CREATE TABLE notes (
  student_id text NOT NULL REFERENCES students ON DELETE CASCADE,
  app        text NOT NULL,
  note       text NOT NULL,
  user_id    text NOT NULL REFERENCES users,
  at         timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (student_id, app)
);

-- What the professor decided about a student. The tool never fills this in.
CREATE TABLE decisions (
  student_id text PRIMARY KEY REFERENCES students ON DELETE CASCADE,
  decision   text NOT NULL CHECK (decision IN ('', 'follow_up', 'no_action')),
  note       text NOT NULL,
  user_id    text NOT NULL REFERENCES users,
  at         timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- What is allowed: {kind of app: allowed, suspicious or violation}. The rules and names are written from it.
-- NULL: the professor wrote the rules as text.
ALTER TABLE exams ADD choices jsonb;
ALTER TABLE exams ADD own_words text NOT NULL DEFAULT '';
