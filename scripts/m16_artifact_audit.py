#!/usr/bin/env python3
"""Read frozen source and built client assets. Report paths and rule labels only."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote, urlsplit

REPO = Path(__file__).resolve().parents[1]
SCOPED_NAMES = {
    "DATABASE_URL", "OPENAI_API_KEY", "PINECONE_API_KEY",
    "LANGSMITH_API_KEY", "NEO4J_PASSWORD",
}
SIGNATURES = {
    "private_key_header": re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    "provider_token_prefix": re.compile(rb"(?<![\w-])(?:sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,}|lsv2_(?:pt_|sk_)?[A-Za-z0-9_-]{20,}|pcsk_[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|(?:AKIA|ASIA)[A-Z0-9]{16})"),
    "database_url_with_literal_password": re.compile(rb"postgres(?:ql)?://[^\s:@/]+:[A-Za-z0-9_-]{16,}@"),
}
PUBLIC_FIXTURE = "services/api/tests/fixtures/synthetic_article.xml"
PRIVATE_DIRS = {".local", "data", ".venv", ".next", "node_modules", "private", "raw", "transcripts", "journals"}
CANARY_PATHS = {"apps/web/tests/brief-backend.test.ts", "apps/web/tests/brief-validation.test.ts"}
RAW_SUFFIXES = {".pdf", ".xml", ".vcf", ".bam", ".fastq", ".fasta", ".dump", ".sqlite", ".sqlite3", ".db", ".pem", ".p12", ".pfx", ".key"}

def configured_bytes():
    values = {name: os.environ.get(name, "") for name in SCOPED_NAMES}
    env_file = REPO / ".env"
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            name, sep, value = line.partition("=")
            if sep and name in values and not values[name]:
                values[name] = value.strip().strip("'\"")
    database = values.get("DATABASE_URL")
    try:
        password = urlsplit(database).password if database else None
    except ValueError:
        password = None
    if password:
        values["DATABASE_PASSWORD"] = unquote(password)
    return [value.encode() for value in values.values() if len(value) >= 12]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("attempt", type=Path)
    args=parser.parse_args()
    root=args.attempt.resolve()
    tree=root / "repo"
    report=json.loads((root / "result.json").read_text())
    revision=report["revision"]
    tracked=subprocess.check_output(["git", "ls-tree", "-rz", "--name-only", revision], cwd=REPO)
    names=[os.fsdecode(name) for name in tracked.split(b"\0") if name]
    built=(tree / "apps/web/.next/static")
    clients=[path for path in built.rglob("*") if path.is_file()]
    secrets=configured_bytes()
    found=[]
    classified=[]

    def scan(path, relative, layer):
        if not path.is_file() or path.is_symlink():
            found.append({"layer":layer, "path":relative, "rule":"not_regular_file"})
            return
        content=path.read_bytes()
        for label, pattern in SIGNATURES.items():
            for hit in pattern.finditer(content):
                flag={"layer":layer, "path":relative, "rule":label}
                if relative == ".env.example" and label == "database_url_with_literal_password":
                    if hit[0].split(b":")[-1].startswith(b"replace-"):
                        classified.append({**flag, "disposition":"configuration_placeholder"})
                        continue
                if relative in CANARY_PATHS and label == "provider_token_prefix":
                    if hit[0].split(b"-")[-1] in (b"abcdefghijklmnopqrstuvwxyz0123456789", b"0123456789abcdefghijklmnopqrstuvwxyz", b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"):
                        classified.append({**flag, "disposition":"deterministic_rejection_canary"})
                        continue
                found.append(flag)
        if any(value in content for value in secrets):
            found.append({"layer":layer, "path":relative, "rule":"exact_local_configuration_match"})

    for name in names:
        path=Path(name)
        if (any(part in PRIVATE_DIRS for part in path.parts)
                or (path.name.startswith(".env") and path.name != ".env.example")
                or (path.suffix.lower() in RAW_SUFFIXES and name != PUBLIC_FIXTURE)):
            found.append({"layer":"committed_source", "path":name, "rule":"restricted_artifact_path"})
        scan(tree / name, name, "committed_source")
    for path in clients:
        scan(path, path.relative_to(tree).as_posix(), "built_client")
    summary={"revision":revision, "committed_files":len(names), "built_client_files":len(clients),
             "signature_rules":list(SIGNATURES), "local_configuration_value_checks":len(secrets),
             "restricted_path_rules_applied_to_commit":True, "reviewed_signature_matches":classified, "findings":found}
    (root / "audit.json").write_text(json.dumps(summary, indent=2)+"\n")
    print(json.dumps(summary, indent=2))
    return 1 if found or not names or not clients else 0

if __name__ == "__main__":
    raise SystemExit(main())
