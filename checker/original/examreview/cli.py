"""Command-line entry points, for scripted/headless use alongside the web app."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from examreview import cpu
from examreview.cache import AnalysisCache
from examreview.config import get_config
from examreview.errors import ExamReviewError
from examreview.logging_config import setup_logging
from examreview.pipeline import build_report
from examreview.rules import RuleEngine
from examreview.video import extract_frames
from examreview.vision import VisionAnalyzer

logger = logging.getLogger(__name__)


def cmd_extract(args: argparse.Namespace) -> None:
    frames = extract_frames(args.video, args.output, interval=args.interval, width=args.width)
    print(f"Extracted {len(frames)} frames to {args.output}")


def cmd_analyze(args: argparse.Namespace) -> None:
    config = get_config()
    if args.model:
        config.model = args.model

    images = sorted(p for p in Path(args.frames).iterdir() if p.suffix == ".jpg")
    frames = [{"frame": p.name, "path": str(p)} for p in images]

    cache = AnalysisCache(config.cache_dir)
    analyzer = VisionAnalyzer(config, cache)
    results = analyzer.analyze_batch(frames)

    with open(args.output, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Saved analysis for {len(results)} frames to {args.output}")


def cmd_rules(args: argparse.Namespace) -> None:
    config = get_config()
    if args.model:
        config.rule_model = args.model

    with open(args.input) as f:
        vision_results = json.load(f)

    engine = RuleEngine(config, rules_path=args.rules)
    results = engine.evaluate_batch(vision_results)

    with open(args.output, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Saved rule decisions for {len(results)} frames to {args.output}")


def cmd_run(args: argparse.Namespace) -> None:
    config = get_config()
    if args.model:
        config.model = args.model
    if args.rule_model:
        config.rule_model = args.rule_model

    output_dir = Path(args.output_dir)
    frames_dir = output_dir / "frames"
    output_dir.mkdir(parents=True, exist_ok=True)

    frames = extract_frames(args.video, frames_dir, interval=args.interval, width=args.width)

    cache = AnalysisCache(config.cache_dir)
    analyzer = VisionAnalyzer(config, cache)
    vision_results = analyzer.analyze_batch(frames)

    engine = RuleEngine(config, rules_path=args.rules)
    rule_results = engine.evaluate_batch(vision_results)

    report = build_report(output_dir.name, frames, vision_results, rule_results)
    report_path = output_dir / "report.json"
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2)

    summary = report["summary"]
    print(
        f"Done: {summary['violation_count']} violations, {summary['suspicious_count']} suspicious, "
        f"{summary['normal_count']} normal. Report: {report_path}"
    )


def cmd_exam(args: argparse.Namespace) -> None:
    """Create (from a folder) or resume (by id) a whole-class exam and process it headless."""
    import threading
    import time

    from examreview.exams import ExamRunner, ExamStore

    config = get_config()
    if args.model:
        config.model = args.model
    if args.rule_model:
        config.rule_model = args.rule_model
    store = ExamStore(config)

    target = args.target
    exam = store.get(target) if (config.exams_dir / target / "exam.json").exists() else None
    if exam is None:
        exam = store.create(
            args.name or "", target, args.interval, args.width, args.workers,
            Path(args.rules).read_text() if args.rules else None,
        )
        print(f"Created exam {exam.id} '{exam.name}': {len(exam.students)} students, "
              f"{sum(len(s['chunks']) for s in exam.students)} video files")
    else:
        exam = store.rescan(exam.id)
        print(f"Resuming exam {exam.id} '{exam.name}' ({len(exam.students)} students)")

    runner = ExamRunner(store, config, exam.id, mode="reevaluate" if args.reevaluate else "process",
                        on_event=lambda msg: print(msg, flush=True))
    done = threading.Event()

    def ticker() -> None:
        while not done.wait(30):
            p = store.progress(exam.id)
            if not p:
                continue
            eta = p.get("eta_seconds")
            eta_txt = f", ETA {eta / 3600:.1f}h" if eta else ""
            print(f"  {p.get('chunks_done', 0) + p.get('chunks_failed', 0)}/{p.get('chunks_total', 0)} chunks, "
                  f"{p.get('vision_calls', 0)} vision calls{eta_txt}", flush=True)

    threading.Thread(target=ticker, daemon=True).start()
    try:
        runner.run_blocking()
    except KeyboardInterrupt:
        print("Stopping after the current frame... (progress is saved; re-run to resume)")
        runner.stop()
    finally:
        done.set()
    print(f"Open the web UI (python3 -m examreview.cli serve) to see the report for exam {exam.id}.")


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("examreview.web.app:app", host=args.host, port=args.port, reload=args.reload)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="examreview", description="Exam video review pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    p_extract = sub.add_parser("extract", help="Extract frames from a video")
    p_extract.add_argument("video")
    p_extract.add_argument("--output", default="frames")
    p_extract.add_argument("--interval", type=int, default=5)
    p_extract.add_argument("--width", type=int, default=1280)
    p_extract.set_defaults(func=cmd_extract)

    p_analyze = sub.add_parser("analyze", help="Run vision analysis on a frames directory")
    p_analyze.add_argument("--frames", default="frames")
    p_analyze.add_argument("--output", default="frame_analysis.json")
    p_analyze.add_argument("--model", default=None)
    p_analyze.set_defaults(func=cmd_analyze)

    p_rules = sub.add_parser("rules", help="Evaluate examination rules against a vision analysis file")
    p_rules.add_argument("--input", default="frame_analysis.json")
    p_rules.add_argument("--output", default="violations.json")
    p_rules.add_argument("--rules", default=None, help="Path to rules text file")
    p_rules.add_argument("--model", default=None, help="Text model for rule judgements (default: qwen2.5:14b)")
    p_rules.set_defaults(func=cmd_rules)

    p_run = sub.add_parser("run", help="Run the full pipeline: extract -> analyze -> evaluate -> report")
    p_run.add_argument("video")
    p_run.add_argument("--output-dir", default="output")
    p_run.add_argument("--interval", type=int, default=5)
    p_run.add_argument("--width", type=int, default=1280)
    p_run.add_argument("--rules", default=None)
    p_run.add_argument("--model", default=None)
    p_run.add_argument("--rule-model", default=None, help="Text model for rule judgements (default: qwen2.5:14b)")
    p_run.set_defaults(func=cmd_run)

    p_exam = sub.add_parser(
        "exam",
        help="Process a whole class: TARGET is a folder of per-student folders (creates a new exam) "
        "or an existing exam id (resumes it)",
    )
    p_exam.add_argument("target")
    p_exam.add_argument("--name", default=None)
    p_exam.add_argument("--interval", type=int, default=5)
    p_exam.add_argument("--width", type=int, default=1280)
    p_exam.add_argument("--workers", type=int, default=2)
    p_exam.add_argument("--rules", default=None, help="Rules file for a new exam (default: rules.txt)")
    p_exam.add_argument("--model", default=None)
    p_exam.add_argument("--rule-model", default=None, help="Text model for rule judgements (default: qwen2.5:14b)")
    p_exam.add_argument("--reevaluate", action="store_true",
                        help="Re-apply the exam's current rules to analyzed chunks (no vision calls)")
    p_exam.set_defaults(func=cmd_exam)

    p_serve = sub.add_parser("serve", help="Start the local web interface")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--reload", action="store_true")
    p_serve.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    cores = cpu.limit()  # at most 80% of this computer's cores, for everything this process does
    logger.info("Using at most %d of %d CPU cores", cores, os.cpu_count() or cores)
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except ExamReviewError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
