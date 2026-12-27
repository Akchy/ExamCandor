"""The program that checks videos. It runs beside the website, and several videos at a time."""

import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from . import checking, exams, pictures
from .method import BadVideo, NoModel, Stopped
from .recordings import Files

BEAT = 10  # seconds
IDLE = 600  # seconds without work before the model is turned off, so that other programs can use the GPUs


class Worker:
    def __init__(self, pool, files: Files, method, at_once: int, threads: int = 1, switch=None):
        """switch(on): turns the model on or off. Without it, somebody else keeps the model running."""
        self.pool, self.files, self.method, self.at_once, self.threads = pool, files, method, at_once, threads
        self.switch, self.needed = switch, time.monotonic()
        self.jobs: dict[str, threading.Event] = {}  # {claim: set when it must stop}
        self.lock, self.quit, self.model_ok = threading.Lock(), threading.Event(), False
        with pool.connection() as c:
            exams.fill_blocked(c)

    def run(self) -> None:
        """Work until quit is set. Videos that were not finished go back to the queue."""
        heart = threading.Thread(target=self._heart, daemon=True)
        self.model_ok = self.method.ready()
        heart.start()
        with ThreadPoolExecutor(self.at_once) as slots:
            while not self.quit.is_set():
                job = None
                try:
                    if self.model_ok and len(self.jobs) < self.at_once and (job := checking.claim(self.pool)):
                        self._begin(job)
                        slots.submit(self.work, job)
                except Exception as exc:  # the database may come back
                    print("queue problem:", type(exc).__name__, flush=True)
                    self.quit.wait(BEAT)
                if not job:
                    self.quit.wait(1)
            self._stop_all()
        heart.join(BEAT * 2)

    def _begin(self, job: dict) -> None:
        with self.lock:
            self.jobs[job["claim"]] = threading.Event()

    def _stop_all(self, keep: set[str] = frozenset()) -> None:
        with self.lock:
            for claim, stop in self.jobs.items():
                if claim not in keep:
                    stop.set()

    def _heart(self) -> None:
        while not self.quit.wait(BEAT if self.model_ok else BEAT / 2):
            self.pulse()

    def pulse(self) -> None:
        try:
            self.model_ok = self.method.ready()
            with self.lock:
                claims = list(self.jobs)
            go_on = checking.beat(self.pool, claims, self.model_ok)
            with self.lock:
                stop = [self.jobs[c] for c in claims if c not in go_on and c in self.jobs]
            for s in stop:
                s.set()
            if self.switch:
                self._power()
        except Exception as exc:
            print("heartbeat problem:", type(exc).__name__, flush=True)

    def _power(self) -> None:
        if checking.wanted(self.pool):
            self.needed = time.monotonic()
            if not self.model_ok:
                self.switch(True)
        elif time.monotonic() - self.needed > IDLE:
            self.needed = time.monotonic()
            self.switch(False)

    def work(self, job: dict) -> None:
        stop = self.jobs[job["claim"]]
        exam = {"id": job["exam_id"], "source": job["source"]}
        video, work = self.files.video(exam, job), self.files.of(job["exam_id"]) / "work"
        # The method keeps its files under the video's name. In an admin's folder every student can have a "part1.mp4", and a name
        # can say who it is. So the method always sees the video under its code.
        link = work / (job["id"] + job["suffix"])
        try:
            if not video:
                checking.failed(self.pool, job, "The video file is missing or was changed.", final=True)
                return
            work.mkdir(parents=True, exist_ok=True)
            link.unlink(missing_ok=True)
            link.symlink_to(video.absolute())
            result = self.method.check(link, work, job["rules"], job["blocked"], job["every"],
                                       stop.is_set, self.threads)
            checking.done(self.pool, job, result)
            try:
                pictures.ahead(self.files, {**exam, "blocked": job["blocked"], "choices": None, "every": job["every"]}, {**job, "duration": result["duration"]},
                               [{**m, "video_id": job["id"]} for m in result["moments"]])
            except Exception as exc:  # the website makes them when they are asked for
                print(f"pictures of video {job['id']}: {type(exc).__name__}", flush=True)
        except Stopped:
            checking.give_back(self.pool, job)
        except BadVideo:
            checking.failed(self.pool, job, "The video could not be read.")
        except NoModel:
            # With the model running, this video is what it fails on. Counting the try stops it from coming back for ever.
            self.model_ok = self.method.ready()
            if self.model_ok:
                checking.failed(self.pool, job, "The AI model could not answer for this video.")
            else:
                checking.give_back(self.pool, job)
        except Exception as exc:
            # The message itself is left out: it could contain text from the student's screen.
            print(f"video {job['id']}: {type(exc).__name__}\n" + "".join(traceback.format_tb(exc.__traceback__)), flush=True)
            checking.failed(self.pool, job, f"Checking failed ({type(exc).__name__}).")
        finally:
            link.unlink(missing_ok=True)
            with self.lock:
                self.jobs.pop(job["claim"], None)

    def one(self) -> bool:
        """Take and check a single video, for tests."""
        job = checking.claim(self.pool)
        if job:
            self._begin(job)
            self.work(job)
        return bool(job)
