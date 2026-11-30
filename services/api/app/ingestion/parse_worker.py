"""Parse untrusted source bytes in a credential-free, resource-bounded child."""

import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time

from .contracts import IngestionError, MAX_BYTES, ParsedSource

PARSE_TIMEOUT_SECONDS = 20
MAX_OUTPUT_BYTES = 64 * 1024 * 1024
MEMORY_BYTES = 1024 * 1024 * 1024


def _limits():
    resource.setrlimit(resource.RLIMIT_CPU, (10, 11))
    # Darwin rejects RLIMIT_AS/RSS/DATA; enforce its memory budget through the
    # parent's live RSS watchdog. Linux enforces address space directly.
    if sys.platform != "darwin":
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))


def parse_isolated(path: Path, media_type: str) -> ParsedSource:
    if media_type not in ("application/xml", "application/pdf"):
        raise IngestionError("UNSUPPORTED_TYPE")
    try:
        source = Path(path).resolve(strict=True)
        if not source.is_file() or source.stat().st_size > MAX_BYTES:
            raise IngestionError("TOO_LARGE")
        # A regular file sink plus RLIMIT_FSIZE bounds output without a pipe
        # buffer deadlock or unbounded subprocess.communicate allocation.
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen([sys.executable, "-m", "app.ingestion.parse_worker", "--child", str(source), media_type], cwd=Path(__file__).resolve().parents[2], env={"PATH": os.defpath, "PYTHONIOENCODING": "utf-8", "PYTHONHASHSEED": "0"}, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL, preexec_fn=_limits)
            try:
                deadline = time.monotonic() + PARSE_TIMEOUT_SECONDS
                while process.poll() is None:
                    if time.monotonic() >= deadline:
                        raise IngestionError("PARSE_FAILED")
                    if sys.platform == "darwin":
                        rss = subprocess.run(["/bin/ps", "-o", "rss=", "-p", str(process.pid)], capture_output=True, timeout=1, env={"PATH": os.defpath}, check=False)
                        if rss.returncode == 0 and rss.stdout.strip() and int(rss.stdout.strip()) * 1024 > MEMORY_BYTES:
                            raise IngestionError("PARSE_FAILED")
                    time.sleep(0.05)
                if process.returncode != 0:
                    raise IngestionError("PARSE_FAILED")
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=2)
            output.seek(0)
            payload = output.read(MAX_OUTPUT_BYTES + 1)
        if len(payload) > MAX_OUTPUT_BYTES:
            raise IngestionError("PARSE_FAILED")
        result = json.loads(payload)
        if "error" in result:
            code = result["error"]
            if code not in {"TOO_LARGE", "UNSUPPORTED_TYPE", "UNREADABLE_SOURCE", "PARSE_FAILED", "SECRET_CONTENT"}:
                code = "PARSE_FAILED"
            raise IngestionError(code)
        return ParsedSource.model_validate(result)
    except IngestionError:
        raise
    except Exception:
        raise IngestionError("PARSE_FAILED") from None


def _child(path, media_type):
    # No LangSmith hooks, logging, model calls or credentials in this process.
    from .parsers import parse_source
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
        result = parse_source(data, media_type).model_dump_json()
    except IngestionError as error:
        result = json.dumps({"error": error.code})
    except Exception:
        result = json.dumps({"error": "PARSE_FAILED"})
    sys.stdout.write(result)


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "--child":
        raise SystemExit(2)
    _child(sys.argv[2], sys.argv[3])
