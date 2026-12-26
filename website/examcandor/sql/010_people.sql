-- Who people are, and one-time codes that are sent by email. Accounts from before have only a username.
ALTER TABLE users ADD full_name text NOT NULL DEFAULT '';
ALTER TABLE users ADD email text UNIQUE CHECK (email = lower(email));
ALTER TABLE users ADD department text NOT NULL DEFAULT '';
ALTER TABLE users ADD created_by text REFERENCES users;
ALTER TABLE users ADD last_login timestamptz;
ALTER TABLE users ADD code_expires timestamptz;  -- the first password is a code that works until then. NULL: no limit
UPDATE users u SET last_login = (SELECT max(at) FROM log WHERE user_id = u.id AND action = 'login'),
  created_by = (SELECT b.id FROM log l JOIN users b ON b.id = l.user_id WHERE l.subject = u.id AND l.action = 'account created' LIMIT 1);

-- Somebody who left keeps their name (removed_at). If they asked for their data to be deleted, the row stays, because their
-- work points to it, but nothing in it says who they were: full_name is then "Former reviewer 1".
ALTER TABLE users ADD erased boolean NOT NULL DEFAULT false;
ALTER TABLE users ADD CHECK (NOT erased OR removed_at IS NOT NULL AND email IS NULL AND department = '');
-- The name as every page shows it
ALTER TABLE users ADD shown text GENERATED ALWAYS AS (CASE WHEN full_name <> '' THEN full_name ELSE username END
  || CASE WHEN removed_at IS NOT NULL AND NOT erased THEN ' (left)' ELSE '' END) STORED;

-- An exam can go to another professor when its own leaves.
ALTER TABLE exams ADD created_by text REFERENCES users;
UPDATE exams SET created_by = owner_id;
