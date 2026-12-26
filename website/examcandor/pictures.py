"""Small pictures of flagged moments, kept with the exam's files. They are made in advance, or else when first asked for."""

import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import flags, review
from .recordings import is_video

WIDTH = 320
makers = ThreadPoolExecutor(4, thread_name_prefix="picture")  # few, so that they never slow down the rest of the website


def path_for(files, exam_id: str, video: dict, t: float) -> Path:
    return files.of(exam_id) / "pictures" / f"{video['id']}-{t:g}.jpg"


def make(video: Path | None, t: float, target: Path) -> bool:
    """False if the video has no picture at that moment, for example because it is damaged."""
    if target.exists():
        return True
    if not video or not is_video(video):
        return False
    checker = str(Path(__file__).resolve().parents[2] / "checker")
    if checker not in sys.path:
        sys.path.append(checker)
    from examreview.errors import VideoExtractionError
    from examreview.video import grab_frame_jpeg
    try:
        data = grab_frame_jpeg(video, t, width=WIDTH, quality=75, threads=1)
    except VideoExtractionError:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)
    return True


def ahead(files, exam: dict, video: dict, moments: list[dict]) -> None:
    """Make the pictures that a video just checked will need."""
    found, _ = flags.group([{**video, "position": 1, "original": ""}], {video["id"]: moments}, exam)
    for t in {p["moments"][0]["t"] for f in found for p in f["pictures"]}:
        make(files.video(exam, video), t, path_for(files, exam["id"], video, t))


def all_of(pool, files) -> int:
    """Make every picture that is still missing. Returns how many there are now."""
    with pool.connection() as c:
        todo = [(e, p["moments"][0]["video_id"], p["moments"][0]["t"]) for e in c.execute("SELECT id, source FROM exams WHERE files = 'ready' AND deleted_at IS NULL").fetchall()
                for x in review.of_exam(c, e["id"]).values() for f in x["flags"] for p in f["pictures"]]
        videos = {v["id"]: v for v in c.execute("SELECT id, suffix, original, bytes FROM videos")}

    def one(job):
        exam, video, t = job[0], videos[job[1]], job[2]
        return make(files.video(exam, video), t, path_for(files, exam["id"], video, t))
    return sum(makers.map(one, todo))
