# ExamCandor: start here

Claude Code loads this file automatically. It holds the rules, the user's decisions and where things stand.

| To find | Read |
|---|---|
| **How everything runs now**: server, model, full run, review sites, cleaning up | `docs/server-setup.md` |
| Test results, speed, what was tried and dropped, what is not done yet | `docs/results.md` |
| The website and its plan | `website/README.md`, `docs/superpowers/plans/2026-12-16-phase2-website.md` |
| The approved design | `docs/superpowers/specs/2026-12-10-examlens2-design.md` |
| What each folder is | `README.md` |

Keep these up to date instead of adding new files: current state in `server-setup.md`, findings in `results.md`, and the
user's rules and decisions here.

## Where things stand (26 December 2026)

- **Phase 1 failed** (12 December): no version meets both accuracy limits. The user had its code deleted (26 December): `examlens2/`, `tests/`,
  `rules.txt` and the scripts that measured accuracy.
- **The product is called ExamCandor** (the user, 26 December), before that ExamLens 2 and OpenExamAnalysis. The logo is the owl. The user had the folders cleaned up the same day: `website/`, `checker/`, `recordings/`, `data/`,
  `docs/`. `README.md` lists the old names. The GPU server still has the old ones.
- **Phase 2 has started anyway (the user, 16 December).** The website is called ExamCandor and lives in `website/`.
  The first version `web/` and the review sites `full-site/` and `watch-site/` were deleted on 25 December (the user).
- **The method in use is `checker/`**, the old app's fixed copy, with `Qwen/Qwen3.6-35B-A3B-FP8` on vLLM and no clip check.
  It is **not** the new method from phase 1. Say which one is meant when talking to the user: they expected the full run
  to use the new method.
- **The full exam is checked** (17 December): 5,811 flags, and 4,542 in a copy without names seen only in a browser tab.
  On 19 December the user had the checking code changed: a name only in a tab no longer flags by itself (`docs/results.md`).
- **The admin's People page is built in `website/`** (25 December): details, one-time
  codes by email, and removal as "left" or "data deleted". Another professor can take over the exams of one who is removed. No mail
  server is set up yet, so the admin sees each code once and passes it on.
- **The professor's pages are built in `website/`** (25 December). The user's decisions: reviewers are found by name or email and never all listed, with "Recent" for those who reviewed for this
  professor before; decisions are Not decided, Violation or No action (not "Follow up"); no Print in the results.
- **The reviewer's pages are built in `website/`** (25 December). The user's decisions: a
  group can be divided with "Make a separate flag" (say it like that, not "split"), because one app can be two different violations; each time
  can have its own note; the recording can be made smaller by dragging. The professor uses the same screen, with names.
- **The review screen was made simpler** (the user, 26 December): the flags are numbered
  steps in one row above the recording ("All 17 flags" opens them when they do not fit), then the next student. The student list filters like
  ExamLens's "Student evidence" page: All, To review, Has incidents, and sorts A–Z, Most to review or Most incidents. No app menu and no student
  name at the top. The list can be made wider by dragging its edge, for long names. A flag a reviewer was not sure about is under the professor's "To review". Links from other pages can still show one app.
- **The pages of professor and reviewer say the same** (25 December): the word is
  "To review" (not "Left"), notes about left-out times are no evidence in the results, and a doubt says whose it is (`tests/test_same.py`).
- **Superiors can get a view-only page of the violations** (25 December). The user chose a
  secret link with an end date, without a login, and that the professor's existing notes are shown (no separate note). It is the only student
  data that opens without a login. Making the website reachable from other computers is not decided (rule 4).
- **The shared page shows the whole recordings** (the user, 26 December): in the
  layout of EH_VLA's view-only page, one card per violation and not grouped, small, with search and full screen. No old links existed.
- **Sharing works from Overview, Students and Results** (the user, 26 December): making a link, its
  details, a new link and stopping all happen in one layer, and the professor stays on the tab they were on. Not in Settings.
- **Recordings come from folders on the server** (25 December). The user's decisions: the
  admins copy each exam into one shared folder and choose its professors; the videos **stay there and are only read**, the database says
  which exam uses which folder; an exam can have several professors, who can all do the same. Browser upload stays, for small exams.
- **The admin has a log** (25 December): who did what, searchable and filterable. The user's
  decisions: the analysis appears only as started, stopped or complete, never what was found; students only as numbers, and no outcomes.
  Since 26 December it scrolls in its own box and loads 100 older entries at a time.
- **Deleting an exam** (the user, 26 December): a professor's delete hides it, and only an
  admin removes it for good or gives it back. An admin can also delete a current exam, when a professor asks. Admins see that exams exist, never what is in them. Both have 5 seconds to undo. **The video
  recordings are never deleted**, also uploaded ones: an admin deletes those by hand. "Delete the recordings" is gone.
- **A student with something confirmed is red** on the professor's Students page once their review is finished (26 December). The user chose that "No action" makes them green again.
- **The Results tab plays the recording** (the user, 26 December): students, recording and what
  was found side by side, with the decision below. The user chose this from three layouts, and that the recording is made bigger by dragging (no "Bigger" button).
- **The public first page is built in `website/`** (the user, 26 December): the owl in the "Midnight" colours, chosen from several mockups, with little text.
  The same day the user had it changed: on a phone the owl is large, then looks over the edge of the pictures; on a computer there is a bit more text.
  The user agreed that the measured time is shown in public. Since 27 December that part has two sliders,
  students and seconds, with approximate times from the 15.5-hour run, and does not say how many flags are still found. The address for "Ask for a demo" is one for now, and is set in
  `website/compose.override.yaml` (on this computer only, not in Git).
- **The first page has five additions** (the user, 30 December): a part "The recordings stay home"; the dial starts at a marked moment and its marks
  can be tapped on a phone; the demo email has three questions, and its address is shown with "Copy"; "Straight answers", which says openly that it
  can miss a moment, and has nothing about the server or the price (the user had that removed); and the header stays visible. On a slow device a still picture replaces the moving owl.
- **The admin's pages have a new design, built in `website/`** (the user, 30 December). The mockup is `website/mockups/admin-final.html`.
  An Overview comes first: what needs the admin, with a button for each, and the server (checking program, AI model, free space). An exam opens
  in a side panel with its professors, which can be changed also for uploaded exams, its log, and Delete at the bottom. Folders are in three
  groups: Needs you, Waiting for a professor, In use. On a phone each person is a block. The log has one Period choice with "Search all dates".
  A count is always a small badge, never in the same text as its heading or tab, also on the reviewer's page.
  On a phone everything is compact (the user): smaller text and spacing, so that more fits.
- **The professor's pages have a new design, built in `website/`** (the user, 30 December): exams in two groups, "Needs you" and "Going on without
  you"; the four stages side by side; one black button, the next step; one state in words for each student, and sorting; "Violation" and "No action" save
  with one click, look the same, and open the next undecided student; and the admin's compact phone view. The mockup is
  `website/mockups/professor-suggestions.html`.
- **The reviewer's pages have a new design, built in `website/`** (the user, 30 December): on a phone the three answers stay at the bottom; the player has one row
  of buttons; the next student opens by itself after the last answer; the student list has one number, the flags to review, or a dot when a student is done;
  and "Your reviews" begins with the exam that was begun. The professor's review screen is the same. The mockup is `website/mockups/reviewer-suggestions.html`.
- **The professor chooses how often the check looks** (the user, 27 December): one picture
  every 5 (the default), 10, 15 or 20 seconds, with an approximate time and how many flags would still be found. The times are
  for the exam's own recordings; comparing other numbers of students is behind a button. Do not use the word "suggested" there. Fixed once the check has begun.
- **Security audit of the website** (31 December): a quick, partial one. The user had the five confirmed findings fixed the same day, with tests. Still open for the
  final server: behind a proxy all visitors may count as one address (`BEHIND_PROXY=1` alone is not enough, also in Docker), and the recordings folder must be
  closed to other accounts (`chmod 700`). Not checked: importing or simulating results, database upgrades, and changing an exam's settings after flags exist.
  The user decided that the log itself keeps whose shared recording was watched, and only the developer can read that (`python -m examcandor log`); the admin's page does not say it.
  The report is outside Git, in `~/security-audit-skill/examcandor/run-1/`. Keep it private.
- **Git:** `main` follows `git@github.com:Akchy/ExamCandor.git`, which the user made on 26 December. The history starts there. **Claude keeps
  it up to date (the user, 25 December):** commit each finished, tested piece of work with a short message. Do not push it. Stage files by
  name and check them first: student data (`data/`, `recordings/`, `checker/data/`), videos and zips are ignored and must stay so.

## What this is

The user has a working app, ExamLens, in `/home/sit/Projects/EH_VLA` on their own machine. It checks exam screen recordings
for prohibited apps, for one user at a time. ExamCandor is its replacement: a product for 2-5 reviewers, on a planned server
with one RTX PRO 6000 (96 GB) and a 2 TB disk. The user expects about 200 students per exam, each with about 2 hours of
recording in 5-minute videos, checked in under 15 hours.

## Rules that must not be broken

1. **Never create, change or delete anything in `/home/sit/Projects/EH_VLA`.** The user asked for this
   directly. Reading is fine.
2. **Student data stays on the machine it is on.** Claude must not open recordings, frames or pictures of flags, because
   that sends them to an outside service. Scripts and local models may process them. Never print or share screen text, model
   answers, raw logs or student names, also not in reports, commits or web searches. **Recording paths contain names**, so
   never print them. Print codes, times and counts. Test with made-up data.
3. **The tool never decides that a student cheated.** A person does.
4. **Everything listens on `127.0.0.1` only.** Do not publish anything. Other accounts on the server can open `localhost`,
   so a site that shows recordings needs a key or a login.
5. **Do not run `cli testset`**, and do not change or delete `data/testset.json` or the answer files. The test set is frozen
   (15 December): reviews in EH_VLA changed since, and 13 videos in the "known" group have no confirmed moment there now.
   Wait until the user has said what that means.
6. **Never change `data/full-35b/`.** Work on a copy.
7. **Another Claude session may be working here too.** Look at `git status` and at what is running first. Do not stop model
   servers or edit files that it is using.
8. **On the user's own machine:** do not restart or reconfigure Ollama, and run models only when the current app is idle. An
   exam is being processed if `"running": true` is in any `EH_VLA/data/exams/*/progress.json`.
9. **When the user says the test is over,** remind them to delete the student data from the server. The list is in
   `docs/server-setup.md`.

## Mockup first (the user, 25 December)

**For every change to the website, make a small mockup first, and build the real thing only after the user has approved the design.**

- One HTML file in `website/mockups/` (on the user's computer only, not in Git), opened straight from the disk: no server, no database, nothing published.
- It uses the site's own `style.css`, made-up people and data, and can be clicked through.
- Change the mockup until the user says the design is final. Then build it in `website/`, with tests.

## What counts as cheating (from the user)

The rule is **use, not presence**. A student who is not communicating with a person or an AI is fine.

- **Fine:** an inactive WhatsApp tab; WhatsApp or Gmail in bookmarks; "AI Mode" or "AI Overview" seen only as a
  tab, button or bookmark.
- **Online documents and notes apps (the user, 11 December):** an open Google Doc is a violation, and Obsidian or
  Notion open on screen is flagged. A logo, or an app that is not open, is fine.
- **Pages on AI websites (the user, 12 December):** a page made by AI and opened on an AI website, such as a Claude
  artifact, is a violation. The same kind of page saved to the computer and opened from there is fine.
- **Open chat apps (the user, 12 December):** a chat app such as Telegram open in its own window, even unused, is
  suspicious, and the reviewer decides (V013). A tab in the background or a bookmark is still fine (V004).
- **How the user reviews (13 December):** once a student's violation is noted, the user dismisses later flags of
  the same issue, and sometimes dismisses with a note such as "he has not looked". Neither means the flag was wrong,
  so the scoring does not count those as the current app's false alarms (`data/not_false.csv`, built by `testset`).
- **Emails and Microsoft Word (13 December):** flagging them is right, even where this exam allows them (an email is not
  always from staff; Word may be prohibited in another exam), so the scoring never counts them as false alarms, even
  where the user answered no. `rules.txt` now makes a document open in Word a violation.
- **Text files (13 December):** the user never asked for plain text files or editors such as Notepad to be flagged;
  the notes-app rule was catching them. `rules.txt` now allows them. Not yet run.
- **Suspicious:** any open email or chat conversation, whoever it is from. Emails from staff with
  instructions are flagged too: the user confirmed it on 11 December, and the reviewer decides. The user dropped the list of
  authorised senders (10 December) because it fits only one exam.
- **Violation:** communicating with anyone; using an AI tool; a Google AI Overview or AI Mode answer
  shown on the page after the student's search.
- **Also fine (the user, 11 December):** CTFd, the site where students read questions and submit answers; any
  other website or tool on the system that is not for AI or talking to people (but see documents below); Copilot sitting unused in VS Code. Chatting with
  Copilot or using it is a violation.
- **Always allowed:** offline notes, PDFs, the internet in general, the VM, and Examena, the platform
  that records the exam. Its "sharing your screen" bar is expected.

The design's table has the full list. Rows marked **[my call]** were Claude's suggestions, which the
user approved as part of the design.

## Why the design is the way it is

| Finding | Detail |
|---|---|
| The current app's flags are mostly wrong | 1,343 reviewed, 13 confirmed, 37 of 183 students covered |
| Main cause (from the user) | It flags apps that are on screen but not in use |
| Second cause | 631 of the 1,330 dismissed flags were "unreadable": the model's answer was broken |
| Suspected, not proven | The prompt lists app names as examples and the model may copy them |
| The current app is slow | 389 hours of video took about 98 hours |
| The current app misses things | Reviewers marked 5 missed moments by hand. The real miss rate is unknown |

Decisions already made, so do not reopen them:

- **Frames, then short clips.** Long-video analysis was rejected: 2 hours does not fit in the model at a
  size where small text can be read. InternVideo3 was rejected for the same kind of reason.
- **Qwen3.6-35B-A3B on vLLM** for phase 2.
- **Staged recordings were planned, then dropped by the user (11 December).** Cheating is rare, so random videos alone cannot
  show what is missed, and the confirmed flags favour the app that found them.
- **Analysis uses at most 80% of the cores of whatever machine it runs on** (the user, 13 December): `checker/examreview/cpu.py`.
- **Security is required in phase 2**, not optional: see "Security" in the design.
- **Professors see only their own exams** (the user, 11 December), and each exam has its own folder.
- **This folder is the project's final home** (the user, 10 December). Its name becomes `ExamCandor` (26 December).
- The user wants saved data, JSON and the phase 2 database kept simple.

**The new method's `rules.txt`** (deleted with it; the user wants a generic product). The model gets the rules; the section "Names to look
for" goes only to the text reader. The rules themselves name Google Docs, Obsidian and Notion, because the user asked for those
apps; the model may then see them where they are not. When changing the wording, try it on videos outside the test set.
`checker/` has its own `rules.txt` and `blocklist.txt`.

## How the test videos are scored

- Misses are measured on the moments the reviewers confirmed or marked, except those in `data/not_in_video.csv`, whose notes
  are about something that cannot be seen in the video.
- The user answers yes or no to every flag in the 30 random videos (`data/checked.csv`), instead of watching them in full. So
  the random videos show false alarms, not what every tool misses.
- **Some dismissals are not false alarms:** see "How the user reviews" above. The user said it of the new tool too ("for you,
  don't consider that as false positive"), but `examlens2/score.py` applies `data/not_false.csv` only to the current app's
  flags. The new tool's two Notion flags in V036, a student whose Notion use was confirmed in other moments, still count
  against it.

## The user's own machine

- 2 x Quadro RTX 6000 (24 GB each), 36 CPU cores, 125 GB memory. The disk was 94% full. `ffmpeg` and `tesseract` are not
  installed; nothing needs them.
- Ollama: GPU 0 at `127.0.0.1:11434`, GPU 1 at `127.0.0.1:11435`. The 27B does not fit on GPU 1, which also drives the screen.
- The current app runs on port 8000. The exam to test on is `fa9f8e8f856a`.
- EH_VLA is shared through ngrok on purpose, with the user's professor only. The user said not to worry about it.
