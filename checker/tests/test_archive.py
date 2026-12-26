import errno
import json
import zipfile
from datetime import date

import pytest

from examreview import archive
from examreview.archive import ImportResult, export_exam, export_filename, import_exam, imported_name
from examreview.config import AppConfig
from examreview.errors import ExamReviewError
from examreview.exams import ExamStore

TODAY = date(2026, 12, 9)


@pytest.fixture
def store_exam(tmp_path):
    config = AppConfig(data_dir=tmp_path / "data", rules_path=tmp_path / "rules.txt")
    config.rules_path.write_text("No phones.")
    config.ensure_dirs()
    root = tmp_path / "recordings"
    (root / "Alice").mkdir(parents=True)
    (root / "Alice" / "c1.mp4").write_bytes(b"video")
    store = ExamStore(config)
    exam = store.create("Full Run", str(root), 10, 640, 1, None)
    d = store.exam_dir(exam.id)
    (d / "reviews.json").write_text(json.dumps({"i1": {"verdict": "violation"}}))
    (d / "students" / "alice").mkdir(parents=True)
    (d / "students" / "alice" / "report.json").write_text('{"incidents": []}')
    (d / "thumbs").mkdir()
    (d / "thumbs" / "x.jpg").write_bytes(b"\xff\xd8jpg")
    (d / "tmp").mkdir()
    (d / "tmp" / "junk").write_text("junk")
    (d / "runner.lock").write_text("999999999")
    return store, exam


def _snapshot(store):
    return sorted(p.name for p in store.base.iterdir())


def _rewrite(src, dest, mutate):
    """Copy zip src to dest, letting mutate(name, data) -> data | None change/drop entries."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w") as zout:
        for info in zin.infolist():
            data = mutate(info.filename, zin.read(info))
            if data is not None:
                zout.writestr(info.filename, data)


def _exported(store, exam, tmp_path):
    dest = tmp_path / "out.zip"
    export_exam(store, exam.id, dest)
    return dest


def test_roundtrip_creates_new_labelled_exam(store_exam, tmp_path):
    store, exam = store_exam
    before = (store.exam_dir(exam.id) / "exam.json").read_bytes()
    res = import_exam(store, _exported(store, exam, tmp_path), today=TODAY)
    assert isinstance(res, ImportResult)
    new = res.exam
    assert new.id != exam.id
    assert new.name == "Full Run (imported 9 Dec 2026)"
    old_d, new_d = store.exam_dir(exam.id), store.exam_dir(new.id)
    for rel in ("reviews.json", "students/alice/report.json"):
        assert (new_d / rel).read_bytes() == (old_d / rel).read_bytes()
    assert not (new_d / "thumbs").exists()  # left out of exports; remade after import
    assert new.imported_from["exam_id"] == exam.id
    assert new.imported_from["name"] == "Full Run"
    assert (old_d / "exam.json").read_bytes() == before
    assert store.get(new.id).imported_from == new.imported_from
    assert res.recordings_missing is False


def test_export_excludes_tmp_and_lock(store_exam, tmp_path):
    store, exam = store_exam
    names = zipfile.ZipFile(_exported(store, exam, tmp_path)).namelist()
    assert "manifest.json" in names and "exam.json" in names
    assert not any(n.startswith("tmp/") for n in names)
    assert "runner.lock" not in names
    d = store.exam_dir(exam.id)
    (d / ".exam.json.123.tmp").write_text("partial")
    (d / "students" / "alice" / ".report.json.9.tmp").write_text("partial")
    names = zipfile.ZipFile(_exported(store, exam, tmp_path)).namelist()
    assert not any(n.rsplit("/", 1)[-1].startswith(".") and n.endswith(".tmp") for n in names)
    assert "students/alice/report.json" in names


def test_export_refused_while_processing(store_exam, tmp_path, monkeypatch):
    store, exam = store_exam
    monkeypatch.setattr(store, "runner_pid", lambda _id: 123)
    with pytest.raises(ExamReviewError, match="Pause processing"):
        export_exam(store, exam.id, tmp_path / "o.zip")


def test_second_import_gets_numbered_name(store_exam, tmp_path):
    store, exam = store_exam
    z = _exported(store, exam, tmp_path)
    import_exam(store, z, today=TODAY)
    assert import_exam(store, z, today=TODAY).exam.name == "Full Run (imported 9 Dec 2026) 2"


def test_running_or_paused_becomes_paused(store_exam, tmp_path):
    store, exam = store_exam
    p = store.exam_dir(exam.id) / "exam.json"
    data = json.loads(p.read_text())
    data["status"] = "running"
    p.write_text(json.dumps(data))
    (store.exam_dir(exam.id) / "runner.lock").unlink()
    z = _exported(store, exam, tmp_path)
    assert import_exam(store, z, today=TODAY).exam.status == "paused"


def test_unknown_exam_keys_are_dropped(store_exam, tmp_path):
    store, exam = store_exam

    def mutate(name, data):
        if name == "exam.json":
            d = json.loads(data)
            d["future_field"] = 1
            return json.dumps(d)
        return data

    z2 = tmp_path / "f.zip"
    _rewrite(_exported(store, exam, tmp_path), z2, mutate)
    assert import_exam(store, z2, today=TODAY).exam.name.startswith("Full Run")


def test_recordings_missing_flag(store_exam, tmp_path):
    store, exam = store_exam

    def mutate(name, data):
        if name == "exam.json":
            d = json.loads(data)
            d["root_dir"] = "/nonexistent"
            return json.dumps(d)
        return data

    z2 = tmp_path / "m.zip"
    _rewrite(_exported(store, exam, tmp_path), z2, mutate)
    assert import_exam(store, z2, today=TODAY).recordings_missing is True


def _bad_zip(store, exam, tmp_path, kind):
    src = _exported(store, exam, tmp_path)
    dest = tmp_path / "bad.zip"
    if kind == "non_zip":
        dest.write_bytes(b"not a zip")
    elif kind in ("traversal", "absolute", "symlink", "backslash"):
        _rewrite(src, dest, lambda n, d: d)
        with zipfile.ZipFile(dest, "a") as z:
            if kind == "traversal":
                z.writestr("../../evil", "x")
            elif kind == "absolute":
                z.writestr("/abs/evil", "x")
            elif kind == "backslash":
                z.writestr("a\\b", "x")
            else:
                info = zipfile.ZipInfo("link")
                info.external_attr = 0o120777 << 16
                z.writestr(info, "/etc/passwd")
    elif kind == "no_manifest":
        _rewrite(src, dest, lambda n, d: None if n == "manifest.json" else d)
    elif kind == "wrong_format":
        _rewrite(src, dest, lambda n, d: json.dumps({"format": "other", "format_version": 1})
                 if n == "manifest.json" else d)
    elif kind == "newer_version":
        _rewrite(src, dest, lambda n, d: json.dumps({"format": archive.FORMAT, "format_version": 99})
                 if n == "manifest.json" else d)
    elif kind == "no_exam":
        _rewrite(src, dest, lambda n, d: None if n == "exam.json" else d)
    return dest


@pytest.mark.parametrize("kind", ["traversal", "absolute", "symlink", "backslash", "no_manifest",
                                  "wrong_format", "newer_version", "no_exam", "non_zip", "oversized"])
def test_rejects_invalid_archives(store_exam, tmp_path, monkeypatch, kind):
    store, exam = store_exam
    if kind == "oversized":
        dest = _exported(store, exam, tmp_path)
        monkeypatch.setattr(archive, "MAX_UNCOMPRESSED_BYTES", 10)
    else:
        dest = _bad_zip(store, exam, tmp_path, kind)
    before = _snapshot(store)
    with pytest.raises(ExamReviewError):
        import_exam(store, dest, today=TODAY)
    assert _snapshot(store) == before
    assert not (tmp_path / "evil").exists()
    assert not (store.base.parent / "tmp-import").exists() or not list((store.base.parent / "tmp-import").iterdir())


def test_imported_name_helpers():
    assert imported_name("A", set(), TODAY) == "A (imported 9 Dec 2026)"
    taken = {"A (imported 9 Dec 2026)"}
    assert imported_name("A", taken, TODAY) == "A (imported 9 Dec 2026) 2"
    taken.add("A (imported 9 Dec 2026) 2")
    assert imported_name("A", taken, TODAY) == "A (imported 9 Dec 2026) 3"
    assert export_filename("A/B: c", TODAY) == "A_B_ c-2026-12-09.zip"
    assert export_filename(" .. ", TODAY) == "exam-2026-12-09.zip"


def test_manifest_has_exact_keys(store_exam, tmp_path):
    store, exam = store_exam
    with zipfile.ZipFile(_exported(store, exam, tmp_path)) as z:
        m = json.loads(z.read("manifest.json"))
    assert set(m) == {"format", "format_version", "exported_at", "exam_id", "exam_name"}
    assert m["format"] == "examlens-exam" and m["format_version"] == 1
    assert m["exam_id"] == exam.id and m["exam_name"] == "Full Run"


def test_import_skips_tmp_and_lock(store_exam, tmp_path):
    store, exam = store_exam
    z2 = tmp_path / "c.zip"
    _rewrite(_exported(store, exam, tmp_path), z2, lambda n, d: d)
    with zipfile.ZipFile(z2, "a") as z:
        z.writestr("runner.lock", str(__import__("os").getpid()))
        z.writestr("tmp/x", "x")
    new = import_exam(store, z2, today=TODAY).exam
    d = store.exam_dir(new.id)
    assert not (d / "runner.lock").exists() and not (d / "tmp").exists()
    assert (d / "reviews.json").exists()


def test_conflicting_entries_become_exam_review_error(store_exam, tmp_path):
    store, exam = store_exam
    z2 = tmp_path / "x.zip"
    _rewrite(_exported(store, exam, tmp_path), z2, lambda n, d: d)
    with zipfile.ZipFile(z2, "a") as z:
        z.writestr("students", "file")
        z.writestr("students/x", "y")
    before = _snapshot(store)
    with pytest.raises(ExamReviewError, match="damaged or not supported"):
        import_exam(store, z2, today=TODAY)
    assert _snapshot(store) == before


def test_malformed_exam_values_rejected(store_exam, tmp_path):
    store, exam = store_exam
    z2 = tmp_path / "v.zip"
    _rewrite(_exported(store, exam, tmp_path), z2,
             lambda n, d: json.dumps({**json.loads(d), "root_dir": 5}) if n == "exam.json" else d)
    before = _snapshot(store)
    with pytest.raises(ExamReviewError):
        import_exam(store, z2, today=TODAY)
    assert _snapshot(store) == before


_GOOD = {"id": "alice-123abc", "name": "Alice", "folder": "/r/Alice", "chunks": ["c1.mp4"]}


@pytest.mark.parametrize("patch", [
    {"students": [{**_GOOD, "id": "../../../../ESCAPED"}]},
    {"students": [{**_GOOD, "id": "Alice"}]},
    {"students": [_GOOD, dict(_GOOD)]},
    {"students": ["not-a-dict"]},
    {"students": [{k: v for k, v in _GOOD.items() if k != "chunks"}]},
    {"students": [{**_GOOD, "name": 5}]},
    {"students": [{**_GOOD, "folder": None}]},
    {"students": [{**_GOOD, "chunks": ["/etc/passwd"]}]},
    {"students": [{**_GOOD, "chunks": ["a/../../b.mp4"]}]},
    {"students": [{**_GOOD, "chunks": ["a\\b.mp4"]}]},
    {"students": [{**_GOOD, "chunks": [3]}]},
    {"params": {"interval": "10", "width": 640, "workers": 1}},
    {"params": {"interval": 10, "width": 640, "workers": 1.5}},
])
def test_untrusted_student_and_param_values_rejected(store_exam, tmp_path, patch):
    store, exam = store_exam

    def mutate(name, data):
        if name == "exam.json":
            return json.dumps({**json.loads(data), **patch})
        return data

    z2 = tmp_path / "evil.zip"
    _rewrite(_exported(store, exam, tmp_path), z2, mutate)
    before = _snapshot(store)
    outside = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(ExamReviewError, match="damaged or not supported"):
        import_exam(store, z2, today=TODAY)
    assert _snapshot(store) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == outside


def test_valid_student_entries_accepted(store_exam, tmp_path):
    store, exam = store_exam
    z2 = tmp_path / "ok.zip"
    _rewrite(_exported(store, exam, tmp_path), z2,
             lambda n, d: json.dumps({**json.loads(d), "students": [_GOOD]}) if n == "exam.json" else d)
    assert import_exam(store, z2, today=TODAY).exam.students == [_GOOD]


def test_disk_full_gives_clear_message(store_exam, tmp_path, monkeypatch):
    store, exam = store_exam
    z = _exported(store, exam, tmp_path)

    def boom(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(archive, "_extract", boom)
    before = _snapshot(store)
    with pytest.raises(ExamReviewError, match="Not enough disk space to import this exam"):
        import_exam(store, z, today=TODAY)
    assert _snapshot(store) == before


def test_export_leaves_out_thumbnails_but_old_exports_with_them_still_import(store_exam, tmp_path):
    store, exam = store_exam
    (store.exam_dir(exam.id) / "thumbs_pending").touch()
    src = _exported(store, exam, tmp_path)
    names = zipfile.ZipFile(src).namelist()
    assert not any(n.startswith("thumbs") for n in names)
    old = tmp_path / "old.zip"  # an export from before thumbnails were left out
    _rewrite(src, old, lambda name, data: data)
    with zipfile.ZipFile(old, "a") as zf:
        zf.writestr("thumbs/x.jpg", b"\xff\xd8jpg")
        zf.writestr("thumbs_pending", b"")
    new_d = store.exam_dir(import_exam(store, old, today=TODAY).exam.id)
    assert (new_d / "thumbs" / "x.jpg").read_bytes() == b"\xff\xd8jpg"
    assert not (new_d / "thumbs_pending").exists()
