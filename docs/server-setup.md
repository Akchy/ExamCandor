# The current setup

As of 17 December 2026, on the temporary GPU server. Run everything from the project folder unless it says otherwise.

**On the user's own machine (25 December 2026):** only the newer website, `website/`, runs there, in Docker and without the AI model,
at `http://localhost:8400`. See "In Docker" in `website/README.md`. The rest of this page is about the GPU server, which has its own copy of
the project. There, `web/`, `full-site/` and `watch-site/` still exist; here they were deleted on 25 December (see `README.md`).

**The GPU server still has the old folder names** (`vla/`, no `website/`), so read `vla/` there where this page says `checker/`. Before bringing
this version there:

1. Copy the project beside the old one, in a new folder `ExamCandor/`. Do not rename folders in the old one: finished runs contain their paths.
2. **Do not use the old `recordings/` as the recordings folder of the website.** It has students directly in it, and the website would take
   each student for an exam. It needs one folder for the exam in between: `recordings/<exam>/<student>/`.
3. Move PostgreSQL's programs: `mv OLD/web/.postgres ExamCandor/website/`. A database made by the old `web/` has the user `openexam`, not
   `examcandor`, so it does not open as it is.

## The server

- 2 x RTX A6000 (48 GB each). GPU 0 also drives the screen. 64 CPU threads, 251 GB memory, about 930 GB of disk free.
- The analysis uses at most 80% of the CPU threads.
- Docker is not available to this account, so everything is installed directly.
- Other people have accounts here. `data/` and `recordings/` are closed to them, but they can open anything that listens on
  `localhost`. **`record.zip`, a copy of all the recordings, can still be read by them** (17 December). Close it with
  `chmod 600 record.zip`.

| What | Where |
|---|---|
| Project's Python environment | `.venv`, Python **3.12**: `uv sync --python 3.12`. Newer versions do not work |
| vLLM 0.35.0 | `~/.venvs/vllm`, separate from the project |
| Model | `Qwen/Qwen3.6-35B-A3B-FP8`, 37.5 GB, in `~/.cache/huggingface`. It both looks and judges |
| Recordings | `recordings/`: 183 students, 4,795 videos, 388.8 hours, 70.6 GB |

| Port | What |
|---|---|
| 8000 | Model on GPU 1 |
| 8001 | Model on GPU 0 |
| 8200 | Temporary review site, `full-site/` |
| 8300 | The website, `web/` |

All listen on `127.0.0.1` only. The full run and the website's `web/models.sh` use the same model ports, so run one or the
other.

## How a video is checked now

This is `checker/`, the old app's fixed copy, **not** the new method from phase 1 (deleted, in Git at `10701a1`):

1. One picture every 5 seconds, 1280 pixels wide. Pictures that barely changed are skipped.
2. The model describes what is open on the screen.
3. A listed name (`checker/blocklist.txt`) in a window title, tab or web address is a violation straight away. Clearly clean
   pictures pass. The model judges the rest against `checker/rules.txt`.
4. Flagged pictures close together become one flag.

There is no clip check. If the model's judgement cannot be read, it is asked up to 3 times with more room for the answer, and
then the moment is marked "unreadable" for a person to look at (added 15 December).

**Known problem:** step 3 also flags a name in a background tab, which the user says is fine. It was corrected in a copy of
the full run's results, not in the checking code, so new runs and the website still do it.

## Run a whole exam

```bash
setsid checker/full_run.sh recordings data/full-35b > /dev/null 2>&1 &
```

It starts a model server on each GPU, checks 80 videos at once, restarts a server that dies, and stops the servers at the
end. The same command carries on after a stop or a restart.

- **Progress:** `tail data/full-35b/status.log` and `grep -E '^  [0-9]+/' data/full-35b/run.log | tail -1`. Other lines of
  `run.log` can contain names.
- **Stop early:** `touch data/full-35b/stop`
- The GPUs ran at 87-89 °C and slowed down slightly. Better airflow would help.

## Review the full run

There are two sets of results:

| Folder | Flags |
|---|---|
| `data/full-35b/` | 5,811, as the run made them. Never change these |
| `data/full-35b-no-tabs/` | 4,542: a copy without moments flagged only for a name in a browser tab |

```bash
setsid .venv/bin/python full-site/review.py --run data/full-35b-no-tabs > /dev/null 2>&1 &
pkill -f full-site/review.py      # stop it
```

Then open `data/full-35b-no-tabs/site/open.html` in a browser on the server. It holds the key, because the site shows
recordings. Open it again after a restart.

- A student's flags are grouped by type. Answer yes, no or "already noted", which does not mean the flag was wrong.
- Answers are in `site/answers.json` inside the results folder, under codes such as S001. `site/codes.json` says which
  student a code is. "Save CSV" writes `site/answers.csv`, without names.
- The two folders use the same codes but keep separate answers. The website keeps its own answers too.

To make such a copy of another run: `.venv/bin/python checker/without_tabs.py RUN_FOLDER NEW_FOLDER`

## The test videos and the speed test

Their scripts used the phase 1 code and were deleted on 26 December. They, and how to run them, are in Git at commit `10701a1`.
Do not change `data/testset.json` or the answer files.

## When the test is over

Delete all student data from this server: `recordings/`, the recordings zip (`record.zip`), `data/` and `checker/data/`. First
copy back, securely, anything worth keeping, such as the answers. Temporary files of Claude sessions under `/tmp` can hold
screen text too.
