-- A person's answer about a flag. It is filed under the flag's first moment, and follows that moment
-- if the flag changes. seen and tag: what the flag was like when it was answered.
CREATE TABLE answers (
  video_id text NOT NULL REFERENCES videos ON DELETE CASCADE,
  t        real NOT NULL,
  answer   text NOT NULL CHECK (answer IN ('', 'yes', 'no', 'noted')),  -- '': only a note
  note     text NOT NULL,
  seen     int NOT NULL,
  tag      text NOT NULL,
  user_id  text NOT NULL REFERENCES users,
  at       timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (video_id, t)
);
CREATE INDEX ON log (subject, user_id, at);
