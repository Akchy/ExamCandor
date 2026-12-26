"""Copy a finished run's flags, leaving out moments flagged only for a name in a browser tab.

    .venv/bin/python checker/without_tabs.py data/full-35b data/full-35b-no-tabs

The name list flags a frame at once when a listed name is in a window title, a tab or a URL. A tab in the
background is fine (the user), so a frame stays flagged only if the name was also in a window title or URL, or
the judging model flagged it. No model is called. The first folder is only read. The copy has what
the review site full-site/ (deleted, in Git) needs and uses the same student codes. Prints counts only.
"""

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "checker"))
from examreview.config import get_config  # noqa: E402
from examreview.reporting import build_incidents  # noqa: E402
from examreview.rules import blocklist_hits, parse_blocklist  # noqa: E402

BY_NAME = "Prohibited app or website open"  # the rule the name list gives


def write_json(path: Path, data) -> None:
    """An interruption never leaves half a file."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


def only_a_tab(frame: dict, names) -> bool:
    if (frame.get("decision") or {}).get("rule") != BY_NAME:
        return False
    seen = frame.get("analysis") or {}
    found = {k for k in ("windows", "browser_tabs", "urls") if blocklist_hits({k: seen.get(k)}, names)}
    return found == {"browser_tabs"}


def flags(report: dict, results: dict[str, dict], names, interval: float, merge: float, tabs: bool) -> list[dict]:
    """The student's flags again from the saved decisions, with or without the tab-only moments."""
    frames = []
    for c in report["chunks"]:
        if c["status"] == "done":
            frames += [{**f, "chunk": c["file"], "chunk_index": c["index"], "exam_t": round(c["offset"] + f["t"], 2)}
                       for f in results[c["file"]]["frames"] if tabs or not only_a_tab(f, names)]
    return build_incidents(sorted(frames, key=lambda f: f["exam_t"]), interval, merge)


def main() -> None:
    os.umask(0o077)
    src, out = map(Path, sys.argv[1:3])
    if out.exists():
        raise SystemExit(f"{out} already exists.")
    exam_file, = (src / "exams").glob("*/exam.json")
    exam, config = json.loads(exam_file.read_text()), get_config()
    names = parse_blocklist((ROOT / "checker" / "blocklist.txt").read_text())
    before = after = 0
    reports = {}
    for path in exam_file.parent.glob("students/*/report.json"):
        report = json.loads(path.read_text())
        results = {r["chunk"]: r for r in (json.loads(p.read_text()) for p in path.parent.glob("chunks/*.json"))}
        args = report, results, names, exam["params"]["interval"], config.incident_merge_intervals
        if flags(*args, tabs=True) != report["incidents"]:
            raise SystemExit("The saved flags could not be made again from the saved decisions. Nothing was written.")
        kept = flags(*args, tabs=False)
        before, after = before + len(report["incidents"]), after + len(kept)
        reports[path.relative_to(src)] = {**report, "incidents": kept}
    for rel, report in reports.items():
        (out / rel).parent.mkdir(parents=True)
        write_json(out / rel, report)
    shutil.copy(exam_file, out / exam_file.relative_to(src))
    if (src / "site" / "codes.json").exists():
        (out / "site").mkdir()
        shutil.copy(src / "site" / "codes.json", out / "site")
    kinds = {(str(rel), f["tag"]) for rel, r in reports.items() for f in r["incidents"]}
    print(f"{len(reports)} students: {before} flags before, {after} after, in {len(kinds)} groups of student and type")


if __name__ == "__main__":
    main()
