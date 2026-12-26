"""Frame extraction from an exam recording."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable, TypedDict

import cv2

from examreview.errors import VideoExtractionError

logger = logging.getLogger(__name__)


class Frame(TypedDict):
    frame: str
    path: str
    timestamp_seconds: float
    timestamp: str


def format_timestamp(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _open(video_path: str, threads: int = 0) -> "cv2.VideoCapture":
    """Open a video. threads > 0 caps the decoder's own threads (see examreview.cpu)."""
    if threads > 0:
        return cv2.VideoCapture(video_path, cv2.CAP_ANY, [cv2.CAP_PROP_N_THREADS, threads])
    return cv2.VideoCapture(video_path)


_EPS = 0.001  # seconds; timestamps are compared with this much slack


def _pos(cap) -> float:
    """Timestamp (s) of the frame just read. OpenCV reports the frame's real timestamp here."""
    return cap.get(cv2.CAP_PROP_POS_MSEC) / 1000


# Why frames are found by timestamp: most recordings have an uneven frame rate (a screen recorder
# writes fewer frames while the screen is still). OpenCV's jump to a time (CAP_PROP_POS_MSEC)
# counts frames, so it lands seconds away from the time asked for (measured: 21 of 100 jumps off
# by 2-16 s, 2 with no frame at all), while the browser plays by the real timestamps. So every
# frame is the one on screen at that moment: the last frame whose timestamp is not after it.

def _read_from_before(cap, t: float):
    """Jump to a little before t and read a frame whose timestamp is not after t.
    A jump can land late, so back off further until it lands early enough."""
    back = 3.0
    while True:
        start = max(0.0, t - back)
        if start <= 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        else:
            cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
        ok, frame = cap.read()
        if ok and (_pos(cap) <= t + _EPS or start <= 0):
            return frame, _pos(cap)  # (at the start: t is before the first frame, which is then shown)
        if start <= 0:
            raise VideoExtractionError(f"No frame at {t:.1f}s")
        back *= 3


def frame_at(cap, t: float):
    """The frame on screen at t, and its timestamp."""
    frame, pts = _read_from_before(cap, t)
    while cap.grab():
        p = _pos(cap)
        if p > t + _EPS:
            break
        ok, f = cap.retrieve()
        if ok:
            frame, pts = f, p
    return frame, pts


def extract_frames(
    video_path: str | Path,
    output_dir: str | Path,
    interval: int = 5,
    width: int = 1280,
    on_frame: Callable[[int, float], None] | None = None,
    threads: int = 0,
) -> list[Frame]:
    """Sample the frame on screen every `interval` seconds of `video_path` into `output_dir`.

    The video is read straight through (about as fast as jumping, and exact).
    Raises VideoExtractionError if the file cannot be opened or contains no frames.
    """
    video_path = str(video_path)
    output_dir = str(output_dir)
    os.makedirs(output_dir, exist_ok=True)

    if not os.path.exists(video_path):
        raise VideoExtractionError(f"Video file not found: {video_path}")

    cap = _open(video_path, threads)
    if not cap.isOpened():
        raise VideoExtractionError(f"Cannot open video (unsupported format or corrupt file): {video_path}")

    frames: list[Frame] = []

    def save(frame, t: float) -> None:
        h, w = frame.shape[:2]
        if w > width:
            frame = cv2.resize(frame, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
        name = f"frame_{len(frames):05d}.jpg"
        path = os.path.join(output_dir, name)
        cv2.imwrite(path, frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        frames.append(Frame(frame=name, path=path, timestamp_seconds=t, timestamp=format_timestamp(t)))
        logger.debug("%s --> %s", name, format_timestamp(t))
        if on_frame:
            on_frame(len(frames), duration)

    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)

        if not fps or fps <= 0 or not total_frames or total_frames <= 0:
            raise VideoExtractionError(
                f"Video has no readable frames or invalid frame rate: {video_path}"
            )

        duration = total_frames / fps
        logger.info("Video duration: %.1fs (%s)", duration, video_path)

        targets = [i * interval for i in range(int(duration // interval) + 1) if i * interval < duration]
        k = 0
        last = None  # the frame on screen so far
        while k < len(targets) and cap.grab():
            p = _pos(cap)
            while k < len(targets) and p > targets[k] + _EPS:
                if last is not None:
                    save(last, targets[k])  # the previous frame was still on screen at this time
                k += 1
            ok, f = cap.retrieve()
            if ok:
                last = f
        while k < len(targets) and last is not None:
            save(last, targets[k])  # the last frame stays on screen to the end
            k += 1
    finally:
        cap.release()

    if not frames:
        raise VideoExtractionError(f"No frames could be extracted from: {video_path}")

    logger.info("Extracted %d frames from %s", len(frames), video_path)
    return frames


def grab_frame_jpeg(video_path: str | Path, seconds: float, width: int = 640, quality: int = 80,
                    threads: int = 0) -> bytes:
    """Decode the frame on screen at `seconds` and return it as JPEG bytes.

    Used to render evidence thumbnails on demand from the original recording, so
    the batch pipeline doesn't have to keep hundreds of thousands of frames on disk.
    """
    cap = _open(str(video_path), threads)
    if not cap.isOpened():
        raise VideoExtractionError(f"Cannot open video: {video_path}")
    try:
        frame, _ = frame_at(cap, max(0.0, seconds))
    except VideoExtractionError:
        raise VideoExtractionError(f"No frame at {seconds:.1f}s in {video_path}")
    finally:
        cap.release()

    h, w = frame.shape[:2]
    if w > width:
        frame = cv2.resize(frame, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise VideoExtractionError("Could not encode frame as JPEG")
    return buf.tobytes()


def video_duration(video_path: str | Path) -> float:
    cap = cv2.VideoCapture(str(video_path))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        n = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        return float(n / fps) if fps and fps > 0 and n and n > 0 else 0.0
    finally:
        cap.release()
