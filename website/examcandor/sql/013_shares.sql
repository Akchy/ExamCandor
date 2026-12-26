-- The secret link to an exam's violations, for people without a login. One for each exam; only a hash of the link's secret is kept.
CREATE TABLE shares (
  exam_id    text PRIMARY KEY REFERENCES exams ON DELETE CASCADE,
  token_hash text NOT NULL UNIQUE,
  user_id    text NOT NULL REFERENCES users,   -- it works only while this is the exam's professor
  until      timestamptz NOT NULL,
  opened     int NOT NULL DEFAULT 0,
  opened_at  timestamptz
);
