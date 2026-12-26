"""Use at most 80% of the computer's cores (the user, 13 December 2026).

Other machines may have far fewer cores than this one, so the share is taken of whatever is there.
On Linux the process is pinned to that many cores, which holds every thread it starts, analysis,
thumbnails and the video decoder's own threads alike. Elsewhere (Windows, macOS) pinning isn't
available, so the thread counts are capped instead: the libraries' thread pools, and each video's
decoder threads, which OpenCV's own limit does not cover (measured: 8 thumbnail threads with default
decoders kept ~14 cores busy; with 1 decoder thread each, ~8).
"""

from __future__ import annotations

import os

SHARE = 0.8
THREAD_VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")
_ENV = "EXAMREVIEW_CPU_CORES"  # set once limited; inherited by child processes so they don't shrink it again


def allowed(cores: int) -> int:
    return max(1, int(cores * SHARE))


def cores() -> int:
    """How many cores this process may use."""
    try:
        return max(1, int(os.environ[_ENV]))
    except (KeyError, ValueError):
        return allowed(os.cpu_count() or 1)


def limit() -> int:
    """Apply the limit to this process and return the number of cores it may use.
    Call it at startup, before analysis or thumbnails begin."""
    if _ENV in os.environ:
        n = cores()  # already done, e.g. by the parent process
    elif hasattr(os, "sched_getaffinity") and hasattr(os, "sched_setaffinity"):
        mine = sorted(os.sched_getaffinity(0))
        n = allowed(len(mine))
        os.sched_setaffinity(0, mine[:n])
    else:
        n = allowed(os.cpu_count() or 1)
    os.environ[_ENV] = str(n)
    for name in THREAD_VARS:
        os.environ.setdefault(name, str(n))
    try:
        import cv2
        cv2.setNumThreads(n)
    except ImportError:
        pass
    return n


def per_worker(workers: int) -> int:
    """Decoder threads each of `workers` parallel workers may use, so together they stay within the limit."""
    return max(1, cores() // max(1, workers))
