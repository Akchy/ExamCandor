# Phase 1: Prove the Method - Implementation Plan

**Finished on 12 December 2026. The method did not pass:** see `docs/results.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Command-line scripts that run the current app (A), the new method without clip checks (B) and the new method (C) on the same test videos, and report misses and false alarms.

**Architecture:** One pass per video: sample 1 frame per second, keep changed frames, OCR decides which go to the model, plain code turns the model's answer into a result, and a 20-second clip check confirms it. B is the result before the clip check, so one run yields B and C. A's saved results are read from the old app.

**Tech Stack:** Python 3.12, uv, opencv-python-headless, rapidocr + onnxruntime (CPU), ollama client, pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-examlens2-design.md`

## Global Constraints

- Nothing under `/home/sit/Projects/EH_VLA` is created, changed or deleted.
- Ollama services are not reconfigured or restarted. Model runs happen only when the current app is idle.
- Recordings, frames and OCR text never leave this machine.
- Reports identify videos by code (`V001`), never by student name or id.
- Blocked app names never appear in a model prompt.
- All generated files go in `data/`, which is git-ignored.
- Every model call sets temperature 0, thinking off, `num_ctx` 16384 and a JSON schema.

## Review Focus

1. **Reviewer has not answered every flag on the random videos:** scoring must refuse and list them, not count them as clean. (Task 7; changed 11 December, they no longer have to be watched in full)
2. **A video is corrupt or stops early:** the run records the failure, continues, and scoring names the video. (Tasks 2, 6)
3. **The run is interrupted:** rerunning skips finished videos and never leaves a half-written result. (Task 6)
4. **The model's answer is unusable twice:** "not checked", visible in the report, and a miss if an event was there. (Tasks 5, 7)
5. **A blocked tab stays open throughout:** the model must not be called on every frame. (Task 3)

## Files

| File | Responsibility |
|---|---|
| `examlens2/types.py` | Shared data classes |
| `examlens2/video.py` | Sample frames, cut clips |
| `examlens2/changes.py` | Compare frames in small areas |
| `examlens2/ocr.py` | Read text, find blocked names |
| `examlens2/selection.py` | Decide which frames the model sees |
| `examlens2/policy.py` | Turn an observation into none / suspicious / violation |
| `examlens2/model.py` | Prompts, schema, Ollama calls |
| `examlens2/check.py` | Run one video through the method |
| `examlens2/testset.py` | Pick the test videos |
| `examlens2/baseline.py` | Method A's flags |
| `examlens2/score.py` | Compare methods, write the report |
| `examlens2/cli.py` | `testset`, `run`, `score` commands |

---

### Task 1: Project setup and flagging policy

**Files:** Create `.gitignore` (`data/`, `.venv/`, `__pycache__/`), `pyproject.toml`, `blocked_names.txt`, `authorised_senders.txt`, `examlens2/__init__.py`, `examlens2/types.py`, `examlens2/policy.py`, `tests/test_policy.py`.

**Interfaces - Produces:**
- `types.Item(kind: str, name: str, where: str, activity: str, sender: str, evidence: str)`
  - `kind`: `chat | email | call_or_remote | ai_tool | ai_search_answer | shared_document | notes_app`
  - `where`: `bookmark | button | inactive_tab | visible_page`. `visible_page` means its contents can be seen, even if another window has focus.
  - `activity`: `list_only | reading | writing | on_call`
- `types.Observation(items: list[Item], summary: str)`
- `types.Flag(start: float, end: float, severity: str, reason: str)`, seconds within one video
- `policy.judge(item: Item, senders: list[str]) -> str`, returning `"none" | "suspicious" | "violation"`
- `policy.worst(obs: Observation, senders: list[str]) -> tuple[str, str]`, returning severity and its evidence

- [ ] **Step 1:** `git init` in this folder, create the project files, run `uv sync`. `blocked_names.txt` holds the app terms from EH_VLA's `blocklist.txt` (not its `allow`/`button` lines) plus `ai overview`, `ai mode`. `authorised_senders.txt` has one email address, `@domain` or exact display name per line.
- [ ] **Step 2: Write the failing test**

```python
S = ["exams@school.edu", "@sit.example", "Exam Office"]

@pytest.mark.parametrize("kind,where,activity,sender,name,want", [
    ("chat", "bookmark", "list_only", "", "", "none"),
    ("chat", "inactive_tab", "list_only", "", "", "none"),
    ("ai_search_answer", "button", "list_only", "", "", "none"),
    ("chat", "visible_page", "list_only", "", "", "none"),
    ("email", "visible_page", "list_only", "", "", "none"),
    ("email", "visible_page", "reading", "EXAMS@school.edu", "", "none"),
    ("email", "visible_page", "reading", "a@sit.example", "", "none"),
    ("email", "visible_page", "reading", "exam office", "", "none"),
    ("email", "visible_page", "reading", "a@evil-sit.example", "", "suspicious"),
    ("email", "visible_page", "reading", "", "", "suspicious"),
    ("email", "visible_page", "writing", "exams@school.edu", "", "violation"),
    ("chat", "visible_page", "reading", "", "", "suspicious"),
    ("chat", "visible_page", "writing", "", "", "violation"),
    ("call_or_remote", "visible_page", "on_call", "", "", "violation"),
    ("call_or_remote", "visible_page", "list_only", "", "", "suspicious"),
    ("ai_tool", "visible_page", "list_only", "", "", "suspicious"),
    ("ai_tool", "visible_page", "reading", "", "", "violation"),
    ("ai_search_answer", "visible_page", "reading", "", "", "violation"),
    ("ai_search_answer", "visible_page", "list_only", "", "", "violation"),
    ("shared_document", "visible_page", "reading", "", "", "suspicious"),
    ("notes_app", "visible_page", "reading", "", "Obsidian", "suspicious"),
    ("notes_app", "visible_page", "reading", "", "Notepad", "none"),
])
def test_judge(kind, where, activity, sender, name, want):
    assert judge(Item(kind, name, where, activity, sender, ""), S) == want

def test_worst_picks_highest():
    items = [Item("chat", "", "visible_page", "reading", "", "a"),
             Item("ai_tool", "", "visible_page", "writing", "", "b")]
    assert worst(Observation(items, ""), S) == ("violation", "b")
    assert worst(Observation([], ""), S) == ("none", "")
```

- [ ] **Step 3:** `uv run pytest tests/test_policy.py`. Expected: FAIL (import error).
- [ ] **Step 4:** Implement `types.py` and `policy.py`. Rows the spec leaves open (an AI page with nothing typed, a call app not in a call) are suspicious.
- [ ] **Step 5:** Run again. Expected: all pass.
- [ ] **Step 6:** Commit: `feat: project setup and flagging policy`.

### Task 2: Read frames from a video

**Files:** Create `examlens2/video.py`, `tests/conftest.py` (writes small test videos with `cv2.VideoWriter`), `tests/test_video.py`.

**Interfaces - Produces:**
- `video.VideoError(Exception)`
- `video.sample(path, every: float = 1.0) -> Iterator[tuple[float, np.ndarray]]`: full size, read in order with `grab()`, times from `CAP_PROP_POS_MSEC`
- `video.clip(path, centre: float, before=10, after=10, step=2) -> list[tuple[float, np.ndarray]]`
- `video.to_jpeg(frame, width=1280, quality=85) -> bytes`

- [ ] **Step 1: Write the failing tests**
  - `test_one_frame_per_second`: a 5 s, 20 fps video gives times within 0.1 s of `[0, 1, 2, 3, 4]`.
  - `test_clip_stays_inside_video`: `clip(path, centre=1)` on that video has no time below 0 or above 5, and at least 2 frames.
  - `test_corrupt_file_raises`: a text file named `.mp4` raises `VideoError` from both functions.
  - `test_truncated_video_raises`: a fake capture that reports 100 s but ends at 20 s raises `VideoError` after yielding those frames.
  - `test_jpeg_is_not_enlarged`: a 640-wide frame stays 640; a 3000-wide one becomes 1280.
- [ ] **Step 2:** Run `uv run pytest tests/test_video.py`. Expected: FAIL.
- [ ] **Step 3:** Implement. "Stops early" means the last frame read is more than 5 s before the reported duration.
- [ ] **Step 4:** Run again. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: frame sampling`.

### Task 3: Choose which frames the model sees

**Files:** Create `examlens2/changes.py`, `examlens2/ocr.py`, `examlens2/selection.py`, `tests/test_changes.py`, `tests/test_ocr.py`, `tests/test_selection.py`.

**Interfaces - Produces:**
- `changes.compare(a, b) -> Change(fraction: float, box: tuple[int,int,int,int] | None)`. Grayscale, resized to 640x360, 16x9 cells; a cell changed if its mean absolute difference exceeds 12. `box` is x, y, w, h in full-size pixels.
- `ocr.read(frame) -> str`
- `ocr.find_names(text: str, names: list[str]) -> set[str]`: whole words, any case
- `selection.Selector(names: list[str], read=ocr.read)` with `.offer(t, frame) -> str | None`, returning why to send (`"first" | "big_change" | "name" | "page_change" | "interval"`) or `None`

**`offer` rules, in order.** Compare with the last kept frame. `fraction` 0 means the frame is dropped, so only `interval` can apply.

| Reason | Condition | OCR |
|---|---|---|
| `first` | First frame | Whole frame; replaces names on screen |
| `big_change` | `fraction` >= 0.5 | Whole frame; replaces names on screen |
| `name` | A name in the changed box is not already on screen | Box; adds to names on screen |
| `page_change` | `fraction` >= 0.15 and a name is on screen | Box |
| `interval` | 30 s since the last sent frame | None |

- [ ] **Step 1: Write the failing tests**
  - `test_small_popup_is_a_change`: a 200x150 white box on a black 1920x1080 frame gives `0 < fraction < 0.1` and a `box` that contains it.
  - `test_identical_frames`: `fraction == 0` and `box is None`.
  - `test_find_names`: `find_names("Steams Microsoft Teams", ["teams", "gmail"]) == {"teams"}`, and `"steams"` alone gives an empty set.
  - `test_ocr_reads_text`: `cv2.putText` "WhatsApp" on a white 800x200 image is found by `find_names(read(img), ["whatsapp"])`.
  - Selector tests with a fake `read`:
    - `test_open_tab_does_not_flood`: "whatsapp" always read, one small cell changing each second for 60 s, gives `["first", "interval", "interval"]` at t = 0, 30, 60.
    - `test_new_name_is_sent`: a small change revealing "whatsapp" at t = 5 gives `"name"`.
    - `test_page_change_with_name`: 20% of the screen changing with a name on screen gives `"page_change"`; without one it gives `None`.
    - `test_big_change_clears_names`: after a big change to a page without the name, a 20% change gives `None`.
- [ ] **Step 2:** Run the three files. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run again. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: frame selection`.

### Task 4: Test set

**Files:** Create `examlens2/testset.py`, `examlens2/cli.py`, `docs/staged-recordings.md`, `tests/test_testset.py`.

**Interfaces - Produces:**
- `types.TestVideo(code: str, group: str, path: str, events: list[tuple[float, float]], chunk_result: str | None)`. `group`: `staged | known | dismissed | random`. `chunk_result` is the path of A's saved result.
- `testset.build(exam_dir: Path, staged_csv: Path | None) -> list[TestVideo]`, and `save` / `load` for `data/testset.json`
- CLI: `uv run python -m examlens2.cli testset --exam /home/sit/Projects/EH_VLA/data/exams/fa9f8e8f856a`

**Where things are in the exam folder:**
- `exam.json`: `students[]` with `id`, `folder`, `chunks`
- `students/<id>/report.json`: `incidents[]` with `id`, `chunk`, `chunk_t`, `duration`
- `reviews.json`: incident id -> `verdict`
- `markers.json`: marker id -> `student_id`, `chunk`, `t`
- Saved result: `students/<id>/chunks/<sha1(chunk)[:16]>.json`

- [ ] **Step 1: Write the failing tests**, using a small made-up exam folder
  - `test_groups`: a confirmed incident or a marker makes a video `known`; a video whose incidents are all dismissed is `dismissed`; a video is in only one group.
  - `test_event_windows`: confirmed incident at `chunk_t` 100, duration 10 gives `(100, 110)`; marker at 50 gives `(50, 55)`.
  - `test_limits_and_repeatable`: at most 40 dismissed and 30 random; the same list twice (seed 20261210).
  - `test_staged_csv`: rows `file,start,end,expected` with `expected` `flag` or `no_flag`; only `flag` rows become events. A missing file raises an error naming it.
  - `test_rebuild_keeps_codes`: adding staged videos later does not change existing codes.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement, and write `docs/staged-recordings.md`, one page for staff: use test accounts, no real student data; 20 recordings of 2-5 minutes; note start and end of each event. It lists:
  - **Should flag:** chat conversation, chat message typed, email to a colleague, AI chat, Google search with an AI Overview, shared document. Each for 2, 5 or 10 s, some as a small popup.
  - **Should not flag:** inactive WhatsApp tab, Gmail bookmark, official exam email in Outlook, "Ask Gemini" and "AI Mode" buttons, Google search without an AI Overview.
- [ ] **Step 4:** Run the tests. Expected: PASS. Run the CLI. Expected: `known 17, dismissed 40, random 30, staged 0`.
- [ ] **Step 5:** Commit: `feat: test set`.

### Task 5: Ask the model

**Files:** Create `examlens2/model.py`, `tests/test_model.py`.

**Interfaces - Produces:**
- `model.SCHEMA`: JSON schema for `Observation`, using Task 1's values as enums
- `model.FRAME_PROMPT`, `model.CLIP_PROMPT`
- `model.Vision(hosts: list[str], model: str, chat=None)` with `.look(images: list[bytes]) -> Observation | None`. One image uses `FRAME_PROMPT`, more use `CLIP_PROMPT`. `None` means not checked. Connection errors raise `model.ModelUnavailable`. `chat` replaces the Ollama call in tests.

**The prompts must say:**
- List only chat, email, call or remote-control, AI, shared-document and note-taking items. Return an empty list if there are none.
- What each `where` and `activity` value means, as defined in Task 1.
- An AI search answer counts as `visible_page` only if the answer text is showing; a tab or button that only names the feature is `button`.
- Copy the sender exactly as shown; leave it empty if it cannot be read.
- Do not guess, and do not decide whether the student cheated.
- The bar saying the exam site is sharing the screen is not an item.
- `CLIP_PROMPT` adds: these frames are 2 seconds apart; say what the student did across them.

- [ ] **Step 1: Write the failing tests**
  - `test_no_blocked_names_in_prompts`: `find_names(prompt, names) == set()` for both prompts and every line of `blocked_names.txt`.
  - `test_retry_then_not_checked`: a fake `chat` returning bad JSON twice gives `None` after exactly 2 calls; bad then good gives the good answer.
  - `test_value_outside_schema_is_unusable`: `where: "somewhere"` is treated as bad JSON.
  - `test_call_settings`: the call has `temperature` 0, `num_ctx` 16384, `think` False and `format` equal to `SCHEMA`.
  - `test_unavailable_is_not_hidden`: a connection error raises `ModelUnavailable`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement with `ollama.Client.chat`, taking hosts in turn.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Choose the model.** With the current app idle: `ollama pull qwen3.6:27b` (17.8 GB), make one call with 11 images at 1280 px, then `ollama ps`. Use it if it shows 100% GPU. Otherwise use `qwen3.5:9b` (6.6 GB), and say in the report that the test ran on a smaller model. Put the chosen name in `cli.py` as the default.
- [ ] **Step 6:** Commit: `feat: model calls`.

### Task 6: Run the methods

**Files:** Create `examlens2/check.py`, `examlens2/baseline.py`, `tests/test_check.py`, `tests/test_baseline.py`. Modify `examlens2/cli.py`.

**Interfaces - Produces:**
- `types.Flag` gains `trigger: str` (the first `offer` reason in its group)
- `types.Result(code, flags_b: list[Flag], flags_c: list[Flag], not_checked: list[float], error: str | None, stats: dict)`. `stats`: `sampled`, `kept`, `model_calls`, `calls_by_reason` (each `offer` reason, plus `clip`), `hits_by_reason`, `ocr_seconds`, `model_seconds`, `total_seconds`.
- `check.run_video(video: TestVideo, vision, senders, names) -> Result`
- `baseline.flags(frames: list[dict], t_key: str) -> list[Flag]`: A's non-normal frames, merged when at most 12.5 s apart, each lasting 5 s past its last frame. `reason` is the decision's `tag`.
- `baseline.run_staged(video, out_dir) -> list[Flag]`
- CLI: `run [--only CODE] [--workers 4]`. Writes `data/results/<code>.json` and `data/baseline/<code>.json`.

**Method:**
1. `look` at each selected frame, then `policy.worst`. `None` adds the time to `not_checked`.
2. Frames judged suspicious or violation, at most 15 s apart, form a group. Each group is one B flag, with the group's worst severity.
3. For C, `look` at a clip centred on the group's start, and again every 30 s to its end. If any clip is suspicious or violation, the group becomes a C flag with the clips' worst severity. A clip that returns `None` adds its time to `not_checked`.

**Method A on staged videos:** run EH_VLA's Python with `-m examreview.cli run`, working directory `EH_VLA`, `--output-dir` under `data/baseline/`, `--rules` the saved exam's `rules.txt`. Environment: `PYTHONDONTWRITEBYTECODE=1`, `EXAMREVIEW_DATA_DIR=/home/sit/Projects/Randoms/OpenExamAnalysis/data/baseline/app`. Its `report.json` uses `timestamp_seconds`; saved results use `t`.

- [ ] **Step 1: Write the failing tests**, with fake vision
  - `test_clip_can_clear_a_frame`: frame suspicious, clip empty gives one B flag and no C flags.
  - `test_clip_confirms`: both suspicious gives one of each.
  - `test_unusable_clip_is_not_checked`: clip `None` gives a B flag, no C flag, and a `not_checked` entry.
  - `test_nearby_frames_make_one_flag`: hits at 10, 20 and 60 s give flags starting at 10 and 60.
  - `test_bad_video_is_recorded`: `VideoError` gives a `Result` with `error` set.
  - `test_resume`: `run` skips a code with a result, and retries one whose result has `error`.
  - `test_interrupted_write`: results are written to a temporary file and renamed, so an exception mid-write leaves no `<code>.json`.
  - `test_model_down_stops_run`: `ModelUnavailable` stops the run and writes no result for that video.
  - `test_baseline_merge`: frames flagged at 0, 5, 10 and 40 s give flags `(0, 15)` and `(40, 45)`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** `run --only` one `known` code. Expected: a result file with non-zero `model_calls`. Write down `stats`. For comparison, 12 random videos measured on 10 December averaged 278 sampled frames, 139 kept, 38 model calls from `big_change` and `interval` alone, and 4 s of CPU time before OCR. The current app averages 43 model calls.
- [ ] **Step 6:** Confirm EH_VLA is untouched: `find /home/sit/Projects/EH_VLA -newer data/testset.json -type f -not -path '*/data/*'` prints nothing.
- [ ] **Step 7:** Commit: `feat: run methods A, B and C`.

### Task 7: Score and report

**Files:** Create `examlens2/score.py`, `tests/test_score.py`. Modify `examlens2/cli.py`.

**Interfaces - Produces:**
- `score.score(videos, results, baseline, watched, checked) -> Report`
- CLI: `score`. Writes `data/report.md`, or lists what is missing and exits with code 2.

**Files people fill in:**
- `data/watched.csv` (`code,start,end`): what the person watching each random video found. A row with no times means "watched, nothing found".
- `data/checked.csv` (`code,start,end,real`): a person's yes/no on new flags. `score` writes unanswered ones to `data/to_check.csv`.

**Counting rules**
- **Known event:** from `testset.json`, `watched.csv`, or a `checked.csv` row marked real. It counts for all three methods.
- **Miss:** a known event no flag overlaps, allowing 5 s either side.
- **False alarm:** a flag in a `staged`, `dismissed` or `random` video that overlaps no known event. `known` videos are excluded, because their other flags were not all reviewed.
- **To check:** B or C flags in `dismissed` videos that overlap no known event and have no answer.
- **Pass:** C misses <= 10% of events, C false alarms <= A false alarms / 5.

- [ ] **Step 1: Write the failing tests**
  - `test_miss_and_hit`: event (10, 12); flag (16, 20) is a hit, flag (18, 20) is a miss.
  - `test_false_alarm_groups`: the same unmatched flag counts in `random` and not in `known`.
  - `test_real_checked_flag_counts_for_all`: C's flag marked real becomes a miss for A.
  - `test_pass_mark`: 20 events, A misses 3, A has 50 false alarms. C passes at 2 misses and 10 false alarms; fails at 3 misses; fails at 11 false alarms.
  - `test_unwatched_random_blocks_score`: a random video absent from `watched.csv` is listed, with no pass or fail.
  - `test_missing_or_failed_result_blocks_score`: a video with no result or an `error` is listed, with no pass or fail.
  - `test_unanswered_to_check_blocks_score`: same for an unanswered flag.
  - `test_not_checked_is_a_miss`: an event whose only C frame was `not_checked` is a miss, and the report shows the count.
  - `test_no_staged_blocks_score`: no `staged` videos means no pass or fail.
  - `test_report_has_no_names`: no student name, id or file path appears in `report.md`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. The report has: pass or fail and why; a table of events, misses and false alarms for A, B and C; A's false alarms with and without `unreadable` flags; misses by group; `not_checked` count; average model calls (by reason) and seconds per video; events that only a `big_change` frame found, which shows whether those calls can be dropped; the model used.
- [ ] **Step 4:** Run `uv run pytest`. Expected: everything passes.
- [ ] **Step 5:** Commit: `feat: scoring and report`.

### Task 8: Run the test

Needs from the user: staged recordings with `staged.csv`, `authorised_senders.txt` filled in, and someone to answer yes or no to the flags on the 30 random videos.

- [ ] **Step 1:** Add the staged videos: `testset --exam ... --staged data/staged/staged.csv`.
- [ ] **Step 2:** Time 5 videos with `run --only`. Tell the user the estimate for the full set before starting it.
- [ ] **Step 3:** With the current app idle, `run`. Expected: a result for every code.
- [ ] **Step 4:** `score`. The user answers the flags in `watch-site/`, which fills in `checked.csv`.
- [ ] **Step 5:** `score` again. Give the user `data/report.md`. If C fails, stop and look at its misses and false alarms with them; phase 2 does not start.

## Not in phase 1

Joining a student's videos into one timeline (the rest of spec step 4) moves to phase 2. The test scores videos separately.
