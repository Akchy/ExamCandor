import pytest
from fastapi.testclient import TestClient

from examcandor import accounts, db, localdb
from examcandor.app import create_app

SITE = "https://exams.test"
GOOD = "A long enough password: 1"


@pytest.fixture(scope="session")
def cluster(tmp_path_factory):
    folder = tmp_path_factory.mktemp("db")
    yield localdb.start(folder)
    localdb.stop(folder)


@pytest.fixture
def pool(cluster):
    pool = db.connect(cluster)
    yield pool
    with pool.connection() as c:
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    pool.close()


@pytest.fixture
def data(tmp_path):
    return tmp_path / "data"


@pytest.fixture
def app(pool, data):
    return create_app(pool, [SITE], data)


@pytest.fixture
def visitor(app):
    """A browser on our own pages, not logged in."""
    def make():
        return TestClient(app, base_url=SITE, follow_redirects=False, headers={"Sec-Fetch-Site": "same-origin"})
    return make


@pytest.fixture
def person(pool, visitor, data):
    """Make an account, replace its first password and log in."""
    def make(username, role):
        with pool.connection() as c:
            first = accounts.create_user(c, username, role)
        client = visitor()
        assert client.post("/login", data={"username": username, "password": first}).status_code == 303
        assert client.post("/password", data={"old": first, "new": GOOD, "again": GOOD}).headers["location"] == "/"
        with pool.connection() as c:
            client.pool, client.recordings = pool, data / "recordings"
            client.uid = c.execute("SELECT id FROM users WHERE username = %s", [username]).fetchone()["id"]
        return client
    return make
