# Radio Paradise Tracker — Agent Context Router

Continuous tracker and dashboard for Radio Paradise's Main, Mellow, and RockIt! mixes (Java 25 / Spring Boot 4 / PostgreSQL backend, Vue 3 / Vite frontend, Python history scripts, Prometheus/Grafana/Loki observability).

## Repository Map & Context Routing

| Area | Path | Read First |
| --- | --- | --- |
| Backend (Java 25 / Spring Boot) | `src/main/java`, `src/test/java`, `pom.xml` | [docs/java-coding-guidelines.md](docs/java-coding-guidelines.md), [docs/architecture.md](docs/architecture.md) |
| Frontend (Vue 3 / Vite) | `frontend/src`, `frontend/package.json` | [frontend/README.md](frontend/README.md), [docs/records-api.md](docs/records-api.md) |
| API & query contracts | `src/main/java/.../controller/` | [docs/records-api.md](docs/records-api.md), [docs/database-index-review.md](docs/database-index-review.md) |
| History scripts & migrations | `scripts/`, `scripts/migrations/` | [docs/architecture.md](docs/architecture.md) |
| Observability & runbooks | `observability/`, `compose.observability.yaml` | [docs/observability.md](docs/observability.md), [observability/README.md](observability/README.md) |
| Deployment & CI | `.github/workflows/`, `compose*.yaml`, `Dockerfile` | [README.md — Deploy to a server](README.md#deploy-to-a-server) |
| Overview & setup | `README.md`, `Taskfile.yml` | [README.md](README.md) |
| Product decisions & trust boundaries | All areas | [Product principles](docs/PRODUCT.md), [security boundaries](docs/SECURITY.md) |
| Behavioral verification & maintenance | Tests, skills, routines | [Verification guide](docs/VERIFY.md), [report-only routines](docs/ROUTINES.md) |

## Standard Verification Commands

Use `$repo-verify` in Codex or `/repo-verify` in Claude Code to select checks by change and behavior.
Run [Taskfile.yml](Taskfile.yml) tasks or the underlying native commands directly.

- **Fast local verification (no Docker):** `task check`
  - Runs `./mvnw -B -ntp verify`, `npm --prefix frontend test`, and `npm --prefix frontend run build`.
- **Python script unit tests:** `task test:scripts`
  - Runs `python3 -m unittest discover -s scripts -p 'test_*.py' -v`.
- **Disposable PostgreSQL integration tests (requires Docker):**
  - `task test:postgres` (`bash scripts/test-records-postgres.sh`) — required for persistence, transaction, query, or migration changes.
  - `task test:postgres:import` (`bash scripts/test-import-rp-history-postgres.sh`) — required for history import/archive changes.
  - Never point Postgres integration tests at an existing application database; the scripts create disposable containers.
- **Full CI-parity verification (requires Docker):** `task check:full`
- **Browser journeys (run in CI, not in `task check:full`):** `task test:browser:install` once, then `task test:browser` for UI behavior.

## Hard Invariants & High-Risk Boundaries

See [docs/architecture.md](docs/architecture.md) for the full risk-tier table. Always preserve:

- **Transactional playback recording:** Keep `SongService.saveOrUpdateSong` transactional so song counters, timestamps, and playback events commit or roll back together. Preserve the durable per-channel playback checkpoint and `SongTrackerScheduler`'s update-after-commit ordering.
- **Caching & HTTP headers:** Preserve bounded cache capacities, TTLs, coalesced loads, and DTO snapshots. HTTP responses use `Cache-Control: no-store`. Song-detail updates must not overwrite listening statistics.
- **Timestamps & API contracts:** Store song and playback timestamps as absolute instants. Preserve API timestamps, timezone-aware date filters, supported query parameters, validation messages, stable pagination ordering, and collector metric names/tags.
- **Immutable SQL migrations:** Never rewrite an already-applied SQL migration in `scripts/migrations/` solely for style.
- **Java style:** When editing Java under `src/`, follow [docs/java-coding-guidelines.md](docs/java-coding-guidelines.md) (4-space indentation, explicit imports, shallow control flow, no unrequested dependencies or Checkstyle/formatter plugins).
- **Protected governance & deploy paths:** `.github/workflows/ci.yml`, `.github/workflows/deploy.yml`, `.github/workflows/protected-verify.yml`, `.github/CODEOWNERS`, `AGENTS.md`, and `scripts/migrations/` are High-risk. Do not weaken, delete, or skip failing tests or CI checks to make a change pass.

## Code Review Rules

- Follow [REVIEW.md](REVIEW.md). Review original intent, the raw diff including new files, relevant contracts and verification evidence independently.
- Prioritize data integrity, transaction and checkpoint ordering, query and cache costs, and observable regressions. Cite the trigger, impact and missing proof.
- Preserve human approval, ownership and protected verification. Keep automated findings advisory.

## Repo Memory & Pruning Cadence

- **Twice Rule:** Do not add one-off fixes to `AGENTS.md`. Promote a lesson only after the same mistake occurs twice, following the 4-rung Escalation Ladder: (1) automate in tests/verify, (2) encode in architecture/contract docs, (3) add a brief routing pointer in `AGENTS.md`, (4) escalate to protected CI.
- **Pruning:** Keep this file `<= 150` lines. Review monthly (or when architecture/commands change) and delete stale pointers rather than appending indefinitely.
