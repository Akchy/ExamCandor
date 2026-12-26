-- A removed person can no longer log in and is in the list of removed people. The row stays, so their exams and answers
-- still point to them, and nobody else can get the same username.
ALTER TABLE users ADD removed_at timestamptz;
ALTER TABLE users ADD removed_by text REFERENCES users;
ALTER TABLE users ADD CHECK (removed_at IS NULL OR NOT active);
