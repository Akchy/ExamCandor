-- A browser in which this person has logged in before. Wrong passwords typed elsewhere do not make it wait.
-- It is no login: it only decides whose wrong tries count.
CREATE TABLE devices (
  token_hash text PRIMARY KEY,
  user_id    text NOT NULL REFERENCES users ON DELETE CASCADE,
  expires_at timestamptz NOT NULL
);
