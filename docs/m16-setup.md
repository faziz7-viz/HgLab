# Clean local setup and verification

The clean install, type check, and production build were verified from commit `111426309c70acb6caad22b0611ee94bb861a8b9`, including the guarded acceptance helpers, on November 22, 2026, on Apple Silicon macOS 26.6.2. The archive started without local configuration, source artifacts, dependencies, or build output. This check reused the machine's npm and uv caches. The fresh run/import/export/removal walkthrough and independent fresh-user test are separate checks recorded in [M16 verification](m16-verification.json).

## Install from committed source

Run from the project root. The private archive can use a newer reviewed commit by changing the revision. For a first installation without cached packages, permit npm and uv to fetch the locked dependencies by omitting `--offline`.

```sh
umask 077
clean_dir=$(mktemp -d "${TMPDIR:-/tmp}/hgel-m16.XXXXXX")
git archive 111426309c70acb6caad22b0611ee94bb861a8b9 | tar -x -C "$clean_dir"
cd "$clean_dir"
npm ci --ignore-scripts --offline --no-audit --no-fund
uv sync --project services/api --frozen --offline
npm run typecheck
npm run build
```

Use Node 25.9.0 and Python 3.14.6 from the version files. The recorded check used npm 11.12.1, uv 0.12.23, and Next.js 16.4.5. PostgreSQL 18.6 binaries were present. The build and install processes inherited only path, home, locale, and temporary-directory settings, with CI mode enabled and Next.js telemetry disabled. The check left the configured database and both app servers untouched.

| Command | Exit | Observed time |
| --- | ---: | ---: |
| `npm ci --ignore-scripts --offline --no-audit --no-fund` | 0 | 2.114 s |
| `uv sync --project services/api --frozen --offline` | 0 | 0.125 s |
| `npm run typecheck` | 0 | 2.106 s |
| `npm run build` | 0 | 2.187 s |

The npm and uv locks had identical SHA-256 values before and after the check.

| Lockfile | SHA-256 |
| --- | --- |
| `package-lock.json` | `dddb186be33d67a003b404aafebd56776e06f4a93a3ff0b83b54427617e0f1ec` |
| `services/api/uv.lock` | `1c32e31026bad9b56f061b63338fcdc23fda096b199992c80de118a18546b0a4` |

The operator's private evidence is in `.local/m16-clean/1114263-diiyvwvt/`. It includes `result.json`, four command logs and `audit.json`. The committed helper `python3 scripts/m16_clean_setup.py <commit>` creates a fresh owner-only attempt; add `--online` when locked packages are absent from machine caches. Run `python3 scripts/m16_artifact_audit.py .local/m16-clean/ATTEMPT` on the printed attempt directory. The separate bounded live acceptance command is documented in the [walkthrough](m16-walkthrough.md).

## Credential and artifact check

The scan examined 524 committed files and 22 generated browser assets. It checked restricted paths, private-key and common provider-token signatures, literal password-bearing PostgreSQL URLs, and six exact local configuration values in memory. Output recorded paths, rule names, and totals. One `.env.example` placeholder and two deterministic rejection canaries in Brief tests accounted for the classified signature matches. There were zero unresolved findings, and no matches in the browser assets. The committed XML is a synthetic parser fixture. The reference artwork and sanitized evidence records are tracked. The M14 discovery fixture contains public server capability/schema metadata.

This check covered the named commit and its generated browser assets. It did not scan Git history, prove the absence of arbitrary credential formats, or replace a final scan of later code.

## Start a local workspace

Follow the [macOS setup and existing-service requirements](../README.md#setup-on-macos) for the first local PostgreSQL instance, followed by the API and web process. The production web and research route contracts use loopback ports 3000 and 8000. Use these ports when checking actual browser import, review, or export actions. If the configured session occupies those ports, schedule a serial handoff and restore its processes after testing. Keep the owner's corpus and trace history in the configured checkout.

Trust only the checked local source configuration and put real credentials in the operator's ignored local configuration. The API needs a loopback PostgreSQL URL; ready snapshots and new reviews also need the approved configured provider services. Start the ingestion worker for imports and snapshot preparation. Start the review worker only for new reviews. Saved review and Brief reads require neither worker.

For an isolated verification of live source actions, use a distinct workspace UUID and owner-only artifact root against the existing approved loopback database. Recheck the [P06 paper's acquisition route and reuse permission](source-manifest.md#p06--paternostro-et-al-2021--selected-first-m03-import) for the retrieved version. Import it, inspect the exact version and coverage, save chunks, and prepare the dense and hybrid snapshots. Run the same question and filters in both modes, compare the same paper basis, inspect citations and partial costs, then checksum the eligible export. Perform removal only on the isolated verification record through the managed action when available. Verify direct source reads, new retrieval, and dependent saved outputs after removal.

The archived build check used no imported paper, application provider call, production browser session, or fresh human participant. Record those outcomes separately from this install evidence.
