from examreview.discovery import natural_key, scan_root, student_id_for


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")


def test_scan_orders_chunks_naturally_and_skips_hidden(tmp_path):
    for name in ["part10.mp4", "part2.mp4", "part1.mp4", "._part3.mp4", "notes.txt"]:
        _touch(tmp_path / "Alice Smith" / name)
    _touch(tmp_path / "Bob" / "sub" / "1.webm")
    (tmp_path / "Empty Student").mkdir()
    _touch(tmp_path / ".hidden" / "x.mp4")

    students = scan_root(tmp_path)

    assert [s.name for s in students] == ["Alice Smith", "Bob", "Empty Student"]
    assert students[0].chunks == ["part1.mp4", "part2.mp4", "part10.mp4"]
    assert students[1].chunks == ["sub/1.webm"]
    assert students[2].chunks == []  # kept, so missing submissions are visible


def test_student_ids_are_stable_and_distinct():
    assert student_id_for("Alice Smith") == student_id_for("Alice Smith")
    assert student_id_for("Alice Smith") != student_id_for("alice-smith")
    assert "/" not in student_id_for("a/b")


def test_natural_key():
    assert sorted(["c10", "c9", "C1"], key=natural_key) == ["C1", "c9", "c10"]
