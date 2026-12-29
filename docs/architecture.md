# Architecture, Boundaries & Risk Tiers

Concise architectural map for Radio Paradise Tracker. For API query contracts see [docs/records-api.md](records-api.md); for operations and dashboards see [docs/observability.md](observability.md).

## System Modules & Data Flow

1. **Scheduled Ingestion (`src/main/java/com/radioparadise/tracker/scheduler/`, `client/`)**
   - `SongTrackerScheduler` polls Radio Paradise's Main (`0`), Mellow (`1`), and RockIt! (`2`) channels via `RadioParadiseClient`, waiting until the current song should have ended (at most 90 seconds).
   - Deduplicates ongoing plays using a durable per-channel checkpoint updated **only after** the database transaction commits.
   - Records Micrometer collector metrics (counters/ages) consumed by Prometheus (`observability/prometheus/alerts.yml`).
2. **Persistence & Domain Services (`model/`, `repository/`, `service/`)**
   - `Song` and `PlaybackEvent` entities stored in PostgreSQL with absolute `Instant` timestamps.
   - `SongService.saveOrUpdateSong` is the transactional boundary: song play counters, `firstPlayed`/`lastPlayed` timestamps, and `PlaybackEvent` rows commit or roll back together.
   - `RecordsService` and `RecordsQuery` implement channel/library search, accent-insensitive & typo-tolerant ranking, timezone-aware date filtering, and stable pagination (`id` tie-breaking).
   - `SongDetailsService`, `RecordingLinksService`, and `RecordingBackfillService` enrich songs via `LyricsClient` / `LrclibClient` and `MusicBrainzClient` without overwriting listening statistics.
   - `ExpiringCache` provides bounded-capacity, TTL-expiring, coalesced JVM caches.
3. **HTTP API (`controller/`, `dto/`, `logging/`)**
   - `SongController`, `RecordsController`, and `ApiExceptionHandler` serve DTO snapshots with `Cache-Control: no-store`.
   - `SongPageController` serves the app at `/song/{id}` with that song's link preview, from stored data only.
   - `IndexPageCacheConfig` serves `/` and `/index.html` with `Cache-Control: no-cache`, so browsers pick up a new build's hashed assets right after a deploy.
   - `RequestLoggingFilter` emits structured HTTP access logs ingested by Alloy → Loki.
4. **Frontend (`frontend/src/`)**
   - Vue 3 + Vite SPA (`App.vue`, `components/`, `services/`).
   - Calls `/api/*`, sends browser `timeZone` on history queries, and preserves filters/sorting/pagination in URL hash state.
5. **History Scripts & SQL Migrations (`scripts/`, `scripts/migrations/`)**
   - Python 3 utilities (`archive-rp-history.py`, `import-rp-history.py`, `merge-rp-history.py`) for archiving and importing historical broadcasts (`timeSource = broadcast` vs `observed`).
   - Hand-managed SQL migrations in `scripts/migrations/` — already-applied files are immutable.
6. **Observability & Production Runtime (`observability/`, `compose*.yaml`, `Caddyfile`)**
   - Docker Compose stack on Oracle Always Free VM behind Caddy HTTPS; optional Prometheus, Grafana, Loki, Alloy, Alertmanager, and Blackbox exporter.

7. **Optional online recovery (`scripts/recovery/`, `compose.recovery.yaml`)**
   - A single elected Python worker reconciles bounded RP history against committed observations. It stages no archive-wide merge. New rows carry station times, canonical source keys and per-incident provenance.
   - PostgreSQL transaction advisory lock `(127935, hashtext(channel))` protects both writers before reading playback or song state. The scheduler still advances its in-memory key only after commit. Keep the [compatibility gate and rollback order](recovery.md#prepare-a-host) when changing either writer.
   - A fresh transaction verifies the committed keys, aggregates and checkpoint before recording success and enqueuing mail. PostgreSQL holds control revisions, pending work, coverage, the outbox and weekly history.

8. **Optional advisory investigation (`scripts/investigation/`, `compose.investigation.yaml`)**
   - A separate login reads bounded recovery views. A local SQLite volume owns claims, observations and budgets. Only the investigator can receive an explicitly enabled Gemini key.
   - The existing dispatcher reads a versioned, read-only projection and checks live incident identity before delivery. See the [runbook](investigation.md) for operating boundaries, offline verification and rollback.

## Risk Tiers & Change Boundaries

| Risk Tier | Paths / Areas | Why | Required Proof |
| --- | --- | --- | --- |
| **High** | Online recovery writes and rollout, `SongService.java`, `SongTrackerScheduler.java`, `model/`, `repository/`, `scripts/migrations/`, `RecordsController.java`, `SongController.java`, `docs/records-api.md`, `.github/workflows/deploy.yml`, `.github/workflows/protected-verify.yml`, `compose*.yaml` | Irreversible data corruption, broken play deduplication, broken public API/timezone contracts, or production outage | `task check:full` (with disposable Postgres), explicit rollback note, and passing `protected-verify` CI |
| **Medium** | Other `src/main/java/**`, `scripts/*.py`, `frontend/src/services/**`, `observability/prometheus/alerts.yml`, `AGENTS.md`, `.github/CODEOWNERS`, `Taskfile.yml` | Behavior changes, cache/enrichment regressions, alerting or workflow drift | `task check` + `task test:scripts` (and `task test:postgres` if touching SQL/queries) |
| **Low** | `frontend/src/components/**` (UI-only), `docs/**` (non-contract), `README.md`, screenshots | Reversible UI or documentation updates | `task check` (or frontend build/test for UI changes) |

## Protected Behavioral Invariant Tests

These existing test suites guard the repository's durable invariants and are re-verified from the `main` baseline on PRs by `.github/workflows/protected-verify.yml`:

- **Transactional playback & deduplication:** `src/test/java/com/radioparadise/tracker/service/PlaybackRecordingTest.java`, `src/test/java/com/radioparadise/tracker/service/SongServiceTest.java`, `src/test/java/com/radioparadise/tracker/service/SongDetailsServiceTest.java`, `src/test/java/com/radioparadise/tracker/service/ExpiringCacheTest.java`
- **Collector metrics & timestamps:** `src/test/java/com/radioparadise/tracker/scheduler/SongTrackerMetricsTest.java`, `src/test/java/com/radioparadise/tracker/model/TrackRecordTimeTest.java`, `src/test/java/com/radioparadise/tracker/service/RecordsQueryTest.java`
- **Disposable PostgreSQL query & migration contracts:** `src/test/java/com/radioparadise/tracker/records/RecordsPostgresTest.java`, `src/test/java/com/radioparadise/tracker/records/SongIndexMigrationPostgresTest.java`, `src/test/java/com/radioparadise/tracker/records/TimestampMigrationPostgresTest.java` (invoked via `scripts/test-records-postgres.sh`)
- **History archive & import contracts:** `scripts/test_archive_rp_history.py`, `scripts/test_import_rp_history.py`, `scripts/test_merge_rp_history.py`, `scripts/test-import-rp-history-postgres.sh`

## Solo-Maintainer Governance Compensations

This repository is solo-maintained (`@alpercandemir`), so multi-engineer principal separation does not apply. Integrity is compensated by:

1. **Unconditional `main`-baseline CI:** `.github/workflows/protected-verify.yml` overlays `main`-branch invariant tests onto PR code so a PR cannot silently weaken tests to turn CI green.
2. **Commit-checked deployment:** `.github/workflows/deploy.yml` validates that the deployed image SHA is a full 40-char ancestor of `origin/main` and runs a post-deploy HTTPS smoke check, with one-click SHA rollback via `workflow_dispatch`.
3. **Structured PR proof:** `.github/pull_request_template.md` captures exact verification commands, risk tier, and rollback notes before merge.
4. **Optional GitHub Rulesets:** Requiring `ci` and `protected-verify` on `main` in GitHub Settings → Rulesets enforces checks even on solo merges.
