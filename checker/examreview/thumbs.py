"""Evidence thumbnails: cut from the recordings and kept in the exam's thumbs/ folder.

Exports leave thumbnails out (they are most of an export's size). After an import, a background
job makes every card thumbnail again. Pages never wait for one: a missing thumbnail is queued
ahead of the job and a placeholder is sent, which the page swaps for the real image when ready.
The job can be paused and resumed, and deleting an exam cancels its work. Worker threads exit
when there is nothing to do, so an idle server holds none.

Hovering the video's seek bar shows a picture of that moment. Those pictures are temporary: they
live in previews/<one folder per recording file>/, apart from the evidence thumbnails, and a file's
folder is deleted when the video switches to another file, or when nobody has hovered that file
for PREVIEW_IDLE_SECONDS. Where an evidence thumbnail exists for the moment, it is used instead.
"""

from __future__ import annotations

import hashlib
import heapq
import itertools
import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any

from examreview import cpu
from examreview.errors import ExamReviewError
from examreview.video import grab_frame_jpeg

log = logging.getLogger(__name__)

CARD_WIDTH = 480
DECODER_THREADS = 2  # per thumbnail; workers x this stays within the CPU limit (examreview.cpu)
PENDING_FLAG = "thumbs_pending"  # in an exam's folder while its thumbnails are still being made

# A 1x1 transparent GIF: the page knows a thumbnail isn't ready when the image is this small.
PLACEHOLDER_GIF = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c000000000100010000020144003b")

PREVIEW_DIR = "previews"
PREVIEW_WIDTH = 320
PREVIEW_IDLE_SECONDS = 60.0  # a file's hover pictures are deleted after 1 minute without hovering
PREVIEW_SWEEP_SECONDS = 15.0  # how often that is checked, while any hover pictures exist
MAX_PREVIEWS_PER_FILE = 2000

_URGENT, _PREVIEW, _BACKGROUND = 0, 1, 2
IDLE_SECONDS = 3.0  # a worker with nothing to do for this long exits
CANCEL_WAIT_SECONDS = 15.0  # deleting an exam waits at most this long for thumbnails being made


def thumb_width(w: int) -> int:
    return 1280 if w > CARD_WIDTH else CARD_WIDTH


def thumb_path(exam_dir: Path, student_id: str, rel: str, t: float, width: int) -> Path:
    key = hashlib.sha1(f"{student_id}|{rel}|{t:.2f}|{width}".encode()).hexdigest()
    return exam_dir / "thumbs" / f"{key}.jpg"


def preview_dir(exam_dir: Path, student_id: str, rel: str) -> Path:
    return exam_dir / PREVIEW_DIR / hashlib.sha1(f"{student_id}|{rel}".encode()).hexdigest()[:16]


def preview_path(folder: Path, t: float) -> Path:
    return folder / f"{t:.2f}.jpg"


def make_thumb(video: Path, t: float, width: int, out: Path) -> None:
    """The folder must exist already: if it was deleted meanwhile (exam deleted, hover pictures
    released), this fails instead of bringing it back."""
    data = grab_frame_jpeg(video, t, width, threads=DECODER_THREADS)
    tmp = out.with_name(f".{out.name}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, out)  # never serve a half-written file


class _Job:
    def __init__(self, paused: bool = False) -> None:
        self.total = 0  # thumbnails the background job set out to make
        self.done = 0
        self.failed = 0
        self.planned = False  # False while still working out which thumbnails are missing
        self.paused = paused
        self.gen = 0  # bumped on resume, so an older planning thread knows it's out of date


class ThumbMaker:
    """Makes thumbnails on a few worker threads, urgent requests from pages first."""

    @property
    def store(self):
        return self._get_store()

    def __init__(self, get_store, workers: int | None = None) -> None:
        # Measured with 2 decoder threads each: 14 workers ~20 thumbnails/s on ~14 cores; more gains little.
        workers = workers or max(1, min(14, cpu.cores() // DECODER_THREADS))
        self._get_store = get_store  # a function, so tests can swap the store
        self.workers = workers
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)  # new work, or a thumbnail finished
        self._heap: list[tuple[int, int, Path]] = []
        self._tasks: dict[Path, dict[str, Any]] = {}  # queued or being made, by output path
        self._failed: set[Path] = set()
        self._jobs: dict[str, _Job] = {}
        self._busy: dict[str, int] = {}  # thumbnails being made right now, by exam
        self._cancelled: set[str] = set()  # deleted exams
        self._seq = itertools.count()
        self._threads: list[threading.Thread] = []
        self._previews: dict[Path, tuple[str, float]] = {}  # hover-picture folder -> (exam, last hovered)
        self._preview_exams: set[str] = set()  # exams whose leftover hover pictures were cleared
        self._sweeper: threading.Timer | None = None

    # ---- queue (all of these with the lock held)
    def _ensure_threads(self) -> None:
        self._threads = [t for t in self._threads if t.is_alive()]
        while len(self._threads) < self.workers:
            t = threading.Thread(target=self._work, name="thumbs", daemon=True)
            self._threads.append(t)
            t.start()

    def _push(self, out: Path, task: dict[str, Any], priority: int) -> None:
        """Queue a thumbnail. A queued one asked for urgently moves to the front."""
        known = self._tasks.get(out)
        if known:
            if priority < known["priority"] and not known.get("started"):
                known["priority"] = priority
                heapq.heappush(self._heap, (priority, next(self._seq), out))
            known["job"] = known.get("job") or task.get("job", False)
            return
        task["priority"] = priority
        self._tasks[out] = task
        heapq.heappush(self._heap, (priority, next(self._seq), out))
        self._wake.notify()

    def _next(self) -> Path | None:
        """The next thumbnail to make, waiting a little for one; None means this worker should exit."""
        deadline = time.monotonic() + IDLE_SECONDS
        while True:
            while self._heap:
                priority, _, out = heapq.heappop(self._heap)
                task = self._tasks.get(out)
                if task and not task.get("started") and task["priority"] == priority:
                    return out
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self._wake.wait(left)

    def _work(self) -> None:
        me = threading.current_thread()
        while True:
            with self._lock:
                out = self._next()
                if out is None:
                    self._threads = [t for t in self._threads if t is not me]  # nothing to do: free the thread
                    return
                task = self._tasks[out]
                task["started"] = True
                exam_id = task["exam"]
                self._busy[exam_id] = self._busy.get(exam_id, 0) + 1
            ok = True
            if not out.exists():
                try:
                    make_thumb(task["video"], task["t"], task["width"], out)
                except (ExamReviewError, OSError) as exc:
                    ok = False
                    log.info("Thumbnail failed: %s", exc)
                except Exception:  # noqa: BLE001 - a bad file must not stop the worker
                    ok = False
                    log.exception("Thumbnail failed")
            with self._lock:
                self._tasks.pop(out, None)
                self._busy[exam_id] -= 1
                self._wake.notify_all()  # a delete may be waiting for this
                if exam_id in self._cancelled or not out.parent.exists():
                    continue  # its exam or hover pictures were deleted meanwhile: not a real failure
                if not ok:
                    self._failed.add(out)
                job = self._jobs.get(exam_id)
                if job and task.get("job"):
                    job.done += ok
                    job.failed += not ok
                    if job.planned and not job.paused and job.done + job.failed >= job.total:
                        self._finish(exam_id)

    def _finish(self, exam_id: str) -> None:
        self._jobs.pop(exam_id, None)
        try:
            (self.store.exam_dir(exam_id) / PENDING_FLAG).unlink()
        except FileNotFoundError:
            pass

    def _drop_folder(self, folder: Path) -> None:
        """Take thumbnails for one folder that haven't started off the queue."""
        for out, task in list(self._tasks.items()):
            if out.parent == folder and not task.get("started"):
                del self._tasks[out]

    def _drop_queued(self, exam_id: str, keep_urgent: bool) -> None:
        """Take an exam's thumbnails that haven't started off the queue."""
        for out, task in list(self._tasks.items()):
            if task["exam"] != exam_id or task.get("started"):
                continue
            if keep_urgent and task["priority"] == _URGENT:
                task["job"] = False  # a page is waiting for it; it no longer counts for the job
            else:
                del self._tasks[out]  # its heap entry is skipped as stale

    # ---- pages
    def request(self, exam_id: str, video: Path, t: float, width: int, out: Path) -> str:
        """'ready', 'failed' or 'pending' (queued ahead of the background job)."""
        if out.exists():
            return "ready"
        with self._lock:
            if out in self._failed or exam_id in self._cancelled:
                return "failed"
            out.parent.mkdir(parents=True, exist_ok=True)
            self._push(out, {"exam": exam_id, "video": video, "t": t, "width": width}, _URGENT)
            self._ensure_threads()
        return "pending"

    def forget_failures(self) -> None:
        with self._lock:
            self._failed.clear()

    # ---- background job for a whole exam
    def wanted(self, exam) -> list[tuple[Path, float, Path]]:
        """(video, t, output) for every card thumbnail of every student, missing ones only."""
        exam_dir = self.store.exam_dir(exam.id)
        out, seen = [], set()
        for student, report in zip(exam.students, self.store.all_student_reports(exam)):
            for inc in report.get("incidents", []):
                for f in inc.get("key_frames", []):
                    rel = f.get("chunk")
                    if not rel or rel not in student["chunks"]:
                        continue
                    path = thumb_path(exam_dir, student["id"], rel, f["t"], CARD_WIDTH)
                    if path in seen or path.exists():
                        continue
                    seen.add(path)
                    out.append((Path(student["folder"]) / rel, f["t"], path))
        return out

    def _write_flag(self, exam_id: str, paused: bool) -> None:
        try:
            (self.store.exam_dir(exam_id) / PENDING_FLAG).write_text("paused" if paused else "")
        except FileNotFoundError:
            pass  # the exam was deleted

    def start(self, exam, paused: bool = False) -> None:
        """Make all of the exam's missing card thumbnails in the background. Returns at once:
        finding what's missing means reading every student's report, so that happens on a thread too."""
        with self._lock:
            self._cancelled.discard(exam.id)
            if exam.id in self._jobs:
                return
            job = self._jobs[exam.id] = _Job(paused)  # shows as active while the reports are read
            gen = job.gen
        self._write_flag(exam.id, paused)
        threading.Thread(target=self._plan, args=(exam, gen), name="thumbs-plan", daemon=True).start()

    def _plan(self, exam, gen: int) -> None:
        try:
            todo = self.wanted(exam)
        except Exception:  # noqa: BLE001
            log.exception("Could not list the thumbnails for exam %s", exam.id)
            todo = []
        with self._lock:
            job = self._jobs.get(exam.id)
            if job is None or job.gen != gen:
                return  # deleted, or resumed again since
            todo = [item for item in todo if item[2] not in self._failed]
            job.total = job.done + job.failed + len(todo)
            job.planned = True
            if job.paused:
                return  # paused before a restart: count what's left, make nothing yet
            if todo:
                todo[0][2].parent.mkdir(parents=True, exist_ok=True)
            for video, t, path in todo:
                self._push(path, {"exam": exam.id, "video": video, "t": t, "width": CARD_WIDTH, "job": True},
                           _BACKGROUND)
            if not todo:
                self._finish(exam.id)
            else:
                self._ensure_threads()

    def resume_if_pending(self, exam) -> None:
        """Pick up a job that a server restart interrupted, paused if it was paused."""
        if exam.id in self._jobs:
            return
        flag = self.store.exam_dir(exam.id) / PENDING_FLAG
        try:
            paused = flag.read_text().strip() == "paused"
        except FileNotFoundError:
            return
        self.start(exam, paused=paused)

    def pause(self, exam_id: str) -> None:
        """Stop making the exam's thumbnails in the background. Ones being made finish (a moment);
        cards a page is waiting for are still made."""
        with self._lock:
            job = self._jobs.get(exam_id)
            if not job or job.paused:
                return
            job.paused = True
            self._drop_queued(exam_id, keep_urgent=True)
        self._write_flag(exam_id, True)

    def resume(self, exam) -> None:
        with self._lock:
            job = self._jobs.get(exam.id)
            if job and job.paused:
                job.paused = False
                job.planned = False
                job.gen += 1
                gen = job.gen
            else:
                job = None
        if job is None:
            self.resume_if_pending(exam)  # e.g. paused, then the server restarted
            with self._lock:
                job = self._jobs.get(exam.id)
            if job and job.paused:
                self.resume(exam)
            return
        self._write_flag(exam.id, False)
        threading.Thread(target=self._plan, args=(exam, gen), name="thumbs-plan", daemon=True).start()

    def cancel(self, exam_id: str) -> None:
        """The exam is being deleted: drop all its work and wait for thumbnails being made to finish,
        so nothing writes into its folder afterwards."""
        with self._lock:
            self._cancelled.add(exam_id)
            self._jobs.pop(exam_id, None)
            self._drop_queued(exam_id, keep_urgent=False)
            for folder, (owner, _) in list(self._previews.items()):
                if owner == exam_id:
                    del self._previews[folder]
            deadline = time.monotonic() + CANCEL_WAIT_SECONDS
            while self._busy.get(exam_id) and time.monotonic() < deadline:
                self._wake.wait(deadline - time.monotonic())
            if not self._busy.get(exam_id):
                self._busy.pop(exam_id, None)

    def uncancel(self, exam_id: str) -> None:
        """The delete didn't happen after all."""
        with self._lock:
            self._cancelled.discard(exam_id)

    # ---- hover pictures for the video's seek bar
    def _use_preview_folder(self, exam_id: str, folder: Path) -> None:
        """Note that a file's hover pictures are in use (lock held). The first time an exam is seen,
        hover pictures left from before a restart are deleted."""
        if exam_id not in self._preview_exams:
            self._preview_exams.add(exam_id)
            root = folder.parent
            for old in root.iterdir() if root.is_dir() else []:
                if old != folder and old not in self._previews:
                    shutil.rmtree(old, ignore_errors=True)
        self._previews[folder] = (exam_id, time.monotonic())
        folder.mkdir(parents=True, exist_ok=True)
        if self._sweeper is None:
            self._sweeper = threading.Timer(PREVIEW_SWEEP_SECONDS, self.sweep_previews)
            self._sweeper.daemon = True
            self._sweeper.start()

    def preview(self, exam_id: str, video: Path, t: float, folder: Path) -> tuple[str, Path]:
        """('ready' | 'pending' | 'failed', picture path) for one hover picture."""
        out = preview_path(folder, t)
        with self._lock:
            if exam_id in self._cancelled:
                return "failed", out
            self._use_preview_folder(exam_id, folder)
            if out.exists():
                return "ready", out
            if out in self._failed:
                return "failed", out
            self._push(out, {"exam": exam_id, "video": video, "t": t, "width": PREVIEW_WIDTH}, _URGENT)
            self._ensure_threads()
        return "pending", out

    def prepare_previews(self, exam_id: str, video: Path, times: list[float], folder: Path,
                         skip=lambda t: False) -> int:
        """Make all of a file's hover pictures, behind ones a page is waiting for but ahead of an
        import's thumbnails. `skip(t)` says a moment already has an evidence thumbnail."""
        queued = 0
        with self._lock:
            if exam_id in self._cancelled:
                return 0
            self._use_preview_folder(exam_id, folder)
            for t in times[:MAX_PREVIEWS_PER_FILE]:
                out = preview_path(folder, t)
                if out.exists() or out in self._failed or skip(t):
                    continue
                self._push(out, {"exam": exam_id, "video": video, "t": t, "width": PREVIEW_WIDTH}, _PREVIEW)
                queued += 1
            if queued:
                self._ensure_threads()
        return queued

    def release_previews(self, folder: Path) -> None:
        """The video moved on from this file: delete its hover pictures."""
        with self._lock:
            self._previews.pop(folder, None)
            self._drop_folder(folder)
        shutil.rmtree(folder, ignore_errors=True)

    def sweep_previews(self) -> None:
        """Delete the hover pictures of files nobody has hovered for PREVIEW_IDLE_SECONDS.
        Runs on a timer while any hover pictures exist."""
        now = time.monotonic()
        with self._lock:
            old = [f for f, (_, used) in self._previews.items() if now - used >= PREVIEW_IDLE_SECONDS]
            for folder in old:
                del self._previews[folder]
                self._drop_folder(folder)
            self._sweeper = None
            if self._previews:
                self._sweeper = threading.Timer(PREVIEW_SWEEP_SECONDS, self.sweep_previews)
                self._sweeper.daemon = True
                self._sweeper.start()
        for folder in old:
            shutil.rmtree(folder, ignore_errors=True)

    def preview_folders(self) -> list[Path]:
        with self._lock:
            return list(self._previews)

    def thread_count(self) -> int:
        with self._lock:
            self._threads = [t for t in self._threads if t.is_alive()]
            return len(self._threads)

    def status(self, exam_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(exam_id)
            if not job:
                return {"active": False, "paused": False, "planned": True, "total": 0, "remaining": 0, "failed": 0}
            return {"active": True, "paused": job.paused, "planned": job.planned, "total": job.total,
                    "remaining": max(0, job.total - job.done - job.failed), "failed": job.failed}
