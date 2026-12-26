ALTER TABLE exams ADD blocked text;       -- names that are always a violation; filled in from the method's own list
ALTER TABLE exams ADD checking boolean NOT NULL DEFAULT false;  -- the professor has started it
ALTER TABLE exams ADD started_at timestamptz;

-- Each video is one job.
ALTER TABLE videos ADD state text NOT NULL DEFAULT 'new' CHECK (state IN ('new', 'running', 'done', 'failed'));
ALTER TABLE videos ADD tries int NOT NULL DEFAULT 0;
ALTER TABLE videos ADD claim text;            -- which try is working on it, so that a late answer is not saved
ALTER TABLE videos ADD beat_at timestamptz;   -- the worker keeps this fresh while it works
ALTER TABLE videos ADD error text;
ALTER TABLE videos ADD finished_at timestamptz;
ALTER TABLE videos ADD duration real;         -- seconds
ALTER TABLE videos ADD rules_key text;        -- the rules it was checked with

-- The moments the method flagged. Flags are made from these when they are shown: see flags.py.
CREATE TABLE moments (
  video_id    text NOT NULL REFERENCES videos ON DELETE CASCADE,
  t           real NOT NULL,   -- seconds into the video
  severity    text NOT NULL CHECK (severity IN ('violation', 'suspicious')),
  tag         text NOT NULL,
  rule        text NOT NULL,
  explanation text NOT NULL,
  evidence    jsonb NOT NULL,
  PRIMARY KEY (video_id, t)
);

CREATE TABLE worker (
  one      boolean PRIMARY KEY DEFAULT true CHECK (one),
  seen_at  timestamptz NOT NULL,
  model_ok boolean NOT NULL
);
