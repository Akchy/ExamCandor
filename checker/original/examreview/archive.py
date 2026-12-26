"""Export an exam's results to a zip file and import such a zip as a new exam.

Only ExamLens's own files travel (settings, rules, results, reviews); the recordings stay
where they are. Thumbnails are left out too - they were most of an export's size - and are
made again from the recordings after an import (see thumbs.py). Importing always creates a new exam and never
touches an existing one.
"""

from __future__ import annotations

import errno
import json
import os
import re
import shutil
import tempfile
import uuid
import zipfile
import zlib
from dataclasses import dataclass, fields
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath

from examreview.errors import ExamReviewError
from examreview.exams import Exam, ExamStore
from examreview.thumbs import PENDING_FLAG

FORMAT = "examlens-exam"
FORMAT_VERSION = 1
MAX_UNCOMPRESSED_BYTES = 5 * 1024**3
MAX_ENTRIES = 500_000

_EXCLUDED_TOP = {"tmp", "runner.lock", "url_ids.json", PENDING_FLAG}  # an imported exam gets its own URL ids
_NOT_EXPORTED = _EXCLUDED_TOP | {"thumbs", "previews"}  # older exports that include thumbnails still import them
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_SAFE_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 _.-")
_STUDENT_ID = re.compile(r"[a-z0-9-]+")
_NOT_AN_EXPORT = "This is not an ExamLens export file"


@dataclass
class ImportResult:
    exam: Exam
    recordings_missing: bool


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def export_filename(name: str, today: date) -> str:
    safe = "".join(c if c in _SAFE_CHARS else "_" for c in name).strip(" \t\n.") or "exam"
    return f"{safe}-{today.isoformat()}.zip"


def imported_name(original: str, taken: set[str], today: date) -> str:
    base = f"{original} (imported {today.day} {_MONTHS[today.month - 1]} {today.year})"
    name, n = base, 1
    while name in taken:
        n += 1
        name = f"{base} {n}"
    return name


def export_exam(store: ExamStore, exam_id: str, dest: Path) -> None:
    if store.runner_pid(exam_id):
        raise ExamReviewError("Pause processing before exporting this exam")
    exam = store.get(exam_id)
    if exam is None:
        raise ExamReviewError("Exam not found")
    root = store.exam_dir(exam_id)
    manifest = {"format": FORMAT, "format_version": FORMAT_VERSION, "exported_at": _now(),
                "exam_id": exam.id, "exam_name": exam.name}
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=1))
        for dirpath, dirs, files in os.walk(root):
            here = Path(dirpath)
            if here == root:
                dirs[:] = [d for d in dirs if d not in _NOT_EXPORTED]
                files = [f for f in files if f not in _NOT_EXPORTED]
            files = [f for f in files if not (f.startswith(".") and f.endswith(".tmp"))]
            for f in files:
                zf.write(here / f, (here / f).relative_to(root).as_posix())


def _validate(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ExamReviewError("This export file has too many files")
    total = 0
    for info in infos:
        name = info.filename
        if (name.startswith("/") or "\\" in name or ".." in PurePosixPath(name).parts
                or (info.external_attr >> 16) & 0o170000 == 0o120000):
            raise ExamReviewError(f"Unsafe path in export file: {name!r}")
        total += info.file_size
    if total > MAX_UNCOMPRESSED_BYTES:
        raise ExamReviewError("This export file is too large to import")
    return infos


def _read_json_entry(zf: zipfile.ZipFile, name: str) -> dict:
    try:
        data = json.loads(zf.read(name))
    except KeyError:
        raise ExamReviewError(f"{_NOT_AN_EXPORT} ({name} is missing)")
    except ValueError:
        raise ExamReviewError(f"{_NOT_AN_EXPORT} ({name} is unreadable)")
    if not isinstance(data, dict):
        raise ExamReviewError(f"{_NOT_AN_EXPORT} ({name} is unreadable)")
    return data


def _damaged(why: str) -> ExamReviewError:
    return ExamReviewError(f"This export file is damaged or not supported: {why}")


def _validate_exam_data(data: dict) -> None:
    """Imported exam.json is untrusted: ids and chunk paths end up in filesystem paths."""
    params = data.get("params")
    if isinstance(params, dict):
        for key in ("interval", "width", "workers"):
            if key in params and (not isinstance(params[key], int) or isinstance(params[key], bool)):
                raise _damaged(f"params.{key} is not a number")
    students = data.get("students")
    if not isinstance(students, list):
        return
    seen: set[str] = set()
    for s in students:
        if not isinstance(s, dict):
            raise _damaged("a student entry is invalid")
        sid = s.get("id")
        if not isinstance(sid, str) or not _STUDENT_ID.fullmatch(sid):
            raise _damaged("a student id is invalid")
        if sid in seen:
            raise _damaged("duplicate student id")
        seen.add(sid)
        if not isinstance(s.get("name"), str) or not isinstance(s.get("folder"), str):
            raise _damaged("a student name or folder is invalid")
        chunks = s.get("chunks")
        if not isinstance(chunks, list) or not all(isinstance(c, str) for c in chunks):
            raise _damaged("a student's file list is invalid")
        for c in chunks:
            if c.startswith("/") or "\\" in c or ".." in PurePosixPath(c).parts or PurePosixPath(c).is_absolute():
                raise _damaged("a recording path is invalid")


def _extract(zf: zipfile.ZipFile, infos: list[zipfile.ZipInfo], target: Path) -> None:
    budget = MAX_UNCOMPRESSED_BYTES
    for info in infos:
        top = info.filename.split("/", 1)[0]
        if info.filename == "manifest.json" or top in _EXCLUDED_TOP:
            continue
        out = target / info.filename
        if info.is_dir():
            out.mkdir(parents=True, exist_ok=True)
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info) as src, open(out, "wb") as dst:
            while chunk := src.read(1024 * 1024):
                budget -= len(chunk)  # real size, in case the header lies
                if budget < 0:
                    raise ExamReviewError("This export file is too large to import")
                dst.write(chunk)


def import_exam(store: ExamStore, zip_path: Path, today: date | None = None) -> ImportResult:
    try:
        return _import_exam(store, zip_path, today)
    except ExamReviewError:
        raise
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise ExamReviewError("Not enough disk space to import this exam") from exc
        raise ExamReviewError(f"This export file is damaged or not supported: {exc}") from exc
    except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError, TypeError, ValueError,
            KeyError, AttributeError) as exc:
        raise ExamReviewError(f"This export file is damaged or not supported: {exc}") from exc


def _import_exam(store: ExamStore, zip_path: Path, today: date | None) -> ImportResult:
    today = today or date.today()
    if not zipfile.is_zipfile(zip_path):
        raise ExamReviewError(_NOT_AN_EXPORT)
    try:
        zf_cm = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile:
        raise ExamReviewError(_NOT_AN_EXPORT)
    with zf_cm as zf:
        infos = _validate(zf)
        manifest = _read_json_entry(zf, "manifest.json")
        version = manifest.get("format_version")
        if manifest.get("format") != FORMAT or not isinstance(version, int):
            raise ExamReviewError(_NOT_AN_EXPORT)
        if version > FORMAT_VERSION:
            raise ExamReviewError("This export was made by a newer version of ExamLens")
        data = _read_json_entry(zf, "exam.json")
        _validate_exam_data(data)

        temp_parent = store.base.parent / "tmp-import"
        temp_parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(dir=temp_parent))
        try:
            _extract(zf, infos, tmp)
            known = {f.name for f in fields(Exam)}
            try:
                exam = Exam(**{k: v for k, v in data.items() if k in known})
            except TypeError:
                raise ExamReviewError(f"{_NOT_AN_EXPORT} (exam.json is incomplete)")
            if not (isinstance(exam.name, str) and isinstance(exam.root_dir, str)
                    and isinstance(exam.params, dict) and isinstance(exam.students, list)
                    and isinstance(exam.status, str)):
                raise ExamReviewError(f"{_NOT_AN_EXPORT} (exam.json has invalid values)")
            original_name = exam.name
            exam.id = uuid.uuid4().hex[:12]
            exam.name = imported_name(original_name, {e.name for e in store.list()}, today)
            if exam.status in ("running", "paused"):
                exam.status = "paused"
            exam.imported_from = {"exam_id": data.get("id"), "name": original_name,
                                  "exported_at": manifest.get("exported_at"), "imported_at": _now()}
            (tmp / "exam.json").write_text(json.dumps(exam.to_dict(), indent=1))
            recordings_missing = not Path(exam.root_dir).is_dir()
            os.replace(tmp, store.exam_dir(exam.id))
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    return ImportResult(exam=exam, recordings_missing=recordings_missing)
