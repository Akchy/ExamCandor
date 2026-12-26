"""Frames are found by their real timestamps, not by OpenCV's frame-counting jumps.

Most recordings have an uneven frame rate, and OpenCV's jump to a time lands seconds late or
finds nothing; the browser plays by timestamps. These tests use a fake video that behaves so.
"""

import numpy as np
import pytest

from examreview import video
from examreview.errors import VideoExtractionError

import cv2

# Frames thick at first, then sparse (a still screen): timestamps in seconds.
PTS = [i * 0.1 for i in range(100)] + [10 + i * 2.0 for i in range(46)]  # 0..9.9 then 10..100


class FakeCap:
    """Decodes frame i as an image filled with value i. Jumps count frames at the average rate,
    so they land late; jumps past the 80% mark find nothing, as seen in real files."""

    def __init__(self):
        self.i = -1
        self.fps = len(PTS) / (PTS[-1] + 2.0)

    def isOpened(self):
        return True

    def get(self, prop):
        if prop == cv2.CAP_PROP_POS_MSEC:
            return PTS[self.i] * 1000
        if prop == cv2.CAP_PROP_FPS:
            return self.fps
        if prop == cv2.CAP_PROP_FRAME_COUNT:
            return len(PTS)
        raise AssertionError(prop)

    def set(self, prop, value):
        if prop == cv2.CAP_PROP_POS_FRAMES:
            self.i = int(value) - 1
        elif prop == cv2.CAP_PROP_POS_MSEC:
            n = int(value / 1000 * self.fps)
            self.i = n - 1 if n < 0.8 * len(PTS) else len(PTS)
        return True

    def grab(self):
        self.i += 1
        return self.i < len(PTS)

    def retrieve(self):
        return True, np.full((90, 160, 3), self.i, np.uint8)

    def read(self):
        return self.retrieve() if self.grab() else (False, None)

    def release(self):
        pass


@pytest.fixture(autouse=True)
def fake_video(monkeypatch):
    monkeypatch.setattr(video, "_open", lambda path, threads=0: FakeCap())


def shown_at(t):
    """Index of the frame on screen at t: the last one whose timestamp is not after t."""
    return max(i for i, p in enumerate(PTS) if p <= t + 1e-9)


def test_the_old_jump_really_is_wrong_on_this_fake():
    cap = FakeCap()
    cap.set(cv2.CAP_PROP_POS_MSEC, 30_000)
    cap.read()
    assert abs(PTS[cap.i] - 30) > 5


@pytest.mark.parametrize("t", [0, 0.05, 3.33, 9.95, 10, 11, 30, 31.9, 77, 99, 100, 105])
def test_frame_at_returns_what_is_on_screen(t):
    frame, pts = video.frame_at(FakeCap(), t)
    want = shown_at(t)
    assert frame[0, 0, 0] == want and pts == pytest.approx(PTS[want])


def test_extract_frames_samples_what_is_on_screen(tmp_path):
    # extract_frames checks the file exists; give it one.
    f = tmp_path / "x.mp4"
    f.write_bytes(b"")
    frames = video.extract_frames(f, tmp_path / "out", interval=5, width=1280)
    times = [fr["timestamp_seconds"] for fr in frames]
    assert times == [i * 5 for i in range(len(times))] and times[-1] >= 95
    for fr in frames:
        img = cv2.imread(fr["path"])
        assert abs(int(img[0, 0, 0]) - shown_at(fr["timestamp_seconds"])) <= 1  # JPEG rounding


def test_grab_frame_jpeg_near_the_end_where_jumps_fail(tmp_path):
    data = video.grab_frame_jpeg("x.mp4", 95, width=160)
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    assert abs(int(img[0, 0]) - shown_at(95)) <= 1


def test_no_frames_at_all_is_an_error(monkeypatch):
    class Empty(FakeCap):
        def grab(self):
            return False
    monkeypatch.setattr(video, "_open", lambda path, threads=0: Empty())
    with pytest.raises(VideoExtractionError):
        video.grab_frame_jpeg("x.mp4", 5)
