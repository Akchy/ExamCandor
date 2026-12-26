"""At most 80% of the computer's cores, whatever it has."""

import os

import pytest

from examreview import cpu, thumbs


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in (cpu._ENV, *cpu.THREAD_VARS):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("cores,want", [(36, 28), (8, 6), (4, 3), (2, 1), (1, 1)])
def test_share_of_cores(cores, want):
    assert cpu.allowed(cores) == want


def test_limit_pins_the_process_and_caps_thread_pools(monkeypatch):
    pinned = {}
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(10)), raising=False)
    monkeypatch.setattr(os, "sched_setaffinity", lambda pid, c: pinned.update(cores=set(c)), raising=False)
    assert cpu.limit() == 8 and pinned["cores"] == set(range(8))
    assert all(os.environ[name] == "8" for name in cpu.THREAD_VARS)
    assert cpu.cores() == 8


def test_limit_is_not_applied_twice(monkeypatch):
    # A child process (e.g. the server's reloader) inherits the limit instead of taking 80% of 80%.
    calls = []
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(10)), raising=False)
    monkeypatch.setattr(os, "sched_setaffinity", lambda pid, c: calls.append(c), raising=False)
    assert cpu.limit() == 8
    assert cpu.limit() == 8 and len(calls) == 1


def test_limit_works_without_pinning(monkeypatch):
    # Windows and macOS have no sched_setaffinity: the thread caps still apply.
    monkeypatch.delattr(os, "sched_setaffinity", raising=False)
    monkeypatch.delattr(os, "sched_getaffinity", raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 5)
    assert cpu.limit() == 4 and os.environ["OMP_NUM_THREADS"] == "4"


@pytest.mark.parametrize("cores,workers,want", [(28, 8, 3), (6, 4, 1), (3, 8, 1), (28, 2, 14)])
def test_decoder_threads_per_worker(monkeypatch, cores, workers, want):
    monkeypatch.setenv(cpu._ENV, str(cores))
    assert cpu.per_worker(workers) == want


@pytest.mark.parametrize("cores", [1, 3, 6, 28, 64])
def test_thumbnail_threads_stay_within_the_limit(monkeypatch, cores):
    monkeypatch.setenv(cpu._ENV, str(cores))
    maker = thumbs.ThumbMaker(lambda: None)
    assert maker.workers >= 1
    assert maker.workers * thumbs.DECODER_THREADS <= max(cores, thumbs.DECODER_THREADS)
