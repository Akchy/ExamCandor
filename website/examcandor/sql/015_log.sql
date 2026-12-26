-- More about each entry, such as {"folder": "...", "videos": 4392}: never a person's or a student's name, because entries cannot be deleted.
ALTER TABLE log ADD detail jsonb NOT NULL DEFAULT '{}';
CREATE INDEX ON log (at, id);
CREATE INDEX ON log (exam_id, action);
