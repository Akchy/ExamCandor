"""A stand-in for the AI model, to try the website without one: python -m examcandor worker --pretend

It takes real videos from the real queue, waits a few seconds for each, and makes up what it "saw". It never looks at what is
on the screen, so its flags mean nothing. Every flag says so. Never use it for an exam that counts."""

import random
import time
from pathlib import Path

from .flags import EVERY
from .method import LONGEST, BadVideo, Stopped, videos
from .recordings import is_video

SECONDS = (4, 12)  # how long one video takes
FLAGGED = 0.4      # the part of the videos in which something is "found"
SAYS = "Made-up flag, for trying the website. No AI model looked at this video."
APPS = [("chatgpt", "violation"), ("gemini", "violation"), ("whatsapp", "violation"), ("telegram", "suspicious"), ("email", "suspicious"),
        ("gdocs", "violation"), ("notion", "violation"), ("ai overview", "violation")]


class Pretend:
    def ready(self) -> bool:
        return True

    def check(self, video: Path, folder: Path, rules_text: str, blocked: str, stopped, threads: int) -> dict:
        if not is_video(video) or not 0 < (duration := videos.video_duration(video)) <= LONGEST:
            raise BadVideo
        dice = random.Random(video.stem)  # the same video always gets the same flags
        end = time.monotonic() + dice.uniform(*SECONDS)
        while time.monotonic() < end:
            if stopped():
                raise Stopped
            time.sleep(0.2)
        moments = {}
        if dice.random() < FLAGGED:
            for tag, severity in dice.sample(APPS, dice.choice((1, 1, 2))):
                for _ in range(dice.randint(1, 3)):  # seen this many times, each for a few frames
                    first = dice.randrange(int(duration // EVERY) + 1)
                    for n in range(first, first + dice.randint(1, 4)):
                        if n * EVERY < duration:
                            moments[n * EVERY] = {"t": n * EVERY, "severity": severity, "tag": tag, "rule": "Made up", "explanation": SAYS, "evidence": []}
        return {"duration": duration, "moments": list(moments.values())}
