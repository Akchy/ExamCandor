# ExamCandor: the website

It began as a copy of the first website, `web/`, with the improved design of 17 December 2026 (second page of
https://claude.ai/artifact/2heiMT2mcym6bo7sFTpTdY). `web/` was deleted on 25 December. The address is port 8400 and
the data is in `../data/`, the recordings in `../recordings/`. It also needs `../checker` (the checking method). Run everything from this folder.

## What it does

- **One answer per flag, and a flag is one student and one app.** It has a picture for every time the app was seen: moments of
  the same app at most 12.5 seconds apart (2.5 times the exam's interval) are one picture. Single pictures can be left out, which dismisses them. Every
  page then says "Seen 3 times, 1 left out", and the results do not show the notes of those pictures.
- **Separate flags and notes about one time.** One app can be two different things, such as reading Gmail and sending from Yahoo. "Make a
  separate flag" gives some of a flag's pictures their own flag, with a name, an answer and a note (`examcandor/sql/012_sets.sql`), and "Put it
  back" undoes it. If the two answers differ, the flag is asked again. New pictures found later always go to the app's own flag. Each picture can
  also have its own note. The results and the CSV show all of them.
- **The flags of a student** are one row above the recording, in the order they are answered. The student list sorts and filters, and the next
  student follows its order. After the last answer the next student opens by itself, and a line says how the last one ended, with "Look again". It
  stays if part of the recording was not checked, or if only an old answer was changed (`onward` in `static/review.js`). `?app=email` and `?show=unsure` in the address show only those flags, with "Show all" to leave that.
- **The review screen** plays the whole exam as one line, although it is many videos. The recording can be made smaller by dragging the bar
  under it. "What is allowed" (the key "?") shows the rules of the exam, also to reviewers. On a phone the three answers stay at the bottom of the screen. A reviewer has two pages: "Your reviews" and the review screen.
- **Confirm, Dismiss, or Not sure.** Not sure goes to the professor. The answer is kept with every moment of the flag, so old
  answers survive if the grouping changes. If checking again finds new pictures, the flag is asked again.
- **How often the check looks at the screen** (`exams.every`, `templates/every.html`): one picture every 5, 10, 15 or 20 seconds, chosen in the last
  step of a new exam and fixed once the check has begun. The times are for the exam's own recordings. A button opens a second
  slider that compares other numbers of students and changes nothing. The page also names the most thorough choice within 15 hours (`checking.LIMIT`). The numbers are in
  `checking.EVERY`, calculated and not measured: see "How often to look" in `docs/results.md`.
- **What is allowed is a choice per kind of app** (`examcandor/choices.py`). The rules for the AI model and the list of names that
  are always a violation are written from it. Flags of an allowed kind are hidden at once, and come back if that changes.
- **Colours on the Students page:** blue until the review of a student is finished, then red if anything is confirmed or marked by a person, or else
  green. "No action" makes it green again.
- **Results:** the students with confirmed flags, the recording, what was found, and the professor's own decision: not decided, violation or no action.
  Each app has a button for each confirmed time, which plays 5 seconds before it. The recording gets bigger by dragging the bar beside it: what was found
  then goes below it, and at the biggest size the list of students is hidden (`static/results.js`). It is only fetched, and logged as watched, when it is played.
  Reviewers never see it.
- **Sharing the violations with superiors** (`examcandor/share.py`): the professor makes a secret link for 7, 14 or 30 days. Whoever has it sees, without
  a login, only the students decided as a violation: names, what was confirmed and when with pictures, their whole recordings, and the professor's
  note (`static/shared.js`, in the layout of the old website's view-only page). A recording is only asked for when somebody plays it. The
  widths that somebody drags, and the theme, are kept in their browser. The
  page follows the decisions. A new link ends the old one; the link also ends with "Stop sharing", when the exam is deleted, or when the
  exam gets another professor. Only a hash of it is kept, so it is shown once. The link begins with the first address in `ORIGINS`: while that is
  `localhost`, it works only on this computer.
  The button is in the heading of Overview, Students and Results. Everything about the link happens in one box over that page (`templates/share.html`;
  `data-here` in `static/exam.js` sends its forms without leaving the page).
- **Choosing reviewers:** the professor never sees a list of everybody. They search by the beginning of a name or by a whole email address,
  and those who reviewed for them before are shown as "Recent". Students are shared equally, also when the recordings arrive later.
  A new reviewer gets a share of the students whose review has not begun; the students of one who is taken off go to the others.
- **A new exam has four steps** (name and recordings, what is allowed, reviewers, start). They can be filled in while the recordings upload,
  and the check can start by itself when the upload is finished. A new exam can copy the settings of an earlier one.
- **The admin's Overview** (`overview.py`, the first page): what needs an admin, with a button for each: a missing or unusable folder, one without a
  professor, an exam that none of its professors can open, a one-time code that was not used, a nearly full disk, or a checking program that is not
  running while videos wait. The menu shows how many on every page; for that it looks into the folders at most once a minute. Below it is the state of the server.
- **An exam's panel** (`templates/exam_about.html`, `/current/<code>`): the admin sees whose it is and how large, changes its professors (also of an uploaded
  exam), opens its log, or deletes it. The admin's own styles, with the compact phone view, are in `static/admin.css`.
- **People** (the admin's page): full name, email, username, role and department. A new person gets a one-time code by email
  (8 characters, 3 days) and uses it at `/welcome` to choose a password: at least 12 characters, with a capital and a small letter, a number
  and a symbol, and without the username. If no email can be sent, the admin sees the code once.
- **Wrong passwords** (`accounts.log_in`): after 5 wrong ones, each further try needs a wait of up to a minute. They count for a username and a network address
  together, so a stranger elsewhere blocks nobody, and a new code from the admin works at once. All addresses together have a higher limit (`EVERY_TRIES`).
- **Whoever loses access is out at once,** also with a request that is still arriving: the login is looked up again when the request is complete (`still_in` in
  `app.py`; an address that reads the body itself must call it), and every change to an account checks that the admin is still active (`accounts._acting`).
- **Removing people** needs the username typed, and a reason. *Left the institute:* the name stays with the work, in red with
  "(left)", and "Restore" undoes it. *Asked for their data to be deleted:* name, email, username and department are deleted for good, and
  the work stays under "Former reviewer 1". Another professor can take over the exams, and must if the data is deleted.
- **Folders on the server** (`examcandor/recordings.py`): the admins copy exams to the server and choose the professors of each. See "Adding an
  exam's recordings". Professors can also upload a small exam from the browser.
- **Deleted exams** (`deleted.py`, the admin's page Exams): a professor's delete, or an admin's for them, only hides the exam (`exams.deleted_at`). An admin sees names,
  professors and sizes of all exams, opens none, and gives a deleted one back or removes it for good. Both have 5 seconds to undo (`UNDO`).
  Then the database rows and small pictures go, never the videos: uploaded ones stay in `exams/<code>/`, listed under Deleted, until an admin
  deletes the folder by hand. A deleted exam keeps its folder on the server reserved until it is removed.
- **The admin's log** (`logbook.py`, page Log): who did what and when, with search and filters. Every action written with `db.log` needs its
  words in `logbook.WORDS` (a test checks it). Its `detail` must hold no names of people or students, because entries cannot be deleted.
  Students appear only as numbers; what was found, answered or decided is not shown. A recording watched with a shared link is shown without the
  student, because only a violation can be watched there. One page reads at most 20,000 entries (`logbook.MOST`). Actions of the same kind less than an hour apart are one line.
  **The full log is for the developer only,** on the server: `python -m examcandor log`, in Docker `docker compose exec -T web python -m examcandor log | less`. It
  has every entry with what was answered or decided and with the students' full names. The names are looked up when it is printed, so they are gone
  once an exam is removed for good; the codes and numbers stay. Do not copy its output anywhere else.
  It begins with the last 7 days, says so, and "Search all dates" leaves that (`logbook.PERIODS`).
  The page gets 100 lines at a time: `log.js` loads the next ones when the end comes near, and without it there is a "Show older" button.
- **Several professors for one exam** (`exam_professors`): all have the same rights. The results say who decided, and nobody overwrites
  another's decision without having seen it.
- The professor's list of exams has two groups, "Needs you" and "Going on without you", and says what each exam needs (`home.todos`).
- The professor's pages of an exam: Overview (the four stages, and what is waiting), Students, Results and Settings. Only one button at the top is
  black, the next step (`exam_head` in `parts.html`). In Students, each student has one state in words. In Results, "Violation" and "No action"
  save at once and open the next undecided student. "Take it back" undoes a decision.
- **On a phone**, all pages behind the login are compact (`static/compact.css`, the class `compact`). The review screen has its own rules in `review.css`, and the shared page has none.

## In Docker, without the AI model

**Once, before the first start:** the containers must run as the account that owns the data folders. They use 1000:1000 unless `website/.env`
(the same file as for emails) says otherwise. If `id -u` does not say 1000: `echo "EXAMCANDOR_USER=$(id -u):$(id -g)" >> .env`.
The account also needs access to Docker (the group `docker`, given by an administrator).

For a computer where nothing may be installed directly. The website and PostgreSQL run in containers. Not included: the AI model
and the program that checks videos, so "Start checking" only puts videos in the queue, unless you use the stand-in below. Everything else works.

```bash
docker compose up -d --build --wait                        # start, also after changing the code. Open http://localhost:8400
docker compose exec web python -m examcandor admin USERNAME  # once: make an admin, and show the first password
docker compose logs web                                    # its messages
docker compose down                                        # stop. The data stays
docker compose build test && docker compose run --rm test  # the tests
```

**Pretend to check videos.** To try the whole website without the AI model, start it with a stand-in (`examcandor/pretend.py`). It takes
4 to 12 seconds per video and makes up flags in about 40% of them. It never looks at the screen, and every flag says that it is made up.
**Never use it for an exam that counts:** its videos count as checked, also the ones without flags. Delete such exams before using the real model.

```bash
docker compose --profile pretend up -d --build --wait      # the website with the stand-in
docker compose --profile pretend stop pretend              # stop only the stand-in
```

It starts again by itself after a restart of the computer, until `docker compose down`. Only this computer can open it. The data
is in `../data/`: `db/` (PostgreSQL 17) and `files/` (what the website keeps). The admins copy exams to `../recordings/`
(make the folders before the first start: `mkdir -p ../data/db ../data/files ../recordings`). This is not the same layout
as without Docker, so do not use `autostart.sh` on the same data.

**Only in an emergency: delete a "Former ..." account completely.** The People page keeps such a row on purpose, because work can point to it.
Use this only for an account made by mistake that was never used. First remove it on the People page with "They asked for their data to be
deleted", then use its exact name from there:

```bash
docker compose exec db psql -U examcandor -c "DELETE FROM users u WHERE erased AND full_name = 'Former admin 1' AND NOT EXISTS (SELECT 1 FROM exam_reviewers WHERE user_id = u.id) AND NOT EXISTS (SELECT 1 FROM students WHERE reviewer_id = u.id)"
```

`DELETE 1` means that it is gone, and `DELETE 0` that nothing was deleted: the name is wrong, or the account has students or exams to review. An error
about a "foreign key" means that work points to it: leave it then. It cannot be undone. The admin's log keeps its entries, without the name.

## Emails

The website sends one-time codes through your institute's mail server. The settings go in a file outside the project, and `website/.env` is
only a link to it: `ln -s ~/.secrets/examcandor.env .env`. Then start the website again.

```
SMTP_HOST=mail.example.edu
SMTP_FROM=no-reply@example.edu
SMTP_USER=...
SMTP_PASSWORD=...
SMTP_PORT=587            # may be left out
SMTP_SECURITY=starttls   # may be left out. Or tls (often port 465), or none for a server that takes no password
```

The link in the email is the first address in `ORIGINS`. While that is `localhost`, it works only on this computer.

## The public first page

Visitors who are not logged in see it at `/`: `templates/front.html` with `static/front.css` and `static/front.js`. Everything on it is made up,
except the time a check takes: two sliders, students and seconds between two pictures, with the numbers from `checking.public` (`docs/results.md`). "Ask for a demo" opens an email to the address in `DEMO_EMAIL`, in the same `.env` as above.
Without that setting the page shows "Log in" instead. With Docker, `compose.override.yaml` can also hold it: Docker reads that file by itself, and it is not in Git.

```
DEMO_EMAIL=demo@example.edu
```

On a phone (up to 860 pixels wide) `perch()` in `front.js` places the owl, and `front.css` keeps the room for it above the two pictures.
The longer texts (`class="more"`) show only on wider screens.

The owl is drawn by the visitor's graphics chip. Where that is not possible or stays slow, `freeze()` in `front.js` shows `static/owl.webp` instead,
a picture of the same owl that only those visitors load. If the owl's look changes, make that picture again: 1000 x 1000, `s` 1/1.5, `o` and `m` 0.
Browsers may keep the public files in `static/`: fonts and the picture for 30 days (give a changed one a new name), code and styles after asking
whether they changed. Files in `static/` are sent compressed. Pages are never kept or compressed.

## Commands

**Start everything by itself.** The first time, stop a website that runs in a terminal with Ctrl+C.

```bash
cd ~/Projects/ExamCandor/website
./autostart.sh on                            # website, database and worker. Open http://localhost:8400
sudo loginctl enable-linger $USER            # once, by an administrator: keep running after logout and server restarts
```

**Every day**

```bash
systemctl --user status 'examcandor-*'        # what is running? (q closes it)
systemctl --user restart examcandor-web        # restart the website
systemctl --user restart examcandor-worker     # restart the checking; unfinished videos carry on
systemctl --user stop examcandor-model         # free the GPUs now. It starts again if videos are waiting
journalctl --user -u examcandor-worker -n 50   # last messages of the worker (or examcandor-web, -db, -model)
./autostart.sh on                            # repeat this after changing the code
./autostart.sh off                           # stop everything, and do not start it again
```

**Sometimes**

```bash
uv run python -m examcandor admin USERNAME     # make an admin, and show the first password once
uv run python -m examcandor import-run EXAM-ID ../data/full-35b    # bring in a full run made with checker/
uv run python -m examcandor pictures            # make all small pictures now. The worker does this for exams it checks
uv run pytest                                # the tests, with their own temporary database
```

**By hand, without automatic start.** Each of the first three needs its own terminal:

```bash
uv run python -m examcandor serve              # the website; it also starts the database
uv run python -m examcandor worker             # checks videos, 80 at a time (--at-once)
./models.sh                                  # the AI model on both GPUs. Not while checker/full_run.sh is running
uv run python -m examcandor stop-db            # the database keeps running after the website stops
```

The website can be reached only from this server.

## Where things are

Data is in `../data/`. Without Docker, PostgreSQL runs from `.postgres/` in this folder, unpacked from Ubuntu's packages (`apt-get download
postgresql-14 postgresql-client-14 libpq5`, then `dpkg -x`). An installed PostgreSQL is used instead if there is one,
and `DATABASE_URL` overrides both. The major version must stay the same, or the data must be moved over.
On the GPU server these programs are still in `web/.postgres`: move them here (`mv ../web/.postgres .`) before using this version there.

## Adding an exam's recordings

1. An admin copies the exam into the recordings folder, as one folder with one folder per student in it: `<exam>/<student>/*.mp4`.
   The admin's Recordings page shows that folder's address.
2. On the same page the admin chooses one or more professors. Nobody else sees the folder. The choice is for that folder itself, not for its name
   (`recordings.mark`): if another one is copied under the same name, the admin chooses again. This needs a disk that keeps when a folder was made:
   `stat -c %W <folder>` must not say 0. Check it once on a new server.
3. One of them makes a new exam and presses "Use this folder". All the chosen professors then have this exam, with the same rights.

**The videos stay where they are.** The website only reads them: `exams.source` is the folder, and `videos.original` the file in it. So a
folder in use must not be renamed or changed. A file with another size counts as missing. Deleting an exam on the website, also for good, leaves
the videos, and the names of the students in the folder names, so an admin must delete the folder too.

The recordings folder is `../recordings/`, or what `EXAMCANDOR_RECORDINGS` says (a full path, in `website/.env` or in front of
`./autostart.sh on`). Only the account that runs the website can open `../data/` and `../recordings/`. If the admins have accounts of their own, make a folder
for them elsewhere, before the website starts (or Docker makes it, and it belongs to root):

```bash
sudo groupadd exam-admins; sudo usermod -aG exam-admins ADMIN        # for each admin, who then logs in again
sudo install -d -m 2770 -o "$USER" -g exam-admins /srv/examcandor/recordings
```

The website must be able to read what they copy. If it cannot, the page says so.

## Checking videos

The AI model uses the same ports and GPUs as `checker/full_run.sh`, so only one of the two can check videos at a time.

The professor uploads the recordings and presses Start. With automatic start on, the rest happens by itself. The AI model
fills both GPUs, so the worker turns it on when videos are waiting and off after 10 minutes without work. It does not start
while another program is using a GPU, and the professor sees "Waiting for the AI model" until then.

The website, worker and model can be stopped and started again: unfinished videos go back to the queue and carry on from the last frame.
A video that fails 3 times is shown as failed. The method is behind `examcandor/method.py`, and only that file knows `checker/`.

To bring in the results of a full run instead of checking again (repeat it to fetch what has been finished since):

```bash
uv run python -m examcandor import-run EXAM-ID ../data/full-35b     # the ID is the last part of the exam page's address
```
