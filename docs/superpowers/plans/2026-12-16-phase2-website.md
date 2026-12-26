# Phase 2: the OpenExamAnalysis website

16 December 2026. The design is `../specs/2026-12-10-examlens2-design.md`; its "Security" section is required.

## Decided by the user, 16 December 2026

- **Start, although phase 1 did not pass.** The product is called **OpenExamAnalysis**.
- **Method:** the one used in the full run: `vla/` with `Qwen/Qwen3.6-35B-A3B-FP8`, no clip check. On the test videos it
  missed 5 of 50 moments with 49 false alarms (limits 5 and 19). It must stay replaceable.
- **Recordings:** first copied by the server's operator into an incoming folder, later uploaded in the browser as well.
- **Database:** PostgreSQL. **Access:** university network or VPN, over HTTPS. Until the user approves opening it, the
  site listens on `127.0.0.1` only.

## How it is built

- Everything is in `web/`, with its own Python environment. **Never run `uv sync` in the project folder while a full run is
  going: the run uses that `.venv`.**
- FastAPI, pages made on the server, and JavaScript only where a page needs it (the review screen). Plain SQL in numbered
  files, `web/openexam/sql/`.
- A page needs a login unless it is on a short public list, so forgetting the check cannot expose a page.
- Data goes in `data/openexam/`: `db/`, `incoming/`, and `exams/<random id>/`.
- The worker is a separate program, so restarting the website does not stop an exam.

## Steps

Each ends with something that works and its tests.

1. **Accounts and exams. Built 16 December 2026.** Logins, roles, admin page, exams, rules text, assigning reviewers, the log.
2. **Recordings in. Built 16 December 2026.** The operator copies an exam to `incoming/<professor's username>/<exam>/`,
   with one folder per student. The professor picks it, and the videos are moved to `exams/<exam id>/<video id>.mp4`;
   their own names stay only in the database. Students are shared among reviewers. Reviewers see only their own students,
   as numbers without names (the user agreed to "only their own"; hiding names was Claude's choice).
3. **Processing. Built 16 December 2026.** Each video is a job (`videos.state`), exams take turns, 3 tries. The results of
   a full run can be imported; on the 1,619 videos finished by then, the flags were the same as in the run's own reports.
   Each exam also has its own list of names that are always a violation, because that list overrules the rules.
   **Tried with the real model, 17 December 2026:** 12 recordings uploaded over HTTP into a separate test exam, three times.
   All were checked, none failed. About 14 to 17 of the full run's 22 flagged moments came back at exactly the same second,
   17 to 19 within 12.5 s. Two checks by the website agree with each other about as much (17 to 19 of 28), so the model itself
   varies from run to run. One check is not the last word on a student.
   **Starts by itself (the user, 17 December 2026):** `web/autostart.sh`. The model is only on while there is work.
4. **Review. Built 16 December 2026.** `/exams/<id>/review`, from `full-site/`: video beside the flags, yes / no / already
   noted, notes, many at once, undo, CSV. Each answer has its author, and nobody overwrites an answer they have not seen.
   A flag is asked again if it grew after a no, changed type, or joined one answered differently. Answers given in
   `full-site/` are not brought over. People can also mark a moment that the tool missed. A mark shows whether the tool
   flags it by now, so checking again with new rules tells how many of the known misses are caught.
5. **Upload in the browser. Built 16 December 2026.** The professor chooses the exam's folder (no zip files). The list of
   videos is sent first, then each file in pieces of 16 MB, 3 at a time. It carries on after a lost connection, a restart
   or a closed browser, from the size of the `.part` file. File names from the browser are never used as paths.
   Step 6 must let requests of 16 MB through the HTTPS server in front.
   **Look, redesigned 16 December 2026.** The user approved a design made from ExamLens (colours, evidence layout) and the
   Claude and ChatGPT dashboards (quiet menu, one next step): https://claude.ai/artifact/2heiMT2mcym6bo7sFTpTdY. Light, dark or
   automatic theme. The menu and the student list close to make room for the video. Small pictures of flags are made from
   the video when first seen and kept in `exams/<id>/pictures/`. The font is served from `static/`.
   **New version, 17 December 2026 (the user): `web2/`.** Built beside `web/`, which the user had deleted on 25 December (it is in Git).
   One answer per student and app instead of one per moment: the full run's 5,811 flags become 1,303. See `web2/README.md`.
   Not yet tried with the real model; `openexam/method.py` and the queue are the same as in `web/`.
6. **Opening it up.** HTTPS, service start-up, encrypted backups, speed test with several users, full security check.
   **No real student data before this check**, except on this server with the site closed to others.

Not in any step: deciding that a student cheated. A person does that.

## Needed from the user

- Before step 6: the server's name on the university network, a certificate, and whether the disk is encrypted.
- Whether this temporary server is also the final one. If not, steps 1-5 move over unchanged.

## Security check, 16 December 2026

Done by Claude on a throwaway copy with made-up data; not by an outside expert. Libraries: no known weaknesses (`pip-audit`).
`web/tests/test_security.py` repeats the attacks, and fails if a new address forgets to check whose exam it is.

**Found and fixed:** very large requests without a login; login floods slowing everyone; wrong passwords by a stranger locking
somebody out (known browsers now have their own limit); unlimited guesses of the old password in a stolen session; odd
characters ending in an error page without the security headers; error messages that could print a name; text files dressed up
as videos opening other files of the same exam; frames sent to another account's program if it listened on the model's port;
opening a student was not logged. The temporary review site was stopped.

**Open, before anyone else uses the site:**

1. The disk and the swap file are not encrypted. The design requires it.
2. The site runs as the user's own account, which may use `sudo`. It needs an account of its own, with nothing else in it.
3. HTTPS and the firewall. The server in front must be the only thing other computers can reach.
4. Backups, encrypted.
5. Seven people have accounts on this server. They cannot read the data, but they can use the model's ports, and an
   administrator among them can read everything.
6. The design asks for a record when a name is on the screen but the model reports nothing. This method has no separate
   text reader, so a student's on-screen text that misleads the model is not noticed.
7. An admin can reset a professor's password and log in as them. The log shows it.
8. Passwords only, no second factor.

## Second check: Cloudflare's security-audit skill, 16 December 2026

Run by 25 Sonnet agents that could only read a clean copy of the code, plus one that reviewed the fixes. 17 findings: none
critical or high, 3 medium, 14 low. Libraries: 53 versions, no known weaknesses. Reports: `~/security-audit/openexam-run-1/`
(private: they describe weaknesses). Not run: the skill's optional pass over session states.

- Fixed, with tests: 14 of them. The "encoded ?" findings could not be reproduced, and the code no longer depends on it. Disguised
  text files did not work as an attack either; the check is stricter all the same.
- Not tested for real: the model's key (`models.sh`, `data/openexam/model.key`) until the model runs for the website, and the
  `__Host-` cookie names until there is HTTPS.

**For step 6:** put the HTTPS server in front on a Unix socket, not a port, so that other accounts cannot pretend to be it. It must
overwrite `X-Forwarded-For`, and the website must run with `BEHIND_PROXY=1`. Otherwise everybody shares one address, and one
person's wrong passwords block new browsers for all.

