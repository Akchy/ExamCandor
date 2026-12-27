# Second full run, 26-27 December 2026

The whole exam checked again with the same model as the first full run (`docs/results.md`, "The full run").
**These are flags for a person to review, not confirmed cheating.** Nobody has reviewed them yet.

## Result

All 4,795 videos of 183 students were checked in 15.5 hours, and none failed. It raised **5,045 flags**.

| | First run, 16-17 December | This run |
|---|---|---|
| Hours | 15.3 | 15.5 |
| Flags | 5,811 | 5,045 |
| Median per student | 22 | 19 |
| Students with no flags | 2 | 2 |
| Same type as an earlier flag of that student | 4,581 (79%) | 3,880 (77%) |
| Only one picture | 3,334 (57%) | 3,075 (61%) |

- **Not an exact repeat.** The checking code changed on 19 December: a name seen only in a background tab is no longer a
  violation by itself. That is the likely main reason for the drop, but the model can also answer differently each time, and
  the two were not separated. The first run without its tab-only flags had 4,542.
- **Expect many false alarms.** On the 88 test videos, this model with this code missed 6 of 50 known moments and raised 41
  false alarms (limits: 5 and 19).
- First-run numbers are copied from `docs/results.md`. Its own results, `data/full-35b/`, are not in this copy of the
  project, so the two runs were compared by totals only, not flag by flag.

## Flags by type

By each flag's main label (`tag`):

| Type | Flags | Students |
|---|---|---|
| Gemini | 940 | 78 |
| Email | 794 | 142 |
| Google AI Overview | 456 | 107 |
| Claude | 362 | 29 |
| Telegram | 336 | 49 |
| Obsidian | 287 | 67 |
| ChatGPT | 276 | 70 |
| WhatsApp | 220 | 32 |
| Unreadable (the model's answer was broken) | 183 | 79 |
| Google Docs | 175 | 56 |
| Discord | 147 | 57 |
| Notion | 131 | 26 |
| Copilot | 100 | 33 |
| All smaller types | 638 | |

By severity: 4,764 violation, 281 suspicious.

## Flags per student

| Flags | Students |
|---|---|
| 0 | 2 |
| 1-9 | 34 |
| 10-19 | 57 |
| 20-49 | 65 |
| 50 or more (highest 114) | 25 |

A high count is not a worse case: one app left open can be flagged many times. Counting each type once per student gives
1,165 groups.

## How it was run

| | |
|---|---|
| Model | `Qwen/Qwen3.6-35B-A3B-FP8`, for both looking and judging |
| Server | vLLM 0.35.0, one server on each of 2 x RTX A6000 (48 GB) |
| Videos at once | 80 |
| Pictures | One every 5 seconds, 1280 pixels wide |
| Clip check | None |
| Code | Commit `448c7c9`, `checker/`, with its `rules.txt` and `blocklist.txt` |
| Started, ended | 26 December 20:08, 27 December 11:40 |

```bash
setsid checker/full_run.sh recordings/EXAM data/full-35b-run2 > /dev/null 2>&1 &    # EXAM: the folder with the students in it
```

## Where the results are

In `data/full-35b-run2/`, only on the GPU server and not in Git. **It is student data:** the student folder names, `exam.json`,
`run.log` and the reports contain names or screen text. Do not list, print or share them.

| File | What is in it |
|---|---|
| `status.log` | Start and end times. No names |
| `exams/929752a9853b/progress.json` | Videos done and failed, and the time taken |
| `exams/929752a9853b/rules.txt` | The rules this run used |
| `exams/929752a9853b/exam.json` | The students, and where their videos are |
| `exams/929752a9853b/students/*/report.json` | **The flags**, under `incidents`: type, time, video, rule, explanation and evidence |
| `exams/929752a9853b/students/*/chunks/*.json` | Each video's pictures: what the model described and decided |
| `run.log`, `vllm-8000.log`, `vllm-8001.log` | Full logs |

To verify a flag, open its `chunk` video and go to `chunk_t` seconds. Never change these files; work on a copy.

## Check the numbers

Run from the project folder. It prints counts only:

```bash
python3 - <<'PY'
import collections, glob, json, statistics
base = "data/full-35b-run2/exams/929752a9853b/"
p = json.load(open(base + "progress.json"))
print("videos", p["chunks_done"], "failed", p["chunks_failed"], "hours", round(p["elapsed_seconds"] / 3600, 1))
per, tags, repeats, single = [], collections.Counter(), 0, 0
for f in glob.glob(base + "students/*/report.json"):
    flags = json.load(open(f))["incidents"]
    per.append(len(flags))
    tags.update(x["tag"] for x in flags)
    repeats += len(flags) - len({x["tag"] for x in flags})
    single += sum(x["frame_count"] == 1 for x in flags)
print("students", len(per), "flags", sum(per), "median", statistics.median(per), "none", per.count(0), "highest", max(per))
print("repeats", repeats, "one picture", single, "groups", sum(per) - repeats)
print(tags.most_common(13))
PY
```
