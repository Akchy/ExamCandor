# Results so far

The new method (`examlens2/`) and the scripts that measured these numbers were deleted on 26 December 2026.

Limits for passing: at most 5 of 50 known moments missed, and at most 19 false alarms. **No version meets both.**

## Accuracy on the 88 test videos

| Method | Missed, of 50 | False alarms | Minutes per video |
|---|---|---|---|
| Old app, 2 December | 13 | 97 | not measured |
| Fixed copy (`checker/`), 7B looks, 14B judges | 14 | 29 | 2.6 |
| Fixed copy, 27B looks, 14B judges | 5 | 43 | 3.7 |
| The same, with clip check | 10 | 26 | |
| Fixed copy, 35B | 5 | 49 | 0.5 |
| The same, with clip check | 10 | 32 | |
| **Fixed copy, 35B, after the judging fix (the full run used this)** | **7** | **45** | 0.5 |
| The same, ignoring names seen only in a tab | 7 | 39 | |
| New method (`examlens2/`), 27B | 9 | 24 | about 5.6 |
| New method, 35B, newer `rules.txt` (17 December) | 12 | 105 | 0.7 on two GPUs |
| The same, without its clip check | 3 | 189 | |
| New method, four more models (17 December) | see below | | |

- The 35B times are from one RTX A6000 on vLLM with 16 videos at once, the others from one older Quadro RTX 6000 on Ollama,
  so they do not compare the models alone. The clip check took another 7-8 minutes for all 88 videos.
- **The same video can get a different answer.** Between two 35B runs, 8 pictures changed between normal and violation. The
  two extra misses after the judging fix came from this, not from the fix.
- False alarms are an upper limit: 19 of the 45 were flags nobody had answered, 10 in random videos and 9 in videos whose
  flags were dismissed.
- Emails and Microsoft Word never count as false alarms, and neither do repeats the reviewer had already noted.
- Six of the 50 moments were found by the 27B's own flags, which favours that run.

- **New method with the 35B, 17 December: worse.** 59 of the 105 false alarms were unanswered, but 46 had been answered no,
  so it fails anyway. Asked again about those 105 moments, the model most often chose the rules for online documents (26),
  open chats and emails (20) and Microsoft Word (13), and found nothing in 20. The clip check dropped 9 of the real moments
  the first look had found. `rules.txt` had also changed since the 27B run, so the model is not proven to be the only cause.
  Results: `data/new-35b/`; run again with `cli run --results FOLDER`.

## New method with other models, 17 December 2026

Same 88 videos and `rules.txt`, all FP8, thinking off. **None meets both limits** (5 missed, 19 false alarms).

| Model | Missed | False alarms (of these, answered no) | Without clip check | Hours per exam, two GPUs |
|---|---|---|---|---|
| Gemma 4 31B | 6 | 38 (21) | 3 / 57 | 145 |
| Qwen4 35B | 11 | 35 (18) | 7 / 114 | 48 |
| Qwen3.6 27B | 12 | 24 (20) | 5 / 72 | 131 |
| Qwen3.6 35B | 12 | 105 (46) | 3 / 189 | 55 |
| Qwen3.8 27B | 18 | 9 (6) | 14 / 65 | 113 |

- Hours are estimates from the test videos, 6 at once per GPU. Qwen4 ran on one GPU (96 hours), halved here.
- The clip check lowered false alarms with every model, and removed 3 to 9 real moments each time.
- The earlier 27B run (9 and 24) was 4-bit with older rules, so it does not show what FP8 changes.
- Each model ran once. The same video can get a different answer, so small differences mean little.
- **Qwen4** needs vLLM 0.36 (`~/.venvs/vllm-nightly`). It ran with the model's `tokenizer-compat` folder and
  `--tokenizer-mode hf`, which avoids running code from the download. Qwen recommends its own tokenizer instead.
- Results: `data/new-*`, each with a `to_check.csv` of unanswered flags.

## Old method with other models, 17-18 December 2026

The fixed copy (`checker/`) on the 88 videos, one model swapped at a time. vLLM, FP8, thinking off.

| Image model (Qwen3.6 35B judges) | Missed | False alarms | Minutes for 88 videos, one GPU, 16 at once |
|---|---|---|---|
| **Qwen3.6 35B (the full run)** | **7** | **45** | about 45 |
| Gemma 4 31B | 9 | 42 | 251 |
| Qwen3.6 27B | 12 | 44 | 126 |
| Qwen3.8 27B | 13 | 55 | 142 |
| Qwen4 35B | 16 | 42 | 54 |

| Judge, on the 35B's saved descriptions | Missed | False alarms |
|---|---|---|
| Qwen3.6 35B, again | 6 | 42 |
| Qwen4 35B | 4 | 43 |
| Qwen3.6 27B | 6 | 43 |
| Qwen3.8 27B | 7 | 40 |
| Gemma 4 31B | 6 | 42 |

- **No other image model helps.** All miss more with about the same false alarms; the prompts were tuned on the 35B.
- **The judge hardly matters.** False alarms come from the descriptions. Qwen4 judged fastest (2 against 4 minutes);
  its 4 missed is one run and within the 35B's own change between runs.
- Results: `data/vla-look-*` and `data/vla-judge-*`. The judge used a second vLLM server, through a wrapper outside the
  project, because `checker/` sends judging to the image servers on vLLM.

## Background tabs, 19 December 2026

The user said to stop flagging names seen only in a browser tab. The name list in `checker/` now checks window titles and URLs
only; a frame with a listed name in a tab goes to the judging model instead, and `checker/rules.txt` (rule 6) says a background
tab is fine. Re-judging the 35B's saved descriptions of the 88 videos: **6 missed, 41 false alarms**, against 6 and 42
before (`data/vla-judge-35b-notabs`). Of 96 frames flagged only for a tab, the model cleared 57 and kept 39, 31 of them
ChatGPT. The copy that simply removed them (`checker/without_tabs.py`) gave 39 false alarms. Exams already checked are not
changed; exams made after this get the new `rules.txt`.

## The full run, 16-17 December 2026

All 4,795 videos were checked in 15.3 hours on two RTX A6000, and none failed. The goal is under 15 hours.

It raised **5,811 flags**, a median of 22 per student; 2 students had none. The groups below overlap:

| | Flags |
|---|---|
| Same type as an earlier flag of that student | 4,581 (79%) |
| Only one picture | 3,334 (57%) |
| Email | 1,291 (22%) |
| Only for a name in a browser tab | 1,227 (21%) |

**Why so many?** The run used the old app's fixed copy with a larger model, not the new method, and no clip check. Its 1.2
flags per video are close to what it did on the random test videos (1.0). By the same measure the old app would have raised
about 8,000 and the new method about 4,000, a rough estimate from 30 videos.

**Without the tab-only flags:** 4,542, a median of 18 per student, in 1,136 groups of student and type. In about half of
the flags removed, the model had also reported seeing a chat, AI or document tool, so a few real moments may be among them.
They are still in the original results.

**Run again on 26-27 December** with the same model and the newer tab rule: 5,045 flags in 15.5 hours. See `full-run-2.md`.

## Speed for several users

The fixed copy with the 35B on vLLM, without the clip check. Hours are for one exam of 400 hours:

| GPUs | Videos at once | Hours per exam |
|---|---|---|
| 1 | 4 (1 user) | 71.9 |
| 1 | 12 (3 users) | 48.0 |
| 1 | 20 (5 users) | 42.1 |
| 1 | 40 (5 users) | 35.0 |
| 2 | 40 (5 users) | 24.0 |
| 2 | 80 (5 users) | 21.3 |

The full run was faster than the last row. Exams started together share the same speed, so two take about twice as long.

## How often to look, 26 December 2026

All runs took one picture every 5 seconds. What fewer pictures would change, **calculated, not timed**:

| One picture every | Pictures sent to the model | Hours, 200 students x 2 hours | Confirmed flags still seen |
|---|---|---|---|
| 5 s | 100% | 15.7 | 23 of 23 |
| 10 s | 58% | 9.2 | about 83% |
| 15 s | 42% | 6.6 | about 71% |
| 20 s | 33% | 5.1 | about 62% |

- **Pictures:** counted on 120 random videos with `checker/`'s own rule for unchanged pictures. That rule already skips many, so 10
  seconds does not halve the work.
- **Hours:** the full run's 15.3 hours for 388.8 hours of video, times that part. Two RTX A6000, one exam at a time.
- **Still seen:** the 23 flags confirmed in the old app's results, averaged over the possible starting points. A small sample, and only
  of what 5 seconds had found.

**Calculated again on 27 December**, from all 4,795 videos of the second full run. **The website shows these** (`checking.EVERY`):

| One picture every | Pictures sent to the model | Time | Hours, 200 students | All flags still seen |
|---|---|---|---|---|
| 5 s | 100% | 100% | 17 | 100% |
| 10 s | at most 61% | 64% | 11 | 67% |
| 15 s | at most 43% | 48% | 8 | 50% |
| 20 s | at most 34% | 40% | 7 | 42% |

- **Time** also counts a fixed part for each video, about 9%, so it falls less than the pictures. The hours start from 15.5 for 183 students.
- **Still seen** counts all flags, which nobody has reviewed. 61% of them had only one picture, and such flags are lost first. The table
  above counts 23 confirmed flags, which last longer. How many real violations are lost is not known.

## Earlier tests, on the user's own machine

- **Phase 1, 12 December: failed.** First scored as 4 of 43 missed and 39 false alarms (limit 23), and after more answers and
  rulings as 9 of 50 and 24 (limit 19). The current report is `data/report.md`. Some rulings came after seeing the results.
- **What the first full test changed.** Page changes without a listed name were never sent to the model (V015), and one clip
  check cleared a real violation (V093). Such changes are now sent at most every 5 seconds, and clearing a violation takes
  two clips.
- **A third round, 12 December: dropped.** With app names removed from the rules, staff emails allowed and violations kept
  without a clip, it raised 72 false alarms against 39, for 17 of 20 known moments against 16. The code was put back.
- **vLLM against Ollama, 10 December** (27B at 4 bits, one 24 GB card): Ollama was faster, 3.7 against 4.6 seconds a picture,
  but vLLM gained more from several at once, 2.9 times against 1.35. The server uses vLLM.
- **Qwen3.8-27B against 3.6-27B, 11 December:** 16 of 21 known moments against 18, with 13 wrong flags against 16 and the same
  time. The user's rule was to switch only if 3.8 was better, so 3.6 stayed.
- **The old app's fixed copy, 13-14 December:** a fixed answer format cut false alarms from 93 to 29, because many flags had
  only been broken answers.

## Not done yet

- **First page: both sliders, for people who do not use the site yet** (the user, 27 December): the seconds and the number of students, to see how
  long a check takes. On hold until the user says so. `checking.compare` has the numbers. Mockup first.
- Run the clip check or the new method on the full exam. Both give fewer false alarms but missed more.
- Time the clip check with several users. A rough estimate is up to 7 more hours per exam on one GPU.
- Judge each description three times and take the vote, to even out the changing answers. Suggested, not agreed.
- Answers from the user to the 10 random-video flags in `data/vla-to_check.csv`.
