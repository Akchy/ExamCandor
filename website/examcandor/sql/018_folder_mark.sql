-- Which folder was meant, not only its name: another folder can get the same name later. See recordings.mark.
-- Folders that waited before this have no mark, so an admin chooses their professors again.
ALTER TABLE folder_professors ADD mark text;
ALTER TABLE exams ADD source_mark text;
