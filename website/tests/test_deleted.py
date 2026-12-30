"""Deleting an exam: the professor's delete, the few seconds to undo it, and the admin's last word. Made-up data."""

import re
import time

import pytest

from examcandor import checking, deleted, recordings
from examcandor.pretend import Pretend
from examcandor.worker import Worker
from test_access import new_exam
from test_recordings import add, at_once, everything_in, rows  # noqa: F401
from test_review import answer, flags_of, setup  # noqa: F401
from test_upload import VIDEOS, begin, put

PAGE = {"Accept": "text/html"}


@pytest.fixture
def in_time(monkeypatch):
    """The time to undo is long, so that no test is too slow for it."""
    monkeypatch.setattr(deleted, "UNDO", 600)


def eid(exam):
    return exam.split("/")[-1]


def remove_for_good(prof, admin, pool, data, exam, name="Networks 1"):
    """All of it, without the wait"""
    assert prof.post(f"{exam}/delete", data={"name": name}).status_code == 303
    assert admin.post(f"/deleted/{eid(exam)}/remove", data={"name": name}).status_code == 303
    pass_time(pool, exam)
    assert deleted.finish(pool, recordings.Files(data), eid(exam))


def pass_time(pool, exam):
    rows(pool, "UPDATE exams SET deleted_at = deleted_at - interval '1 hour', removing_at = removing_at - interval '1 hour' WHERE id = %s RETURNING 1", eid(exam))


def test_a_deleted_exam_is_hidden_and_everything_stays(setup, pool, data):
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    before = {t: rows(pool, f"SELECT * FROM {t} ORDER BY 1") for t in ("students", "videos", "moments", "answers")}
    for name in ("", "wrong"):
        assert setup.prof.post(f"{setup.exam}/delete", data={"name": name}).status_code == 400
    assert setup.prof.post(f"{setup.exam}/delete", data={"what": "recordings", "name": "Networks 1"}).status_code == 400  # from an old page
    assert setup.prof.get(setup.exam).status_code == 200
    assert setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"}).headers["location"] == f"/?deleted={eid(setup.exam)}"
    for p, where in ((setup.prof, setup.exam), (setup.prof, f"/students/{setup.s1}"), (setup.prof, f"/videos/{setup.v1}"), (setup.rev, f"{setup.exam}/review"),
                     (setup.rev, f"/students/{setup.s1}"), (setup.admin, setup.exam), (setup.admin, f"/students/{setup.s1}")):
        assert p.get(where).status_code == 404, where
    assert "Networks 1" not in setup.prof.get("/", headers=PAGE).text + setup.rev.get("/", headers=PAGE).text
    assert setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"}).status_code == 404
    assert before == {t: rows(pool, f"SELECT * FROM {t} ORDER BY 1") for t in before}


def test_the_professor_can_undo_it_for_a_moment(setup, pool, in_time):
    setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"})
    text = setup.prof.get(f"/?deleted={eid(setup.exam)}").text
    assert "“Networks 1” was deleted." in text and f'action="{setup.exam}/undo"' in text
    assert "was deleted" not in setup.prof.get("/").text + setup.outsider.get(f"/?deleted={eid(setup.exam)}").text
    for p in (setup.outsider, setup.rev, setup.admin):
        assert p.post(f"{setup.exam}/undo").status_code == 404
    assert setup.prof.post(f"{setup.exam}/undo").status_code == 303
    assert "“Networks 1” is back." in setup.prof.get(f"/?back={eid(setup.exam)}").text and setup.rev.get(f"/students/{setup.s1}").status_code == 200
    assert setup.prof.post(f"{setup.exam}/undo").status_code == 404
    setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"})
    pass_time(pool, setup.exam)
    assert "too late" in setup.prof.post(f"{setup.exam}/undo").text and setup.prof.get(setup.exam).status_code == 404


def test_what_the_admin_sees_of_an_exam(setup):
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    for p in (setup.prof, setup.rev):
        assert p.get("/exams").status_code == 404
    text = setup.admin.get("/exams").text
    assert "Networks 1" in text and "3 students, " in text and "in the folder “December”" in text and "Current <span class=\"number\">1<" in text and "Deleted <span class=\"number\">0<" in text
    for x in ("Ann One", "Bob Two", "onfirmed", "mail", setup.s1, f'href="{setup.exam}"', "/deleted/", "Remove for good"):
        assert x not in text, x
    setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"})
    text = setup.admin.get("/exams?deleted=1").text
    assert "Networks 1" in text and "by prof" in text and "Deleted <span class=\"number\">1<" in text and "Ann One" not in text and "Networks 1" not in setup.admin.get("/exams").text
    assert "exam “Networks 1” (deleted)" in setup.admin.get("/recordings").text
    for x in ("", "x' OR 1=1"):
        assert setup.admin.get("/exams", params={"did": "back", "exam": x, "removing": x}).status_code == 200


def test_only_an_admin_has_the_last_word_and_only_about_deleted_exams(setup, pool, in_time):
    at = f"/deleted/{eid(setup.exam)}"
    for verb, path in (("GET", "remove"), ("POST", "remove"), ("POST", "back")):
        assert setup.admin.request(verb, f"{at}/{path}", data={"name": "Networks 1"}).status_code == 404, path  # it is not deleted
    assert setup.admin.post(f"{at}/keep").status_code == 400
    setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"})
    for p in (setup.prof, setup.rev, setup.outsider):
        for verb, path in (("GET", "remove"), ("POST", "remove"), ("POST", "back"), ("POST", "keep")):
            assert p.request(verb, f"{at}/{path}", data={"name": "Networks 1"}).status_code == 404
    assert "Remove “Networks 1” for good?" in setup.admin.get(f"{at}/remove").text
    assert "Nothing was removed" in setup.admin.post(f"{at}/remove", data={"name": "x"}).text
    assert not rows(pool, "SELECT 1 FROM exams WHERE removing_at IS NOT NULL")


def test_an_admin_deletes_it_when_a_professor_asks(setup, pool, in_time):
    at, gone = f"/current/{eid(setup.exam)}/delete", f"/deleted/{eid(setup.exam)}"
    for p in (setup.prof, setup.rev, setup.outsider):
        assert p.get(at).status_code == p.post(at, data={"name": "Networks 1"}).status_code == p.post(f"{gone}/undo").status_code == 404
    assert setup.admin.get("/current/x/delete").status_code == setup.admin.post("/current/x/delete", data={"name": "x"}).status_code == 404
    assert "prof will lose this exam, and so will its reviewers." in setup.admin.get(at).text
    assert "Nothing was deleted" in setup.admin.post(at, data={"name": "x"}).text and setup.prof.get(setup.exam).status_code == 200
    where = setup.admin.post(at, data={"name": "Networks 1"}).headers["location"]
    text = setup.admin.get(where).text
    assert "“Networks 1” was deleted." in text and "Deleted <span class=\"number\">1<" in text and "data-then" not in text and setup.admin.get(at).status_code == 404
    assert setup.prof.get(setup.exam).status_code == setup.rev.get(f"/students/{setup.s1}").status_code == 404
    assert setup.prof.post(f"{setup.exam}/undo").status_code == 404  # it was not the professor who deleted it
    assert "“Networks 1” is back." in setup.admin.get(setup.admin.post(f"{gone}/undo").headers["location"]).text and setup.prof.get(setup.exam).status_code == 200
    setup.admin.post(at, data={"name": "Networks 1"})
    pass_time(pool, setup.exam)
    assert "too late" in setup.admin.post(f"{gone}/undo").text and "by boss (admin)" in setup.admin.get("/exams?deleted=1").text
    assert re.search(r"<b>boss</b>.*?Deleted the exam", setup.admin.get("/log").text, re.S)
    assert setup.admin.post(f"{gone}/back").status_code == 303 and setup.prof.get(setup.exam).status_code == 200


def test_the_admin_gives_it_back(setup, pool):
    pool_of = lambda: rows(pool, "SELECT checking FROM exams")[0]["checking"]  # noqa: E731
    rows(pool, "UPDATE exams SET checking = true RETURNING 1")
    setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"})
    pass_time(pool, setup.exam)
    where = setup.admin.post(f"/deleted/{eid(setup.exam)}/back").headers["location"]
    assert "“Networks 1” is back with prof." in setup.admin.get(where).text
    assert setup.prof.get(setup.exam).status_code == 200 and len(flags_of(setup.rev, setup.s1)) == 2 and not pool_of()


def test_the_admin_can_undo_too_and_then_it_is_gone(setup, pool, data, in_time):
    at, files = f"/deleted/{eid(setup.exam)}", recordings.Files(data)
    before = everything_in(data / "recordings")
    (files.of(eid(setup.exam)) / "pictures").mkdir(parents=True)
    setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"})
    where = setup.admin.post(f"{at}/remove", data={"name": "Networks 1"}).headers["location"]
    text = setup.admin.get(where).text
    assert "Removing “Networks 1” for good." in text and "Deleted <span class=\"number\">0<" in text
    assert "too late" in setup.prof.post(f"{setup.exam}/undo").text and setup.admin.post(f"{at}/back").status_code == 404
    assert deleted.finish(pool, files, eid(setup.exam)) and rows(pool, "SELECT 1 FROM exams")  # not yet
    assert "was not removed" in setup.admin.get(setup.admin.post(f"{at}/keep").headers["location"]).text
    setup.admin.post(f"{at}/remove", data={"name": "Networks 1"})
    pass_time(pool, setup.exam)
    assert "too late" in setup.admin.post(f"{at}/keep").text
    assert deleted.finish(pool, files, eid(setup.exam)) and deleted.finish(pool, files, eid(setup.exam))
    for t in ("exams", "students", "videos", "moments", "answers", "exam_professors"):
        assert not rows(pool, f"SELECT 1 FROM {t}"), t
    assert everything_in(data / "recordings") == before and not files.of(eid(setup.exam)).exists()
    text = setup.admin.get(f"/exams?deleted=1&did=removed&exam={eid(setup.exam)}").text
    assert "“Networks 1” was removed for good. You can now delete the folder “December”" in text and "still on the server" not in text
    assert 'value="December"' in setup.prof.get("/exams/new").text  # the folder is free again
    log = re.sub(r"<[^>]+>", " ", setup.admin.get("/log").text)
    for x in ("Deleted the exam", "Removed the deleted exam for good", "Undid removing the deleted exam", "Networks 1 (deleted)"):
        assert x in log, x


def test_it_goes_by_itself_also_after_a_restart(setup, pool, data, monkeypatch):
    monkeypatch.setattr(deleted, "UNDO", 0.3)
    monkeypatch.setattr(deleted, "SLACK", 0.2)
    def gone():
        for _ in range(60):
            if not rows(pool, "SELECT 1 FROM exams WHERE id = %s", eid(setup.exam)):
                return True
            time.sleep(0.05)
    setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"})
    with monkeypatch.context() as m:
        m.setattr(deleted, "later", lambda *a: None)  # the website stops at this moment
        setup.admin.post(f"/deleted/{eid(setup.exam)}/remove", data={"name": "Networks 1"})
    assert rows(pool, "SELECT 1 FROM exams")
    deleted.resume(pool, recordings.Files(data))
    assert gone()


def test_uploaded_videos_stay_and_the_admin_sees_where(person, data, pool):
    prof, admin = person("prof", "professor"), person("boss", "admin")
    exam = new_exam(prof)
    for v, content in zip(begin(prof, exam).json(), VIDEOS.values()):
        put(prof, v["id"], 0, content)
    assert prof.post(f"{exam}/upload/end").status_code == 200
    folder = data / exam[1:]
    videos = everything_in(folder)
    (folder / "pictures").mkdir()
    (folder / "pictures" / "x.jpg").write_text("x")
    (folder / "half.part").write_text("x")
    assert videos and "leftover" not in admin.get("/exams?deleted=1").text
    remove_for_good(prof, admin, pool, data, exam)
    assert everything_in(folder) == videos and not rows(pool, "SELECT 1 FROM videos")
    text = admin.get("/exams?deleted=1").text
    assert "Videos that are still on the server" in text and str(folder) in text and f"{len(videos)} videos" in text


def test_checking_stops_and_goes_on_after_undo(person, data, pool, in_time):
    prof, admin = person("prof", "professor"), person("boss", "admin")
    exam, files = add(prof, data), recordings.Files(data)
    prof.post(f"{exam}/check", data={"what": "start"})
    worker = Worker(pool, files, Pretend(), 1)
    job = checking.claim(pool)
    assert checking.beat(pool, [job["claim"]], True) == {job["claim"]} and checking.wanted(pool)
    prof.post(f"{exam}/delete", data={"name": "Networks 1"})  # not refused, although a video is being checked
    assert checking.beat(pool, [job["claim"]], True) == set() and not worker.one()
    admin.post(f"/deleted/{eid(exam)}/remove", data={"name": "Networks 1"})
    pass_time(pool, exam)
    assert not deleted.finish(pool, files, eid(exam)) and rows(pool, "SELECT 1 FROM exams")  # it waits for that video
    rows(pool, "UPDATE exams SET removing_at = NULL, deleted_at = now() RETURNING 1")
    checking.give_back(pool, job)
    assert not checking.wanted(pool)
    prof.post(f"{exam}/undo")
    assert checking.wanted(pool) and checking.claim(pool)


def test_whoever_takes_over_also_gets_the_deleted_exams(setup, pool):
    setup.prof.post(f"{setup.exam}/delete", data={"name": "Networks 1"})
    assert "Choose who takes over" in setup.admin.post(f"/accounts/{setup.prof.uid}/remove", data={"username": "prof", "why": "erased"}).text
    setup.admin.post(f"/accounts/{setup.prof.uid}/remove", data={"username": "prof", "why": "erased", "heir": setup.outsider.uid})
    assert "by Former professor 1" in re.sub(r"<[^>]+>", "", setup.admin.get("/exams?deleted=1").text)
    setup.admin.post(f"/deleted/{eid(setup.exam)}/back")
    assert setup.outsider.get(setup.exam).status_code == 200


def test_an_older_database_moves_over(setup, pool):
    """An exam that was half deleted when the website was updated"""
    from examcandor import db
    with pool.connection() as c:
        c.execute("ALTER TABLE exams DROP COLUMN deleted_at CASCADE, DROP COLUMN deleted_by, DROP COLUMN removing_at, DROP CONSTRAINT exams_files_check")
        c.execute("ALTER TABLE exams ADD CONSTRAINT exams_files_check CHECK (files IN ('none', 'uploading', 'ready', 'clearing', 'deleting'))")
        c.execute("UPDATE exams SET files = 'deleting'")
        c.execute((db.SQL / "016_deleted.sql").read_text())
    assert rows(pool, "SELECT files, removing_at IS NOT NULL AS goes FROM exams") == [{"files": "ready", "goes": True}]
