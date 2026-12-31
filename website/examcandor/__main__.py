"""python -m examcandor serve          start the website
python -m examcandor admin USERNAME   make the first admin account, and show its password once
python -m examcandor worker         check the videos of exams that were started
python -m examcandor worker --pretend   the same without an AI model: makes up flags, to try the website (pretend.py)
python -m examcandor import-run EXAM-ID FOLDER   bring in the results of a full run made with checker/
python -m examcandor pictures         make all the small pictures now, so that the review never waits for them
python -m examcandor log              print the whole log, with names of students and decisions: only for the developer
python -m examcandor start-db         start the private database, if it is not running (serve does this too)
python -m examcandor stop-db          stop the private database"""

import argparse
import fcntl
import os
import signal
import subprocess
import sys
from pathlib import Path

import uvicorn

from . import accounts, db, localdb, logbook, mail, pictures
from .app import create_app
from .importer import import_run
from .recordings import Files

PROJECT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("EXAMCANDOR_DATA", PROJECT / "data"))
# Where the admins copy exams to. In Docker that folder has another name inside the container, so RECORDINGS_SHOWN says its real one. EXAMS_SHOWN
# does the same for the folder with the uploaded videos.
FILES = Files(DATA, Path(os.environ.get("EXAMCANDOR_RECORDINGS") or PROJECT / "recordings"), os.environ.get("RECORDINGS_SHOWN", ""),
              os.environ.get("EXAMS_SHOWN", ""))


def switch(on: bool) -> None:
    """Turn the model on or off, when autostart.sh has made it a service."""
    subprocess.run(["systemctl", "--user", "--no-block", "start" if on else "stop", os.environ["MODEL_SERVICE"]],
                   timeout=10, capture_output=True)


def work(pool, at_once: int, pretend: bool) -> None:
    lock = open(DATA / "worker.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("The checking program is already running.")
    from . import method
    from .pretend import Pretend
    from .worker import Worker
    method.limit_cpu()
    worker = Worker(pool, FILES, Pretend() if pretend else method.Method(), at_once, method.threads_each(at_once),
                    switch if os.environ.get("MODEL_SERVICE") and not pretend else None)
    if pretend:
        print("PRETENDING: no AI model is used, and all flags are made up.", flush=True)
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: worker.quit.set())
    print("Waiting for exams to check. Ctrl+C to stop.", flush=True)
    worker.run()


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["serve", "admin", "worker", "import-run", "pictures", "log", "start-db", "stop-db"])
    p.add_argument("values", nargs="*")
    p.add_argument("--port", type=int, default=8400)
    p.add_argument("--at-once", type=int, default=80, help="videos checked at the same time (worker)")
    p.add_argument("--pretend", action="store_true", help="make up the flags instead of using the AI model (worker)")
    args = p.parse_args()
    if len(args.values) != {"admin": 1, "import-run": 2}.get(args.command, 0):
        p.error("see --help for what this command needs")
    if args.command == "start-db":
        localdb.start(DATA / "db")
        return
    if args.command == "stop-db":
        return localdb.stop(DATA / "db")
    pool = db.connect(os.environ.get("DATABASE_URL") or localdb.start(DATA / "db"))
    try:
        if args.command == "admin":
            with pool.connection() as c:
                password = accounts.create_user(c, args.values[0], "admin")
            print(f"First password for {args.values[0]}: {password}\nIt must be replaced at the first login.")
        elif args.command == "worker":
            work(pool, args.at_once, args.pretend)
        elif args.command == "import-run":
            print(import_run(pool, args.values[0], Path(args.values[1])))
        elif args.command == "pictures":
            os.nice(10)  # the website and the checking go first
            print(f"{pictures.all_of(pool, FILES):,} pictures are ready.")
        elif args.command == "log":
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # less was closed before the end
            with pool.connection() as c:
                for line in logbook.full(c):
                    print(line)
        else:
            # ORIGINS: the https address people use, once the site is opened to the university network.
            origins = os.environ.get("ORIGINS", f"http://localhost:{args.port}").split(",")
            print(f"Open {origins[0]}", flush=True)
            # LISTEN: only for Docker, where compose.yaml decides who can reach the container (this computer only).
            uvicorn.run(create_app(pool, origins, DATA, mail.from_env(os.environ), FILES, mail.demo_address(os.environ)), host=os.environ.get("LISTEN", "127.0.0.1"), port=args.port, server_header=False,
                        # The server in front tells the real address. Without one, anybody could claim any address.
                        proxy_headers=os.environ.get("BEHIND_PROXY") == "1",
                        log_level="warning")
    except accounts.Problem as exc:
        sys.exit(str(exc))
    finally:
        pool.close()


if __name__ == "__main__":
    main()
