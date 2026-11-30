#!/usr/bin/env python3
"""Rebuild committed trees in private scratch space without DB, providers or inherited keys."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time

REPO = Path(__file__).resolve().parents[1]
SCRATCH = REPO / ".local" / "m16-clean"
LOCKS = ("package-lock.json", "services/api/uv.lock")
COMMANDS = (
    ("npm-ci", ["npm", "ci", "--ignore-scripts", "--offline", "--no-audit", "--no-fund"]),
    ("uv-sync", ["uv", "sync", "--project", "services/api", "--frozen", "--offline"]),
    ("typecheck", ["npm", "run", "typecheck"]),
    ("build", ["npm", "run", "build"]),
)

def hash_locks(tree):
    return {name: hashlib.sha256((tree / name).read_bytes()).hexdigest() for name in LOCKS}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", help="Existing local committed revision")
    parser.add_argument("--online", action="store_true", help="Allow fetching locked dependencies when local caches are empty")
    args = parser.parse_args()
    os.umask(0o077)
    revision = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", args.revision + "^{commit}"],
        cwd=REPO, text=True,
    ).strip()
    SCRATCH.mkdir(parents=True, exist_ok=True, mode=0o700)
    attempt = Path(tempfile.mkdtemp(prefix=revision[:7] + "-", dir=SCRATCH))
    tree = attempt / "repo"
    tree.mkdir()
    with subprocess.Popen(["git", "archive", revision], cwd=REPO, stdout=subprocess.PIPE) as archive:
        extracted = subprocess.run(["tar", "-x", "-C", tree], stdin=archive.stdout, check=False)
        archive.stdout.close()
        if extracted.returncode or archive.wait():
            raise RuntimeError("Committed source archive failed")
    absent = (".env", "data/artifacts", ".local", "node_modules", "apps/web/.next", "services/api/.venv")
    if any((tree / name).exists() for name in absent):
        raise RuntimeError("Unexpected preexisting private files or dependency/build output")

    environment = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "LANG") if key in os.environ}
    environment.update(CI="1", NEXT_TELEMETRY_DISABLED="1")
    version_commands = {
        "node": ["node", "--version"], "npm": ["npm", "--version"], "uv": ["uv", "--version"],
        "python": ["python3", "--version"],
    }
    pg_override = os.environ.get("HGEL_PG_BIN")
    pg_binary = shutil.which("postgres") or (
        str(Path(pg_override) / "postgres") if pg_override else "/opt/homebrew/opt/postgresql@18/bin/postgres"
    )
    if Path(pg_binary).is_file():
        version_commands["postgres_binary"] = [pg_binary, "--version"]
    versions = {key: subprocess.check_output(command, cwd=tree, env=environment, text=True).strip()
                for key, command in version_commands.items()}
    report = {
        "revision": revision, "operating_system": platform.platform(), "architecture": platform.machine(),
        "versions": versions, "locked_versions": {key: (tree / key).read_text().strip()
                                                    for key in (".node-version", ".python-version")},
        "initially_absent": list(absent), "lock_sha256_before": hash_locks(tree), "commands": [],
        "db_started": False, "app_provider_requests": False, "human_walkthrough": False,
    }
    print("Private clean setup:", attempt.relative_to(REPO), flush=True)
    for name, configured_command in COMMANDS:
        command = [part for part in configured_command if not (args.online and part == "--offline")]
        before = time.monotonic()
        with (attempt / (name + ".log")).open("w") as log:
            status = subprocess.run(command, cwd=tree, env=environment, stdout=log, stderr=subprocess.STDOUT).returncode
        row = {"command": command, "exit": status, "elapsed_seconds": round(time.monotonic() - before, 3),
               "log": name + ".log"}
        report["commands"].append(row)
        print(name, "exit", status, flush=True)
        if status:
            break
    report["lock_sha256_after"] = hash_locks(tree)
    report["lockfiles_unchanged"] = report["lock_sha256_before"] == report["lock_sha256_after"]
    (attempt / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    return 0 if len(report["commands"]) == len(COMMANDS) and not status and report["lockfiles_unchanged"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
