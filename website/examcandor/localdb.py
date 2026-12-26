"""A private PostgreSQL for this account. It opens no network port: only this account can reach its socket.

It uses an installed PostgreSQL if there is one, or the copy unpacked in website/.postgres, which is only read.
"""

import os
import subprocess
from pathlib import Path

UNPACKED = Path(__file__).resolve().parents[1] / ".postgres"


def _programs() -> tuple[Path, dict]:
    for root in (Path("/"), UNPACKED):
        found = sorted(root.glob("usr/lib/postgresql/*/bin/initdb"), key=lambda p: int(p.parts[-3]))
        if found:
            env = {**os.environ, "LC_ALL": "C.UTF-8"}
            if root == UNPACKED:
                env["LD_LIBRARY_PATH"] = str(UNPACKED / "usr/lib/x86_64-linux-gnu")
            return found[-1].parent, env
    raise SystemExit("PostgreSQL was not found. Install it, or set DATABASE_URL.")


def start(folder: Path) -> str:
    """Start the database in this folder, making it the first time, and return its address."""
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    bin, env = _programs()
    data = folder / "data"
    if not (data / "PG_VERSION").exists():
        subprocess.run([bin / "initdb", "-D", data, "-U", "examcandor", "--auth=peer", "-E", "UTF8"],
                       check=True, env=env, stdout=subprocess.DEVNULL)
        me = __import__("pwd").getpwuid(os.getuid()).pw_name
        (data / "pg_hba.conf").write_text("local all examcandor peer map=me\n")
        (data / "pg_ident.conf").write_text(f'me "{me}" examcandor\n')
    if subprocess.run([bin / "pg_ctl", "-D", data, "status"], env=env, stdout=subprocess.DEVNULL).returncode:
        subprocess.run([bin / "pg_ctl", "-D", data, "-w", "-l", folder / "postgres.log", "-o",
                        f"-c listen_addresses='' -c unix_socket_directories='{folder}' -c unix_socket_permissions=0700",
                        "start"], check=True, env=env, stdout=subprocess.DEVNULL, start_new_session=True)
    return f"host={folder} user=examcandor dbname=postgres"


def stop(folder: Path) -> None:
    bin, env = _programs()
    subprocess.run([bin / "pg_ctl", "-D", folder.resolve() / "data", "-m", "fast", "stop"], env=env,
                   stdout=subprocess.DEVNULL)
