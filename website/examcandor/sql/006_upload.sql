-- uploading: the list of videos is known, and the files are arriving from the professor's browser.
ALTER TABLE exams DROP CONSTRAINT exams_files_check;
ALTER TABLE exams ADD CONSTRAINT exams_files_check
  CHECK (files IN ('none', 'uploading', 'moving', 'ready', 'clearing', 'deleting'));
