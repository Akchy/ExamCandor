"""Whole-class exam processing: storage, resumable batch runner, progress.

On-disk layout (all under data/exams/<exam_id>/):

    exam.json                     exam settings + last folder scan (student list)
    rules.txt                     rules applied to this exam
    progress.json                 live progress of the current/last run
    reviews.json                  reviewer verdicts per incident id
    url_ids.json                  random ids that stand in for students and videos in URLs
    markers.json                  moments reviewers marked by hand (things the model missed)
    runner.lock                   pid of the process currently processing this exam
    students/<sid>/chunks/<h>.json  per-chunk results (one per video file)
    students/<sid>/report.json      incidents + chunk status, rebuilt after every chunk
    thumbs/                       evidence thumbnails (not exported; remade after import)
    thumbs_pending                while thumbnails are being remade
    previews/<file>/              temporary hover pictures for the video's seek bar (not exported)

Videos are never copied; they are read in place from the exam's root folder.
Processing is resumable at chunk granularity: a chunk whose result file exists
(with matching sampling settings and model) is not re-analyzed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import secrets
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from examreview import cpu, reporting
from examreview.cache import AnalysisCache
from examreview.config import AppConfig
from examreview.discovery import scan_root
from examreview.errors import ExamReviewError, OllamaUnavailableError, ProcessingCancelled
from examreview.pipeline import process_chunk
from examreview.rules import RuleEngine
from examreview.vision import PROMPT_VERSION, VisionAnalyzer

logger = logging.getLogger(__name__)

RUNNING = "running"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    tmp.replace(path)


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def rules_hash(text: str, *extra: str) -> str:
    """Fingerprint of everything that decides a frame's classification: the rules text,
    plus (from decision_hash) the rule model and the blocklist."""
    return hashlib.sha1("\n\0".join([text.strip(), *extra]).encode("utf-8")).hexdigest()[:12]


def decision_hash(config: AppConfig, rules_text: str) -> str:
    try:
        blocklist = config.blocklist_path.read_text()
    except OSError:
        blocklist = ""
    return rules_hash(rules_text, config.rule_model, blocklist)


@dataclass
class Exam:
    id: str
    name: str
    root_dir: str
    params: dict[str, Any]
    status: str = "idle"  # idle | running | paused | completed | failed
    error: str | None = None
    students: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    scanned_at: str | None = None
    imported_from: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def student(self, sid: str) -> dict[str, Any] | None:
        return next((s for s in self.students if s["id"] == sid), None)


class ExamStore:
    def __init__(self, config: AppConfig):
        self.config = config
        self.base = config.exams_dir
        self.base.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._report_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._url_ids_cache: dict[str, tuple[int, dict[str, Any]]] = {}

    # ---- paths
    def exam_dir(self, exam_id: str) -> Path:
        if not exam_id or "/" in exam_id or exam_id.startswith("."):
            raise ExamReviewError("Invalid exam id")
        return self.base / exam_id

    def rules_path(self, exam_id: str) -> Path:
        return self.exam_dir(exam_id) / "rules.txt"

    def student_dir(self, exam_id: str, sid: str) -> Path:
        return self.exam_dir(exam_id) / "students" / sid

    def chunk_result_path(self, exam_id: str, sid: str, rel: str) -> Path:
        h = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:16]
        return self.student_dir(exam_id, sid) / "chunks" / f"{h}.json"

    def chunk_checkpoint_path(self, exam_id: str, sid: str, rel: str) -> Path:
        """Frames analysed so far in a file that is still being processed."""
        return self.chunk_result_path(exam_id, sid, rel).with_suffix(".partial.json")

    def lock_path(self, exam_id: str) -> Path:
        return self.exam_dir(exam_id) / "runner.lock"

    # ---- exams
    def create(self, name: str, root_dir: str, interval: int, width: int, workers: int, rules_text: str | None) -> Exam:
        root = str(Path(root_dir).expanduser().resolve())
        students = scan_root(root)  # raises FileNotFoundError for a bad path
        exam = Exam(
            id=uuid.uuid4().hex[:12],
            name=name.strip() or Path(root).name,
            root_dir=root,
            params={"interval": interval, "width": width, "workers": workers},
            students=[s.to_dict() for s in students],
            scanned_at=_now(),
        )
        self.exam_dir(exam.id).mkdir(parents=True)
        text = rules_text if rules_text and rules_text.strip() else self.config.rules_path.read_text()
        self.rules_path(exam.id).write_text(text)
        self.save(exam)
        return exam

    def save(self, exam: Exam) -> None:
        with self._lock:
            exam.updated_at = _now()
            _write_json(self.exam_dir(exam.id) / "exam.json", exam.to_dict())

    def get(self, exam_id: str) -> Exam | None:
        data = _read_json(self.exam_dir(exam_id) / "exam.json")
        if data is None:
            return None
        exam = Exam(**data)
        if exam.status == RUNNING and not self.runner_pid(exam_id):
            # The process that was running it died (server restart, crash, Ctrl-C).
            exam.status = "paused"
            exam.error = "Interrupted - press Resume to continue where it left off."
            self.save(exam)
        return exam

    def list(self) -> list[Exam]:
        exams = []
        for d in self.base.iterdir():
            if d.is_dir() and (d / "exam.json").exists():
                exam = self.get(d.name)
                if exam:
                    exams.append(exam)
        return sorted(exams, key=lambda e: e.created_at, reverse=True)

    def update(self, exam_id: str, **fields: Any) -> Exam:
        with self._lock:
            exam = self.get(exam_id)
            if exam is None:
                raise KeyError(exam_id)
            for k, v in fields.items():
                setattr(exam, k, v)
            self.save(exam)
            return exam

    def rescan(self, exam_id: str) -> Exam:
        exam = self.get(exam_id)
        if exam is None:
            raise KeyError(exam_id)
        students = [s.to_dict() for s in scan_root(exam.root_dir)]
        exam = self.update(exam_id, students=students, scanned_at=_now())
        for s in exam.students:
            self.rebuild_student_report(exam, s)
        return exam

    def disk_bytes(self, exam_id: str) -> int:
        """Space used by ExamLens's own files for this exam (never the recordings)."""
        total = 0
        for dirpath, _dirs, files in os.walk(self.exam_dir(exam_id)):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(dirpath, name))
                except OSError:
                    pass
        return total

    def delete(self, exam_id: str) -> None:
        if self.runner_pid(exam_id):
            raise ExamReviewError("Stop processing before deleting this exam")
        shutil.rmtree(self.exam_dir(exam_id), ignore_errors=True)

    # ---- runner lock (cross-process: web server and CLI)
    def runner_pid(self, exam_id: str) -> int | None:
        try:
            pid = int(self.lock_path(exam_id).read_text().strip())
        except (FileNotFoundError, ValueError):
            return None
        return pid if _pid_alive(pid) else None

    def acquire_lock(self, exam_id: str) -> None:
        path = self.lock_path(exam_id)
        if self.runner_pid(exam_id):
            raise ExamReviewError("This exam is already being processed")
        path.unlink(missing_ok=True)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise ExamReviewError("This exam is already being processed")
        with os.fdopen(fd, "w") as f:
            f.write(str(os.getpid()))

    def release_lock(self, exam_id: str) -> None:
        self.lock_path(exam_id).unlink(missing_ok=True)

    # ---- random ids for URLs
    def url_ids(self, exam: Exam) -> dict[str, dict]:
        """Random ids that stand in for student ids and video file names in URLs, so that links,
        browser history and server logs do not name anyone:

            {"students": {<sid>: <id>}, "videos": {<sid>: {<file>: <id>}}}

        Only URLs use them: reviews, markers and results on disk stay keyed by the real ids.
        Saved, so a link keeps working; ids for newly scanned students and files are added as needed.
        """
        path = self.exam_dir(exam.id) / "url_ids.json"
        with self._lock:
            try:
                mtime = path.stat().st_mtime_ns
            except FileNotFoundError:
                mtime = None
            cached = self._url_ids_cache.get(exam.id)
            saved = cached[1] if cached and cached[0] == mtime else _read_json(path)
            if not isinstance(saved, dict):
                saved = {}
            old_students, old_videos = saved.get("students") or {}, saved.get("videos") or {}
            # Students and files no longer in the folder keep their ids, in case they come back.
            ids = {"students": dict(old_students), "videos": {sid: dict(v) for sid, v in old_videos.items()}}
            for s in exam.students:
                ids["students"].setdefault(s["id"], secrets.token_hex(8))
                videos = ids["videos"].setdefault(s["id"], {})
                for rel in s["chunks"]:
                    videos.setdefault(rel, secrets.token_hex(8))
            if ids == saved:
                ids = saved
            else:
                _write_json(path, ids)
                mtime = path.stat().st_mtime_ns
            self._url_ids_cache[exam.id] = (mtime, ids)
            return ids

    # ---- chunk results & reports
    def load_chunk_results(self, exam_id: str, student: dict[str, Any]) -> dict[str, dict[str, Any]]:
        out = {}
        for rel in student["chunks"]:
            res = _read_json(self.chunk_result_path(exam_id, student["id"], rel))
            if res is not None:
                out[rel] = res
        return out

    def rebuild_student_report(self, exam: Exam, student: dict[str, Any]) -> dict[str, Any]:
        report = reporting.build_student_report(
            exam.to_dict(),
            student,
            self.load_chunk_results(exam.id, student),
            decision_hash(self.config, self.rules_path(exam.id).read_text()),
            self.config.incident_merge_intervals,
            self.config.gap_seconds,
        )
        _write_json(self.student_dir(exam.id, student["id"]) / "report.json", report)
        return report

    def student_report(self, exam: Exam, student: dict[str, Any], reviews: dict[str, Any] | None = None,
                       markers: dict[str, Any] | None = None) -> dict[str, Any]:
        path = self.student_dir(exam.id, student["id"]) / "report.json"
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError:
            # Not processed yet: build it anyway, so gaps known from the file names show up at once.
            report = self.rebuild_student_report(exam, student)
        else:
            cached = self._report_cache.get(str(path))
            if cached and cached[0] == mtime:
                report = cached[1]
            else:
                report = _read_json(path) or reporting.empty_report(student)
                self._report_cache[str(path)] = (mtime, report)
            if len(report["chunks"]) != len(student["chunks"]):
                report = self.rebuild_student_report(exam, student)  # folder rescanned since
        if markers is None:
            markers = self.markers(exam.id)
        mine = [m for m in markers.values() if m.get("student_id") == student["id"]]
        report = reporting.apply_markers(report, mine, exam.params.get("interval", 5))
        return reporting.apply_reviews(report, reviews if reviews is not None else self.reviews(exam.id))

    def all_student_reports(self, exam: Exam) -> list[dict[str, Any]]:
        reviews = self.reviews(exam.id)
        markers = self.markers(exam.id)
        return [self.student_report(exam, s, reviews, markers) for s in exam.students]

    # ---- reviews
    def reviews(self, exam_id: str) -> dict[str, Any]:
        return _read_json(self.exam_dir(exam_id) / "reviews.json", {}) or {}

    def set_review(self, exam_id: str, incident_id: str, student_id: str, verdict: str | None, note: str) -> dict | None:
        with self._lock:
            reviews = self.reviews(exam_id)
            if not verdict and not note.strip():
                reviews.pop(incident_id, None)
                entry = None
            else:
                entry = {"verdict": verdict, "note": note.strip(), "student_id": student_id, "updated_at": _now()}
                reviews[incident_id] = entry
            _write_json(self.exam_dir(exam_id) / "reviews.json", reviews)
            return entry

    # ---- markers (moments a reviewer tagged by hand)
    def markers(self, exam_id: str) -> dict[str, Any]:
        data = _read_json(self.exam_dir(exam_id) / "markers.json", {}) or {}
        if not isinstance(data, dict):
            return {}
        # The file may come from an imported zip: keep only well-formed entries.
        return {
            mid: {**m, "id": mid} for mid, m in data.items()
            if isinstance(m, dict) and isinstance(m.get("student_id"), str) and isinstance(m.get("chunk"), str)
            and isinstance(m.get("t"), (int, float)) and not isinstance(m.get("t"), bool) and m["t"] >= 0
            and isinstance(m.get("note", ""), str)
        }

    def add_marker(self, exam_id: str, student_id: str, chunk: str, t: float, severity: str, note: str) -> dict[str, Any]:
        with self._lock:
            markers = _read_json(self.exam_dir(exam_id) / "markers.json", {}) or {}
            mid = f"mark-{uuid.uuid4().hex[:12]}"
            now = _now()
            markers[mid] = {"student_id": student_id, "chunk": chunk, "t": round(float(t), 2),
                            "severity": severity, "note": note.strip(), "created_at": now, "updated_at": now}
            _write_json(self.exam_dir(exam_id) / "markers.json", markers)
            return {**markers[mid], "id": mid}

    def update_marker(self, exam_id: str, marker_id: str, severity: str | None, note: str | None) -> dict[str, Any] | None:
        with self._lock:
            markers = _read_json(self.exam_dir(exam_id) / "markers.json", {}) or {}
            m = markers.get(marker_id)
            if not isinstance(m, dict):
                return None
            if severity is not None:
                m["severity"] = severity
            if note is not None:
                m["note"] = note.strip()
            m["updated_at"] = _now()
            _write_json(self.exam_dir(exam_id) / "markers.json", markers)
            return {**m, "id": marker_id}

    def delete_marker(self, exam_id: str, marker_id: str) -> bool:
        with self._lock:
            markers = _read_json(self.exam_dir(exam_id) / "markers.json", {}) or {}
            if markers.pop(marker_id, None) is None:
                return False
            _write_json(self.exam_dir(exam_id) / "markers.json", markers)
            return True

    # ---- progress
    def progress(self, exam_id: str) -> dict[str, Any]:
        return _read_json(self.exam_dir(exam_id) / "progress.json", {}) or {}


class ExamRunner:
    """Processes every pending chunk of an exam with N parallel student workers.

    mode="process":    analyze chunks without a valid result (resume-safe)
    mode="reevaluate": re-apply the exam's current rules to already-analyzed chunks,
                       reusing stored vision observations (no vision model calls)
    """

    PROGRESS_FLUSH_SECONDS = 1.5

    def __init__(
        self,
        store: ExamStore,
        config: AppConfig,
        exam_id: str,
        mode: str = "process",
        on_event: Callable[[str], None] | None = None,
    ):
        if mode not in ("process", "reevaluate"):
            raise ValueError(f"Unknown mode: {mode}")
        self.store = store
        self.config = config
        self.exam_id = exam_id
        self.mode = mode
        self.on_event = on_event or (lambda msg: None)
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self._plock = threading.Lock()
        self._last_flush = 0.0
        self.progress: dict[str, Any] = {}
        self.fatal_error: str | None = None

    # ---- lifecycle
    def start(self) -> None:
        self.store.acquire_lock(self.exam_id)
        # Mark running before returning so API callers (and UI polling) see it immediately.
        self.store.update(self.exam_id, status=RUNNING, error=None)
        self.thread = threading.Thread(target=self._run_guarded, daemon=True, name=f"exam-{self.exam_id}")
        self.thread.start()

    def run_blocking(self) -> None:
        self.store.acquire_lock(self.exam_id)
        self._run_guarded()

    def stop(self) -> None:
        self.stop_event.set()

    def is_alive(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def _run_guarded(self) -> None:
        try:
            self._run()
        except Exception as exc:  # noqa: BLE001 - top-level thread boundary
            logger.exception("Exam %s runner crashed", self.exam_id)
            self.store.update(self.exam_id, status="failed", error=str(exc))
        finally:
            self.store.release_lock(self.exam_id)

    # ---- progress bookkeeping
    def _flush(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._last_flush < self.PROGRESS_FLUSH_SECONDS:
            return
        self._last_flush = now
        with self._plock:
            p = self.progress
            elapsed = now - p["started_ts"]
            p["elapsed_seconds"] = round(elapsed, 1)
            p["updated_at"] = _now()
            processed = p["chunks_processed_this_run"]
            remaining = p["chunks_total"] - p["chunks_done"] - p["chunks_failed"]
            p["eta_seconds"] = round(remaining * elapsed / processed) if processed and remaining > 0 else None
            snapshot = json.loads(json.dumps(p))
        _write_json(self.store.exam_dir(self.exam_id) / "progress.json", snapshot)

    def _set_student(self, sid: str, **fields: Any) -> None:
        with self._plock:
            self.progress["students"][sid].update(fields)
        self._flush()

    def _bump(self, **deltas: int) -> None:
        with self._plock:
            for k, v in deltas.items():
                self.progress[k] = self.progress.get(k, 0) + v

    def _record_error(self, student: dict[str, Any], rel: str, message: str) -> None:
        with self._plock:
            errs = self.progress.setdefault("errors", [])
            errs.append({"student": student["name"], "chunk": rel, "error": message, "at": _now()})
            del errs[:-50]

    # ---- main loop
    def _chunk_is_current(self, res: dict[str, Any] | None, exam: Exam) -> bool:
        if not res or res.get("error"):
            return False
        p = res.get("params", {})
        return (
            p.get("interval") == exam.params["interval"]
            and p.get("width") == exam.params["width"]
            and p.get("model") == self.config.model
            and p.get("prompt_version") == PROMPT_VERSION
        )

    def _run(self) -> None:
        exam = self.store.update(self.exam_id, status=RUNNING, error=None)
        rules_text = self.store.rules_path(exam.id).read_text()
        rhash = decision_hash(self.config, rules_text)

        students = [s for s in exam.students]
        self.progress = {
            "mode": self.mode,
            "running": True,
            "started_at": _now(),
            "started_ts": time.time(),
            "chunks_total": sum(len(s["chunks"]) for s in students),
            "chunks_done": 0,
            "chunks_failed": 0,
            "chunks_processed_this_run": 0,
            "vision_calls": 0,
            "resumed_frames": 0,
            "frames": 0,
            "students": {},
            "errors": [],
        }

        work: "queue.Queue[dict[str, Any]]" = queue.Queue()
        for s in students:
            results = self.store.load_chunk_results(exam.id, s)
            if self.mode == "process":
                done = sum(1 for rel in s["chunks"] if self._chunk_is_current(results.get(rel), exam))
            else:
                done = sum(1 for rel in s["chunks"] if results.get(rel, {}).get("rules_hash") == rhash
                           and not results[rel].get("error"))
            self.progress["chunks_done"] += done
            status = "no_recordings" if not s["chunks"] else ("done" if done == len(s["chunks"]) else "queued")
            self.progress["students"][s["id"]] = {
                "name": s["name"], "status": status, "chunks_done": done, "chunks_total": len(s["chunks"]),
                "errors": 0, "current": None,
            }
            if status == "queued":
                work.put(s)
        self._flush(force=True)
        self.on_event(
            f"{self.mode}: {len(students)} students, {self.progress['chunks_total']} chunks, "
            f"{self.progress['chunks_done']} already done"
        )

        cache = AnalysisCache(self.config.cache_dir)
        analyzer = VisionAnalyzer(self.config, cache)
        engine = RuleEngine(self.config, rules_path=self.store.rules_path(exam.id),
                            decision_cache=AnalysisCache(self.config.decisions_cache_dir))

        def worker() -> None:
            while not self.stop_event.is_set():
                try:
                    student = work.get_nowait()
                except queue.Empty:
                    return
                try:
                    self._process_student(exam, student, analyzer, engine, rules_text, rhash)
                except OllamaUnavailableError as exc:
                    self.fatal_error = str(exc)
                    self.stop_event.set()
                    self._set_student(student["id"], status="queued", current=None)
                except ProcessingCancelled:
                    self._set_student(student["id"], status="queued", current=None)

        n_workers = max(1, int(exam.params.get("workers") or self.config.workers))
        threads = [threading.Thread(target=worker, daemon=True, name=f"exam-{exam.id}-w{i}") for i in range(n_workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        with self._plock:
            self.progress["running"] = False
        self._flush(force=True)

        if self.fatal_error:
            self.store.update(exam.id, status="failed", error=self.fatal_error)
        elif self.stop_event.is_set():
            self.store.update(exam.id, status="paused", error=None)
        else:
            failed = self.progress["chunks_failed"]
            self.store.update(
                exam.id,
                status="completed",
                error=f"{failed} video file(s) could not be processed - see Processing tab" if failed else None,
            )
        self.on_event(f"finished: status={self.store.get(exam.id).status}")

    def _process_student(
        self,
        exam: Exam,
        student: dict[str, Any],
        analyzer: VisionAnalyzer,
        engine: RuleEngine,
        rules_text: str,
        rhash: str,
    ) -> None:
        sid = student["id"]
        self._set_student(sid, status="processing")
        folder = Path(student["folder"])
        n = len(student["chunks"])

        for index, rel in enumerate(student["chunks"]):
            if self.stop_event.is_set():
                raise ProcessingCancelled("Stopped by user")
            result_path = self.store.chunk_result_path(exam.id, sid, rel)
            existing = _read_json(result_path)

            if self.mode == "process" and self._chunk_is_current(existing, exam):
                continue
            if self.mode == "reevaluate":
                if not existing or existing.get("error") or existing.get("rules_hash") == rhash:
                    continue

            self._set_student(sid, current={"chunk": rel, "index": index, "of": n, "stage": "extracting",
                                            "frame": 0, "frames": 0})
            started = time.time()
            try:
                if self.mode == "process":
                    result = self._analyze_chunk(exam, student, folder / rel, index, analyzer, engine, rules_text,
                                                 rel=rel)
                else:
                    result = self._reevaluate_chunk(existing, engine, rules_text)
                result.update({"chunk": rel, "rules_hash": rhash, "processed_at": _now(),
                               "processing_seconds": round(time.time() - started, 1)})
                _write_json(result_path, result)
                self.store.chunk_checkpoint_path(exam.id, sid, rel).unlink(missing_ok=True)
                self._bump(resumed_frames=result.get("resumed_frames", 0) if self.mode == "process" else 0,
                           chunks_done=1, chunks_processed_this_run=1,
                           vision_calls=result.get("vision_calls", 0) if self.mode == "process" else 0,
                           frames=len(result.get("frames", [])))
                with self._plock:
                    self.progress["students"][sid]["chunks_done"] += 1
            except (ProcessingCancelled, OllamaUnavailableError):
                raise
            except Exception as exc:  # noqa: BLE001 - one bad video must not stop the class
                logger.warning("Exam %s: %s / %s failed: %s", exam.id, student["name"], rel, exc)
                _write_json(result_path, {"chunk": rel, "error": str(exc), "processed_at": _now(),
                                          "params": self._params(exam)})
                self.store.chunk_checkpoint_path(exam.id, sid, rel).unlink(missing_ok=True)
                self._record_error(student, rel, str(exc))
                self._bump(chunks_failed=1, chunks_processed_this_run=1)
                with self._plock:
                    self.progress["students"][sid]["errors"] += 1
            self.store.rebuild_student_report(exam, student)
            self._flush()

        self.store.rebuild_student_report(exam, student)
        errors = self.progress["students"][sid]["errors"]
        self._set_student(sid, status="error" if errors else "done", current=None)

    def _params(self, exam: Exam) -> dict[str, Any]:
        return {"interval": exam.params["interval"], "width": exam.params["width"],
                "model": self.config.model, "prompt_version": PROMPT_VERSION}

    def _analyze_chunk(self, exam, student, video_path, index, analyzer, engine, rules_text, rel=None) -> dict[str, Any]:
        sid = student["id"]
        work_dir = self.store.exam_dir(exam.id) / "tmp" / f"{sid}-{index}"

        def on_progress(stage: str, cur: int, tot: int) -> None:
            with self._plock:
                current = self.progress["students"][sid].get("current") or {}
                current.update({"stage": stage, "frame": cur, "frames": tot})
                self.progress["students"][sid]["current"] = current
            self._flush()

        result = process_chunk(
            video_path, work_dir, exam.params["interval"], exam.params["width"], analyzer, engine, rules_text,
            on_progress=on_progress, should_stop=self.stop_event.is_set,
            checkpoint_path=self.store.chunk_checkpoint_path(exam.id, sid, rel) if rel else None,
            checkpoint_params=self._params(exam),
            # Parallel students share the CPU limit (examreview.cpu) for decoding video.
            decoder_threads=cpu.per_worker(int(exam.params.get("workers") or self.config.workers)),
        )
        result["params"] = self._params(exam)
        return result

    def _reevaluate_chunk(self, existing: dict[str, Any], engine: RuleEngine, rules_text: str) -> dict[str, Any]:
        frames = existing.get("frames", [])
        decisions = engine.evaluate_batch(
            [{"frame": str(i), "analysis": f.get("analysis", {})} for i, f in enumerate(frames)],
            rules_text=rules_text,
        )
        new_frames = [{**f, "decision": d["decision"]} for f, d in zip(frames, decisions)]
        return {**existing, "frames": new_frames}


class ExamManager:
    """Owns the runners started by this process (the web server)."""

    def __init__(self, store: ExamStore, config: AppConfig):
        self.store = store
        self.config = config
        self._runners: dict[str, ExamRunner] = {}
        self._lock = threading.Lock()

    def start(self, exam_id: str, mode: str = "process") -> None:
        with self._lock:
            existing = self._runners.get(exam_id)
            if existing and existing.is_alive():
                raise ExamReviewError("This exam is already being processed")
            runner = ExamRunner(self.store, self.config, exam_id, mode=mode,
                                on_event=lambda msg: logger.info("Exam %s %s", exam_id, msg))
            runner.start()
            self._runners[exam_id] = runner

    def stop(self, exam_id: str) -> bool:
        with self._lock:
            runner = self._runners.get(exam_id)
        if runner and runner.is_alive():
            runner.stop()
            return True
        pid = self.store.runner_pid(exam_id)
        if pid and pid != os.getpid():
            raise ExamReviewError(f"This exam is being processed by another process (pid {pid}, e.g. the CLI); "
                                  "stop it there with Ctrl-C.")
        return False
