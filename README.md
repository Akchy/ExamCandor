# ExamCandor

Checks recordings of students' screens during an exam and flags moments that may break the exam's rules. A person reviews
every flag. **The tool never decides that a student cheated.**

## Where to read

| File | What it is for |
|---|---|
| `docs/server-setup.md` | **The current setup:** the server, the model, running an exam, reviewing flags, cleaning up |
| `docs/results.md` | What was tested, how good and how fast it is, and why there are many flags |
| `docs/full-run-2.md` | The second full run (26-27 December): its flags, and where the result files are |
| `website/README.md` | Running the website |
| `CLAUDE.md` | Rules and decisions for Claude Code, loaded automatically |
| `docs/superpowers/` | The design, and the plans for phase 1 (finished) and phase 2 (the website) |

## Run it on another computer

The zip has the code only: no recordings, exams, accounts, passwords or AI model. The new computer starts empty. The website opens only on
that computer itself, at http://localhost:8400.

**First, on both ways:**

```bash
unzip ExamCandor.zip && cd ExamCandor
mkdir -p data/db data/files recordings        # before the first start, or Docker makes them and they belong to root
cd website
```

### Way 1: Docker, without the AI model

To use or show the website. Needs Linux with Docker and Docker Compose, internet for the first start, and a user with number 1000 (`id -u`;
the first user of a computer normally is). No GPU.

```bash
docker compose up -d --build --wait                        # start. Open http://localhost:8400
docker compose exec web python -m examcandor admin USERNAME  # once: make an admin, and show the first password
docker compose down                                        # stop. The data stays
```

It cannot check recordings. To try that part with made-up flags, start it with `docker compose --profile pretend up -d --build --wait`,
and never use that for an exam that counts.

### Way 2: with the AI model

To really check recordings. Needs Linux with systemd (the steps are for Ubuntu), about 40 GB of disk for the model besides the recordings, and
**two NVIDIA GPUs**: it was run on two with 48 GB each. `models.sh` starts one copy of the model on each GPU, so a computer with one GPU needs a change there.

```bash
sudo apt install postgresql curl                           # the database's programs
curl -LsSf https://astral.sh/uv/install.sh | sh            # uv, which installs Python. Then open a new terminal, in website/
uv sync                                                    # the website
uv venv --python 3.12 ~/.venvs/vllm                        # the program that runs the model
uv pip install --python ~/.venvs/vllm/bin/python vllm==0.35.0
~/.venvs/vllm/bin/hf download Qwen/Qwen3.6-35B-A3B-FP8     # the model, 37.5 GB
./autostart.sh on                                          # start everything. Open http://localhost:8400
uv run python -m examcandor admin USERNAME                 # once: make an admin, and show the first password
sudo loginctl enable-linger $USER                          # once: keep running after logout and restarts
```

`./autostart.sh off` stops everything. The model starts by itself when videos are waiting.

Use one way per computer: the two keep the database differently. **Then, for both:** log in as the admin, add people, and copy an exam to
`recordings/<exam>/<student>/*.mp4`. More is in `website/README.md`: sending emails, adding recordings, daily commands.

**To make the zip again** (only what is committed; the mockups are left out because nothing needs them):

```bash
git archive --format=zip --prefix=ExamCandor/ -o archives/ExamCandor.zip HEAD -- . ':!website/mockups'
```

## What is in the folders

| Folder | What it is |
|---|---|
| `checker/` | **The method in use:** a fixed copy of the old app. Its own rules are in `checker/rules.txt` and `checker/blocklist.txt` |
| `website/` | The website, with logins and several reviewers. It has its own Python environment |
| `recordings/` | **Student data.** The admins copy exams here: `<exam>/<student>/*.mp4`. The website only reads it |
| `data/` | **Student data.** What the website keeps: `db/` the database, `files/` uploaded videos and small pictures, `backups/` |
| `docs/` | The documents above |
| `archives/` | An older copy of the project. Not in Git |

Deleted on 25 December 2026, and in Git at commit `778c9ea`: the first website (`web/`), the temporary review sites (`full-site/`,
`watch-site/`), `make-server-zips.py` and `docs/staged-recordings.md`. To get one back: `git restore --source 778c9ea -- web`

Deleted on 26 December 2026, and in Git at commit `10701a1`: the new method from phase 1, which failed its test (`examlens2/`, `tests/`, `rules.txt`,
`RULES-GUIDE.md`, its Docker files and `docs/docker.md`), and the scripts in `vla/` that measured accuracy and speed with it.

**Renamed on 26 December 2026.** Older documents and Git commits use the old names:

| Before | Now |
|---|---|
| ExamLens 2, OpenExamAnalysis | ExamCandor |
| `web2/`, and in it `openexam/` | `website/`, and in it `examcandor/` |
| `vla/` | `checker/` |
| `data/openexam2/` | `data/` |
| `data/openexam2/recordings/`, `sample-exam/` | `recordings/`, `recordings/sample-exam/` |
| `OPENEXAM_...` settings, `~/.secrets/openexam2.env` | `EXAMCANDOR_...`, `~/.secrets/examcandor.env` |

## Tests

```bash
uv run pytest                 # the checking method, checker/. Not while a full run is going
(cd website && uv run pytest)
```
