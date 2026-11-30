"""Manage this project's local PostgreSQL only. Requires PostgreSQL 18 binaries."""
import argparse
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
DATA = LOCAL / "postgres"
ENV = ROOT / ".env"
PORT = "55432"
USER = "evidence_lab"


def pg_binary(name):
    choices = [Path(os.environ.get("HGEL_PG_BIN", "/nonexistent")) / name]
    if shutil.which(name):
        choices.append(Path(shutil.which(name)))
    choices += [Path("/opt/homebrew/opt/postgresql@18/bin") / name, Path("/usr/local/opt/postgresql@18/bin") / name]
    for binary in choices:
        if binary.is_file():
            return str(binary)
    raise RuntimeError("PostgreSQL 18 tools missing. Install them or set HGEL_PG_BIN.")


def run(name, args, **kwargs):
    result = subprocess.run([pg_binary(name), *args], capture_output=True, text=True, **kwargs)
    if result.returncode:
        raise RuntimeError(f"{name} failed; database diagnostics are in .local/postgres.log when available. No credentials printed.")
    return result.stdout


def running():
    return DATA.exists() and subprocess.run([pg_binary("pg_ctl"), "-D", str(DATA), "status"], capture_output=True).returncode == 0


def start():
    LOCAL.mkdir(mode=0o700, exist_ok=True)
    if not DATA.exists():
        if ENV.exists():
            raise RuntimeError("An existing .env was found; left unchanged. Configure your own PostgreSQL or move that file aside yourself before using this helper.")
        password = secrets.token_urlsafe(32)
        password_file = LOCAL / "init-password"
        descriptor = os.open(password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(password)
        try:
            run("initdb", ["-D", str(DATA), "-U", USER, "--auth=scram-sha-256", "--pwfile", str(password_file), "--encoding=UTF8", "--locale=C"])
            descriptor = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as stream:
                stream.write(f"DATABASE_URL=postgresql://{USER}:{password}@127.0.0.1:{PORT}/evidence_lab\nLANGSMITH_ENABLED=false\nLANGSMITH_PROJECT=human-genetics-evidence-lab-local\n")
        finally:
            password_file.unlink(missing_ok=True)
    if not ENV.exists():
        raise RuntimeError("Existing data directory has no .env. Restore its configuration; this helper will not reset credentials or delete data.")
    if not running():
        run("pg_ctl", ["-D", str(DATA), "-l", str(LOCAL / "postgres.log"), "-o", f"-h 127.0.0.1 -p {PORT} -k ''", "-w", "start"])
    # Read only our local URL; never print it or pass the password on argv.
    from urllib.parse import urlsplit, unquote
    url_text = next((line.split("=",1)[1] for line in ENV.read_text().splitlines() if line.startswith("DATABASE_URL=")), "")
    url = urlsplit(url_text)
    if url.hostname != "127.0.0.1" or str(url.port) != PORT or url.username != USER or url.path != "/evidence_lab" or url.query or url.fragment:
        raise RuntimeError("The existing .env does not match this helper's local database. It was left unchanged.")
    db_env = {**os.environ, "PGPASSWORD": unquote(url.password or "")}
    options = ["-h", "127.0.0.1", "-p", PORT, "-U", USER]
    exists = run("psql", [*options, "-d", "postgres", "-Atc", "SELECT 1 FROM pg_database WHERE datname='evidence_lab'"], env=db_env).strip()
    if exists != "1":
        run("createdb", [*options, "evidence_lab"], env=db_env)
    print(f"Project PostgreSQL ready at 127.0.0.1:{PORT}. Private settings saved in ignored .env.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "stop", "status"])
    action = parser.parse_args().action
    try:
        if action == "start":
            start()
        elif action == "stop":
            if running():
                run("pg_ctl", ["-D", str(DATA), "-m", "fast", "-w", "stop"])
            print("Project PostgreSQL stopped; data retained.")
        else:
            print("Project PostgreSQL is running." if running() else "Project PostgreSQL is stopped.")
    except (RuntimeError, OSError, ValueError) as error:
        # Our RuntimeErrors contain constants only; never emit generic exceptions.
        print(str(error) if isinstance(error, RuntimeError) else "Local database action failed; configuration values suppressed.", file=sys.stderr)
        raise SystemExit(1) from None
