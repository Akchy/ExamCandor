CREATE TABLE users (
  id            text PRIMARY KEY,
  username      text NOT NULL UNIQUE CHECK (username = lower(username)),
  password_hash text NOT NULL,
  role          text NOT NULL CHECK (role IN ('professor', 'reviewer', 'admin')),
  active        boolean NOT NULL DEFAULT true,
  must_change   boolean NOT NULL DEFAULT true,  -- the admin made this password, so it must be replaced
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE sessions (
  token_hash text PRIMARY KEY,  -- the cookie itself is never stored
  user_id    text NOT NULL REFERENCES users ON DELETE CASCADE,
  expires_at timestamptz NOT NULL
);

CREATE TABLE login_failures (
  username text NOT NULL,
  at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON login_failures (username, at);

CREATE TABLE exams (
  id         text PRIMARY KEY,
  name       text NOT NULL,
  owner_id   text NOT NULL REFERENCES users,
  rules      text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE exam_reviewers (
  exam_id text NOT NULL REFERENCES exams ON DELETE CASCADE,
  user_id text NOT NULL REFERENCES users ON DELETE CASCADE,
  PRIMARY KEY (exam_id, user_id)
);

-- Who did what. It outlives the exam, so exam_id is not a reference.
CREATE TABLE log (
  id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at      timestamptz NOT NULL DEFAULT now(),
  user_id text,
  action  text NOT NULL,
  exam_id text,
  subject text
);
CREATE FUNCTION log_is_fixed() RETURNS trigger LANGUAGE plpgsql AS
  $$ BEGIN RAISE EXCEPTION 'the log cannot be changed'; END $$;
CREATE TRIGGER log_is_fixed BEFORE UPDATE OR DELETE OR TRUNCATE ON log
  FOR EACH STATEMENT EXECUTE FUNCTION log_is_fixed();
