-- One picture of the screen every this many seconds. The professor chooses it, and it is fixed once the check has begun. See exams.look_every.
ALTER TABLE exams ADD every smallint NOT NULL DEFAULT 5 CHECK (every IN (5, 10, 15, 20));
