"""The app's own PostgreSQL server.

It runs from `%LOCALAPPDATA%\\ExportifyDownloader` without admin rights, accepts connections from
this PC only, and is started by whichever program needs it first. It then stays running in the
background, using little memory, until Windows shuts down or `... core.postgres stop` is run.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from .csv_work_state import replace_with_retry

# The publisher's own Windows build. The hash pins exactly the file that was tested.
DOWNLOAD_URL = "https://get.enterprisedb.com/postgresql/postgresql-18.7-4-windows-x64-binaries.zip"
DOWNLOAD_SHA256 = "c9bf7cec5fc3943bd89a3212db22d23394b1b14fa021432395bd1cbd05e77347"
FIRST_PORT = 5433  # 5432 is left for any other PostgreSQL on this PC
USER = "crate"
# A hidden window of its own: otherwise closing the app's window would also end the server.
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class LibraryProblem(RuntimeError):
    """The library can't be used. `kind` is "missing" or "damaged"."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def app_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "share") / "ExportifyDownloader"


def data_folder() -> Path:
    """Outside OneDrive on purpose: syncing a database that is in use can damage it."""
    override = os.environ.get("EXPORTIFY_DATA_DIR", "").strip()
    return Path(override).resolve() if override else app_folder()


def lock_bytes(handle: Any, start: int, count: int) -> bool:
    """Lock part of an open file without waiting. The system releases it if the program ends."""
    handle.seek(start)
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, count)
        else:
            import fcntl

            fcntl.lockf(handle, fcntl.LOCK_EX | fcntl.LOCK_NB, count, start)
    except OSError:
        return False
    return True


class Server:
    def __init__(self) -> None:
        self.programs = app_folder() / "pgsql" / "bin"
        self.folder = data_folder()
        self.cluster = self.folder / "pgdata"
        self.config_path = self.folder / "server.json"

    # ---------- running the PostgreSQL programs ----------

    @property
    def installed(self) -> bool:
        return (self.programs / "postgres.exe").is_file()

    def run(self, program: str, *args: str, timeout: int = 120) -> str:
        """Run a PostgreSQL program. Raises RuntimeError with its message if it fails."""
        if not self.installed:
            raise LibraryProblem("missing", "The database program isn't installed. Start the app with start_app.bat.")
        env = {**os.environ, "PGPASSWORD": self.config().get("password", ""), "PGCLIENTENCODING": "UTF8"}
        # Output goes to a file: the server would inherit a pipe and keep it open for good.
        with tempfile.TemporaryFile() as output:
            result = subprocess.run(
                [str(self.programs / f"{program}.exe"), *args],
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=HIDDEN,
                timeout=timeout,
                check=False,
            )
            output.seek(0)
            text = output.read().decode("utf-8", "replace").strip()
        if result.returncode != 0:
            raise RuntimeError(f"{program} failed: {text[-400:]}")
        return text

    def config(self) -> Dict[str, Any]:
        try:
            return dict(json.loads(self.config_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return {}

    def _save_config(self, **values: Any) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        temp_path = self.config_path.with_suffix(".tmp")
        temp_path.write_text(json.dumps({**self.config(), **values}), encoding="utf-8")
        replace_with_retry(temp_path, self.config_path)

    # ---------- starting and stopping ----------

    def create_cluster(self) -> None:
        """Set up an empty server with a random password. Does nothing if there already is one."""
        if self.cluster.exists():
            return
        building = self.cluster.with_name("pgdata.new")
        shutil.rmtree(building, ignore_errors=True)
        self._save_config(password=secrets.token_urlsafe(24), port=FIRST_PORT)
        password_file = self.folder / "password.tmp"
        password_file.write_text(self.config()["password"], encoding="ascii")
        options = ["-U", USER, "-A", "scram-sha-256", "--pwfile", str(password_file), "-E", "UTF8"]
        options += ["--locale=C", "--locale-provider=builtin", "--builtin-locale=C.UTF-8"]
        try:
            self.run("initdb", "-D", str(building), *options)
        finally:
            password_file.unlink(missing_ok=True)
        with (building / "postgresql.conf").open("a", encoding="utf-8") as conf:
            conf.write("\nlisten_addresses = '127.0.0.1'\nshared_buffers = 32MB\nmax_connections = 40\n")
        replace_with_retry(building, self.cluster)

    def start(self) -> None:
        """Start the server unless it is running. Raises LibraryProblem if it can't."""
        if not self.cluster.is_dir():
            raise LibraryProblem("missing", "The library database wasn't found on this PC.")
        if self._answers():
            return
        with self._starting():
            if not self._answers():
                self._start()

    @contextmanager
    def _starting(self) -> Iterator[None]:
        """One program at a time may start the server; the others wait for it."""
        with (self.folder / "start.lock").open("a+b") as handle:
            deadline = time.monotonic() + 120
            while not lock_bytes(handle, 0, 1):
                if time.monotonic() > deadline:
                    raise LibraryProblem("damaged", "The library database is taking too long to start.")
                time.sleep(0.2)
            yield

    def _start(self) -> None:
        port = int(self.config().get("port", FIRST_PORT))
        while _port_in_use(port):
            port += 1
        self._save_config(port=port)
        log_path = str(self.folder / "server.log")
        try:
            self.run("pg_ctl", "-D", str(self.cluster), "-l", log_path, "-o", f"-p {port}", "-t", "60", "-w", "start")
        except LibraryProblem:
            raise
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            raise LibraryProblem("damaged", f"The library database won't start. Details are in {log_path}.") from exc

    def _answers(self) -> bool:
        if not (self.cluster / "postmaster.pid").exists():
            return False
        try:
            self._open("postgres").close()
        except psycopg.OperationalError:
            return False
        return True

    def stop(self, mode: str = "fast") -> None:
        if (self.cluster / "postmaster.pid").exists():
            self.run("pg_ctl", "-D", str(self.cluster), "-m", mode, "-w", "stop")

    def set_aside(self) -> None:
        """Keep a server that can't be used under another name, so a fresh one can be made."""
        try:
            self.stop("immediate")
        except RuntimeError:
            pass  # it wasn't running
        if self.cluster.exists():
            target = self.cluster.with_name(f"pgdata_damaged_{dt.datetime.now():%Y%m%d_%H%M%S}")
            replace_with_retry(self.cluster, target, attempts=50)

    # ---------- databases ----------

    def _open(self, database: str) -> "psycopg.Connection[Dict[str, Any]]":
        config = self.config()
        return psycopg.connect(
            host="127.0.0.1",
            port=config.get("port", FIRST_PORT),
            user=USER,
            password=config.get("password", ""),
            dbname=database,
            connect_timeout=10,
            autocommit=True,
            row_factory=dict_row,
        )

    def connect(self, database: str) -> "psycopg.Connection[Dict[str, Any]]":
        """A connection, starting the server if needed. Raises LibraryProblem if there is no such database."""
        try:
            return self._open(database)  # normally it's already running
        except psycopg.OperationalError:
            self.start()
        try:
            return self._open(database)
        except psycopg.OperationalError as exc:
            if "does not exist" in str(exc):
                raise LibraryProblem("missing", "The library database wasn't found on this PC.") from exc
            reason = str(exc).strip()[-200:]
            raise LibraryProblem("damaged", f"The library database can't be opened ({reason}).") from exc

    def databases(self) -> List[str]:
        with self.connect("postgres") as con:
            return [row["datname"] for row in con.execute("SELECT datname FROM pg_database")]

    def create(self, database: str) -> None:
        with self.connect("postgres") as con:
            con.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(database)))

    def drop(self, database: str) -> None:
        with self.connect("postgres") as con:
            con.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))

    def rename(self, database: str, new_name: str) -> None:
        """Ends other connections first. Programs using the library connect again by themselves."""
        old, new = sql.Identifier(database), sql.Identifier(new_name)
        with self.connect("postgres") as con:
            con.execute(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS false").format(old))
            current = old
            try:
                con.execute(
                    "SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity WHERE datname = %s", (database,)
                )
                con.execute(sql.SQL("ALTER DATABASE {} RENAME TO {}").format(old, new))
                current = new
            finally:
                con.execute(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS true").format(current))

    @contextmanager
    def scratch(self) -> Iterator[str]:
        """The name of a new empty database that is removed afterwards, unless it was renamed."""
        name = f"scratch_{secrets.token_hex(6)}"
        self.create(name)
        try:
            yield name
        finally:
            self.drop(name)

    def _client_options(self) -> List[str]:
        self.start()
        return ["-h", "127.0.0.1", "-p", str(self.config()["port"]), "-U", USER, "-w", "--no-owner"]

    def dump(self, database: str, target: Path) -> None:
        self.run("pg_dump", *self._client_options(), "-Fc", "-f", str(target), database)

    def load(self, source: Path, database: str) -> None:
        options = ["--single-transaction", "--exit-on-error", "-d", database]
        self.run("pg_restore", *self._client_options(), *options, str(source))


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return True
    return False


def install(server: Server) -> None:
    """Download PostgreSQL and unpack the parts that are needed."""
    folder = server.programs.parent
    folder.parent.mkdir(parents=True, exist_ok=True)
    print("Downloading the database program (PostgreSQL, 390 MB). This only happens once...", flush=True)
    with tempfile.TemporaryDirectory(prefix="pg_", dir=folder.parent) as temp:
        archive_path = Path(temp) / "pgsql.zip"
        digest = hashlib.sha256()
        with urllib.request.urlopen(DOWNLOAD_URL, timeout=60) as response, archive_path.open("wb") as out:
            done = shown = 0
            while chunk := response.read(1 << 20):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if done - shown >= 50_000_000:
                    shown = done
                    print(f"  {done // 1_000_000} MB", flush=True)
        if digest.hexdigest() != DOWNLOAD_SHA256:
            raise RuntimeError("The PostgreSQL download was incomplete or has changed. Nothing was installed.")
        print("Unpacking...", flush=True)
        with zipfile.ZipFile(archive_path) as archive:
            for entry in archive.infolist():
                if entry.filename.startswith(("pgsql/bin/", "pgsql/lib/", "pgsql/share/", "pgsql/server_license")):
                    archive.extract(entry, temp)
        shutil.rmtree(folder, ignore_errors=True)
        replace_with_retry(Path(temp) / "pgsql", folder, attempts=100)
    print("The database program is installed.", flush=True)


def main() -> int:
    server = Server()
    command = sys.argv[1] if len(sys.argv) == 2 else ""
    try:
        if command == "setup":
            if not server.installed:
                install(server)
        elif command == "stop":
            server.stop()
        elif command == "info":
            server.start()
            config = server.config()
            print(f"Host: 127.0.0.1\nPort: {config['port']}\nDatabase: library")
            print(f"User: {USER}\nPassword: {config['password']}")
        else:
            print("Use: python -m exportify_downloader.core.postgres setup | stop | info", file=sys.stderr)
            return 2
    except (OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
