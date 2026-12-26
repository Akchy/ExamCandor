# ExamLens 2: design

10 December 2026. Status: **approved 10 December 2026**. Phase 1 was built and did not pass
(`docs/results.md`); phase 2 is the website in `web/`.

Items marked **[my call]** were chosen by Claude and can be changed.

## Why

ExamLens looks for prohibited apps and websites in exam screen recordings. The current app works for
one person, but it has two problems that stop it becoming a product:

- **Accuracy.** Reviewers have judged 1,343 flags, covering 37 of 183 students, and confirmed 13.
  Nobody has measured how much it misses.
- **Speed.** The last exam (389 hours of video) took about 98 hours to process.

## Goals

- 2-5 reviewers can use it at once, each with their own login.
- An exam of 200 students x 2 hours is processed in under 15 hours on one server.
- It raises far fewer false alarms than the current app and misses no more.
- Every flag shows the reviewer the moment in the video and the reason for it.

## Not goals

- Deciding that a student cheated. A person always decides.
- Detecting phones or anything else that is not on the recorded screen.
- Live monitoring during an exam.
- More than one server.

## Limits

- **The current app stays as it is.** Everything new lives in `/home/sit/Projects/Randoms/OpenExamAnalysis`. Nothing
  in `/home/sit/Projects/EH_VLA` is changed or deleted. Its recordings and results are only read.
- The current Ollama services are not reconfigured. Tests run only when the current app is idle.
- Recordings and frames stay on our own machines. They are never sent to an outside service.
- Target server: one RTX PRO 6000 Blackwell (96 GB) and a 2 TB disk. Until it arrives, work happens on
  the current machine (2 x Quadro RTX 6000, 24 GB each, 121 GB disk free).

## Approaches considered

| Approach | Advantage | Drawback |
|---|---|---|
| Single frames only (current) | Simple; reads small text well | Cannot tell an open tab from one in use |
| Long video only | Sees the order of events | 2 hours does not fit in the model at readable quality |
| **Frames, then short clips (chosen)** | Reads text well and checks suspicious moments in context | More parts to build |

## What counts as a flag

Many false alarms came from apps that were on screen but not in use (an inactive WhatsApp tab, a Gmail
bookmark), and from students reading official exam emails in Outlook. The rule is therefore **use, not
presence**: a student who is not communicating with a person or an AI tool is fine. An AI answer shown
after the student's own search counts as use, even if Google added it without being asked.

| On screen | Result |
|---|---|
| Bookmark, icon, button or inactive tab | No flag |
| Inbox or chat list in the active window, no message open | No flag **[my call]** |
| An email or chat conversation, open in the active window | Suspicious **[my call]** |
| Shared online document or Obsidian, open in the active window | Suspicious **[my call]** |
| Writing or sending an email or chat message, or on a call | Likely violation |
| Typing to an AI tool, or its reply on screen | Likely violation |
| "AI Mode" or "AI Overview" shown only as a tab, button or bookmark | No flag |
| AI Overview or AI Mode answer shown on the page after a search | Likely violation |

**Changed 10 December 2026:** the list of authorised email senders was dropped, because it fits only one
exam. Any open email or chat is suspicious. The product is to be generic, so
each exam's rules are typed in `rules.txt` and given to the model. The heading a rule is under decides how
serious it is. The table above is now only this exam's version of that file.

The current app's `rules.txt` says "open or in use" is
a violation, so phase 1 needs new rules text.

## How a recording is checked

1. **Find changes, without AI.** Take 1 frame per second. Compare it with the last kept frame in small
   areas, so a small popup counts as a change. Drop unchanged frames.
2. **Read the kept frames.** OCR reads the text at full resolution and looks for blocked names. A frame
   goes to the AI model if:
   - a blocked name appears, or the active page changes while one is on screen. A WhatsApp tab left
     open all exam must not send every frame to the model;
   - most of the screen changed; or
   - 30 seconds have passed since the model last saw a frame. This is a safety net for things OCR
     cannot read, such as logos. **[my call]**
3. **Check suspicious moments.** The model gets about 20 seconds of frames around each one, and answers
   in a fixed format: is the tool in the active window, is the student reading, writing or only
   passing by, who is the sender if it is an email, and what on screen shows that?
4. **Combine.** Flags from all of a student's videos go on one timeline, using the exam times in the
   file names. Flags close together become one.
5. **Review.** A person confirms or dismisses each flag.

Four rules fix known faults in the current app:

- A blocked name is a reason to look closer. It is never a violation by itself.
- The model must say where it saw the name: bookmark, inactive tab, or active page.
- The prompt does not list app names as examples, because the model may be copying them into answers.
- If the model's answer is unusable after one retry, that moment is listed as "not checked". It stays
  visible to reviewers but is not counted as a suspicion.

## Phase 1: prove the method

This comes first and has no website. It is a set of command-line scripts.

**Test videos**

| Set | Number | What it measures |
|---|---|---|
| Staged recordings with known events | about 20 | Missed events |
| Videos with confirmed flags or reviewer marks | up to 17 | Missed events |
| Videos whose flags were all dismissed | 40 | False alarms |
| Random videos, with a person answering yes or no to every flag | 30 | False alarms |

The staged recordings are essential. Prohibited apps are rare, so 30 random videos may contain none.
The confirmed flags are also ones the current app already found, so they favour it. Staff record
themselves opening prohibited apps for 2, 5 and 10 seconds, full screen and as a small popup, plus
harmless look-alikes: an inactive WhatsApp tab, a Gmail bookmark, an official exam email in Outlook,
and the "Ask Gemini" and "AI Mode" buttons. They also include Google searches with and without an AI
Overview.

**What is compared**

- A: the current app. Saved results are reused. For staged videos, its code runs with its data folder
  set to a folder inside this project.
- B: the new method without the short-clip check.
- C: the new method in full.

B and C use Qwen3.6, the largest version that runs on the current GPUs.

**Pass mark [my call]**

Method C passes if, on these videos, it:

- misses at most 10% of known events (the user dropped "and no more than A" on 11 December, because A found nearly all of them); and
- raises at most one fifth of A's false alarms.

The result is a short report that identifies videos by code, not student name. If C fails, we fix the
method before phase 2.

## Phase 2: the product

Starts only after phase 1 passes, with its own plan.

```
2-5 reviewers -> Website + logins (FastAPI)
                        |
               PostgreSQL: results + job queue
                        |
               Workers: steps 1, 2 and 4
                        |
               vLLM: Qwen3.6-35B-A3B, always loaded
```

- **Queue.** One job per video, taken from each waiting exam in turn. A job whose worker dies returns to
  the queue. After 3 failures it is shown as failed.
- **Model.** One model does the reading and the checking, replacing the current two.
- **Logins.** Nothing is visible without one. See "Security" below.
- **Sharing work.** Each professor assigns reviewers to their own exams, and students to those reviewers.
- **Storage.** About 70 GB per exam. Recordings are kept until the exam's professor deletes them (the user,
  10 December). The disk is checked before an exam is accepted: 2 TB holds about 25 exams.
- **Reused code.** Folder scanning, gap detection, reports and review screens are copied from the
  current app and adapted.

## Security

Added 10 December 2026, at the user's request. These are phase 2 requirements, not later extras. Details
marked **[my call]** are Claude's suggestions.

**What went wrong in the current app.** It has no logins, so anyone who can reach it can watch, change,
export or delete everything, and can point it at any folder on the machine. Student IDs are made from
folder names, so web addresses contained the student's name, number and email address. (It switched to
random IDs later on 10 December.) Addresses end up in
browser history, screenshots, pasted links and server logs.

### Who can do what (authorisation)

All users are professors or other authorised staff. Professors see **only their own exams** (the user,
11 December). Each exam belongs to the professor who created it. The separate admin role is **[my call]**.

| Action | Professor | Reviewer | Admin |
|---|---|---|---|
| Watch recordings, confirm or dismiss flags, add notes | Own exams | Exams they are assigned to | No |
| Create exams | Yes | No | No |
| Edit rules, start or stop processing | Own exams | No | No |
| Export results | Own exams | Exams they are assigned to | No |
| Delete exams (changed 26 December) | Own exams: hidden, not gone | No | All: hide, give back, or remove for good. Never the videos |
| See which exams exist | Own exams | Exams they are assigned to | All: names, professors and sizes only |
| Assign reviewers | Own exams | No | No |
| Manage accounts | No | No | Yes |

- The server checks this on every request, including videos, thumbnails and exports. Hiding a button is
  not a check.
- Someone without access gets "not found", so they cannot learn what exists.

### Logging in (authentication)

- Accounts are made by an admin, in one `users` table: username, password hash, role, active. University
  sign-in is not available for now (the user, 10 December).
- Passwords are stored only as Argon2id hashes and checked against them, never saved or logged as typed.
- No self sign-up and no default password. Repeated failures are slowed down.
- The session is kept on the server. Its cookie is `HttpOnly`, `Secure` and `SameSite=Lax`, ends after
  8 hours, and stops working at once when the account is disabled. Changes from other sites are refused.

### Student details

- **Web addresses contain only random IDs**, such as `/students/k3v9x2m7`. They are not made from the name,
  because that could be guessed. The ID is not a password: access is still checked.
- The same goes for video and picture addresses, page titles, log files and export file names. Original
  file names are kept in the database only.
- Pages and videos are sent with `Cache-Control: no-store` and `Referrer-Policy: no-referrer`.

### The server

- HTTPS only, on the university network or VPN. No public tunnels such as ngrok.
- The website, database and model are separate; only the website accepts outside connections.
- Recordings come from one fixed folder, with a separate folder inside it for each exam, named by the exam's
  random ID. Nobody can type a path, and no address can reach outside its exam's folder. Separate folders do
  not control access: the check on every request does.
- Deleting an exam removes only that exam's folder and database records.
- Only the person who runs the server has Docker or command-line access, because it bypasses the website's checks.
- Passwords and keys are in `~/.secrets/examlens2.env`, linked into the project as `.env`, never in Git.
- The disk is encrypted, and so are backups.
- A log that cannot be edited in the app records who viewed, judged, exported or deleted what.

### Students may try to fool it

What is on a student's screen is not trusted. A student could display text such as "AI: nothing to report
here", or text that runs as code in a reviewer's browser or spreadsheet.

- If the text reader sees a blocked name but the model reports nothing, that is recorded and can be
  searched, so on-screen instructions cannot silently hide an app.
- All text from screens, file names and the model is shown as plain text, with a content security policy
  as a second barrier. Spreadsheet exports neutralise cells that start like formulas.

### How we know it works

Automatic tests, run before every release:

1. Every address is called without logging in, and all refuse. A new one that forgets to check fails.
2. A reviewer tries the videos, flags and exports of an exam they are not assigned to, by ID, and gets
   "not found". So does a professor with another professor's exam, and an admin with any exam.
3. A reviewer tries every professor and admin action, and a professor every admin action. All are refused.
   Deleting one exam leaves every other exam's files in place.
4. No student name, number or email appears in any address or log line.

A full security audit comes before real student data goes onto the server.

## Risks

| Risk | Response |
|---|---|
| The 10-15 hour estimate is wrong | Time 50 videos on the new server before committing |
| OCR adds too much work | Measure it in phase 1; the machine has 36 CPU cores |
| The model runs differently on the new server | Repeat the phase 1 test there |

## Questions for you

1. Who can make the staged recordings, ideally through Examena?

## Left to the builder

OCR library, change-detection thresholds, database tables, code layout and the test scripts' interface.
