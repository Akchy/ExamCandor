-- The professor decides "violation" or "no action". "Follow up" did not say what was decided, so such students are open again.
-- The notes stay.
ALTER TABLE decisions DROP CONSTRAINT decisions_decision_check;
UPDATE decisions SET decision = '' WHERE decision = 'follow_up';
ALTER TABLE decisions ADD CONSTRAINT decisions_decision_check CHECK (decision IN ('', 'violation', 'no_action'));
