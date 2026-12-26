-- Something a person saw that the tool did not flag.
CREATE TABLE marks (
  id       text PRIMARY KEY,
  video_id text NOT NULL REFERENCES videos ON DELETE CASCADE,
  t        real NOT NULL,
  severity text NOT NULL CHECK (severity IN ('violation', 'suspicious')),
  note     text NOT NULL,
  user_id  text NOT NULL REFERENCES users,
  at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON marks (video_id);
