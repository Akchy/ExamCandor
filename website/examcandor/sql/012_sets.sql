-- One app can be two different things, such as reading Gmail and sending from Yahoo. A person can then make a separate flag of
-- some of its pictures: a set, with its own answer and note. In notes, the app of a set is "app/set id".
CREATE TABLE sets (
  id         text PRIMARY KEY,
  student_id text NOT NULL REFERENCES students ON DELETE CASCADE,
  app        text NOT NULL,
  name       text NOT NULL,
  user_id    text NOT NULL REFERENCES users,
  at         timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX ON sets (student_id);
-- Kept with every moment, like the answers. A moment that is found later is in no set, so it goes to the app's own flag.
CREATE TABLE set_moments (
  video_id text NOT NULL REFERENCES videos ON DELETE CASCADE,
  t        real NOT NULL,
  set_id   text NOT NULL REFERENCES sets ON DELETE CASCADE,
  PRIMARY KEY (video_id, t)
);
CREATE INDEX ON set_moments (set_id);
-- A note about one time that an app was seen. It is filed under the first moment of the picture.
CREATE TABLE picture_notes (
  video_id text NOT NULL REFERENCES videos ON DELETE CASCADE,
  t        real NOT NULL,
  app      text NOT NULL,   -- as in answers
  note     text NOT NULL,
  user_id  text NOT NULL REFERENCES users,
  at       timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (video_id, t)
);
