"""Discover students and their recording chunks under an exam's root folder.

Expected layout (one folder per student, named after the student, holding that
student's 5-minute chunks in any naming scheme that sorts naturally):

    <root>/
        Alice Smith/
            chunk_001.mp4
            chunk_002.mp4
            ...
        Bob Jones/
            ...

Chunks are ordered by natural sort of their path relative to the student folder
("part2" sorts before "part10"). Nested subfolders are allowed. Hidden files,
including macOS "._" resource-fork files on external drives, are ignored.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

VIDEO_EXTENSIONS = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi"}


def natural_key(text: str) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", text)]


def student_id_for(folder_name: str) -> str:
    """Stable, URL- and filesystem-safe id for a student folder name."""
    slug = re.sub(r"[^a-z0-9]+", "-", folder_name.lower()).strip("-")[:40] or "student"
    digest = hashlib.sha1(folder_name.encode("utf-8")).hexdigest()[:6]
    return f"{slug}-{digest}"


def _is_hidden(path: Path, root: Path) -> bool:
    return any(part.startswith(".") for part in path.relative_to(root).parts)


@dataclass
class StudentFolder:
    id: str
    name: str
    folder: str
    chunks: list[str] = field(default_factory=list)  # paths relative to `folder`

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def scan_root(root: str | Path) -> list[StudentFolder]:
    """List every student folder under `root` with its ordered video chunks.

    Students with no video files are still returned (with an empty chunk list) so
    missing submissions show up in the report instead of silently disappearing.
    """
    root = Path(root).expanduser()
    if not root.is_dir():
        raise FileNotFoundError(f"Folder not found: {root}")

    students: list[StudentFolder] = []
    for child in sorted(root.iterdir(), key=lambda p: natural_key(p.name)):
        if not child.is_dir() or child.name.startswith("."):
            continue
        chunks = [
            str(p.relative_to(child))
            for p in child.rglob("*")
            if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS and not _is_hidden(p, child)
        ]
        chunks.sort(key=natural_key)
        students.append(
            StudentFolder(id=student_id_for(child.name), name=child.name, folder=str(child), chunks=chunks)
        )
    return students


def preview_root(root: str | Path) -> dict[str, Any]:
    students = scan_root(root)
    return {
        "root": str(Path(root).expanduser()),
        "student_count": len(students),
        "video_count": sum(len(s.chunks) for s in students),
        "students_without_videos": [s.name for s in students if not s.chunks],
        "sample": [{"name": s.name, "chunks": len(s.chunks)} for s in students[:5]],
    }
