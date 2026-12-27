"""The checking method, behind one function, so that it can be replaced. Only the worker loads this file.

A method has:
  ready()  -> can the model be reached?
  check(video, folder, rules, blocked, every, stopped, threads) -> {"duration": seconds, "moments": [...]}, see checking.save
      every: seconds between two pictures. folder: where it may keep files; it is deleted with the exam. stopped(): should it give up now?
      Raises Stopped, NoModel, BadVideo, or anything else for a failed try.

This one is the old app's fixed copy in checker/, the method of the full run in December 2026.
"""

import logging
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

CHECKER = Path(__file__).resolve().parents[2] / "checker"
MODEL = os.environ.get("MODEL", "Qwen/Qwen3.6-35B-A3B-FP8")
HOSTS = os.environ.get("MODEL_HOSTS", "http://127.0.0.1:8000,http://127.0.0.1:8001")
os.environ.update(EXAMREVIEW_ENGINE="vllm", EXAMREVIEW_MODEL=MODEL, EXAMREVIEW_RULE_MODEL=MODEL,
                  EXAMREVIEW_VISION_HOSTS=HOSTS, OLLAMA_HOST=HOSTS.split(",")[0])
sys.path.insert(0, str(CHECKER))

import httpx  # noqa: E402
from examreview import cpu, engine, errors, pipeline, rules, video as videos, vision  # noqa: E402
from examreview.cache import AnalysisCache  # noqa: E402
from examreview.config import AppConfig  # noqa: E402

from .recordings import is_video  # noqa: E402

logging.getLogger("examreview").setLevel(logging.CRITICAL + 1)  # its messages can contain text from a student's screen
WIDTH = 1280
LONGEST = 6 * 3600  # seconds. A damaged or crafted file can claim years, and one picture is kept for every few seconds


def model_key() -> str:
    """The password of our model servers, so that other accounts on this computer cannot use them. models.sh makes it."""
    data = Path(os.environ.get("EXAMCANDOR_DATA", CHECKER.parent / "data"))
    path = data / "model.key"
    return os.environ.get("MODEL_KEY") or (path.read_text().strip() if path.exists() else "")


class OnlyOurs(httpx.HTTPTransport):
    """Every single request first checks who is listening, because a model can stop in the middle of a video."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if not ours(str(request.url)):
            raise httpx.ConnectError("the model is not running under this account")
        if key := model_key():
            request.headers["Authorization"] = f"Bearer {key}"
        return super().handle_request(request)


engine.client = lambda host, timeout: engine.VllmClient(host, timeout, transport=OnlyOurs())


class Stopped(Exception):
    pass


class NoModel(Exception):
    pass


class BadVideo(Exception):
    pass


def ours(host: str) -> bool:
    """On this computer, another account could listen on the model's port while the model is off, and would then be sent
    students' screens. So the program on that port must belong to this account."""
    url = urlsplit(host)
    if url.hostname not in ("127.0.0.1", "localhost"):
        return True
    rows = [line.split() for f in ("/proc/net/tcp", "/proc/net/tcp6") if os.path.exists(f) for line in open(f)]
    owners = {r[7] for r in rows if r[3] == "0A" and int(r[1].split(":")[1], 16) == url.port}  # 0A: listening
    return owners == {str(os.getuid())}


class Method:
    def ready(self) -> bool:
        for host in HOSTS.split(","):
            if not ours(host):
                continue
            try:
                if httpx.get(f"{host}/health", timeout=5).is_success:
                    return True
            except httpx.HTTPError:
                pass
        return False

    def check(self, video: Path, folder: Path, rules_text: str, blocked: str, every: int, stopped, threads: int) -> dict:
        if not is_video(video) or videos.video_duration(video) > LONGEST:
            raise BadVideo
        config = AppConfig(data_dir=folder, frame_interval=every, frame_width=WIDTH)
        config.cache_dir.mkdir(parents=True, exist_ok=True)
        config.decisions_cache_dir.mkdir(parents=True, exist_ok=True)
        judge = rules.RuleEngine(config, decision_cache=AnalysisCache(config.decisions_cache_dir))
        judge.blocklist = rules.parse_blocklist(blocked)
        judge.blocklist_key = "|".join(f"{t}:{term}" for t, term, _ in judge.blocklist)
        begun = folder / "begun" / f"{video.stem}.json"  # frames already looked at, if a try is stopped
        try:
            result = pipeline.process_chunk(
                video, folder / "frames" / video.stem, every, WIDTH,
                vision.VisionAnalyzer(config, AnalysisCache(config.cache_dir)), judge, rules_text, should_stop=stopped,
                checkpoint_path=begun, checkpoint_params={"model": MODEL, "prompt": vision.PROMPT_VERSION, "every": every,
                                                          "width": WIDTH}, decoder_threads=threads)
        except errors.ProcessingCancelled:
            raise Stopped from None
        except errors.OllamaUnavailableError:
            raise NoModel from None
        except errors.VideoExtractionError:
            raise BadVideo from None
        begun.unlink(missing_ok=True)
        return {"duration": result["duration"], "moments": moments(result["frames"])}


def moments(frames: list[dict]) -> list[dict]:
    """The flagged frames of one video, in the website's words."""
    out = []
    for f in frames:
        d = f.get("decision") or {}
        severity = d.get("classification", "normal")
        if severity != "normal":
            out.append({"t": f["t"], "severity": "violation" if severity == "violation" else "suspicious",
                        "tag": d.get("tag") or "flagged", "rule": d.get("rule"), "explanation": d.get("explanation"),
                        "evidence": d.get("evidence") or []})
    return out


limit_cpu, threads_each = cpu.limit, cpu.per_worker  # at most 80% of the cores (the user, 13 December 2026)
