---
plan_version: "1.0"
repo_archetype: established-app-or-service
adoption_scope: full-playground
readiness: READY_WITH_WARNINGS
approval_status: approved
approved_by: "@alpercandemir"
approved_at: "2026-12-06"
approved_steps: all
base_revision: 519229f98a4d76887f3f2cc6abd71981f55d93fa
applied_revision: working-tree
lifecycle_state: completed
last_updated: 2026-12-06
---

# Reflexive Engineering Adoption Plan

## Repository Assessment
- **Verified facts:**
  - **VCS & host:** GitHub (`git@github.com:alpercandemir/rparadise-tracker.git`), default branch `main`, HEAD `519229f98a4d76887f3f2cc6abd71981f55d93fa`.
  - **Backend:** Java 25, Spring Boot 4.0.1, Spring Data JPA, PostgreSQL, Lombok, Maven Wrapper (`./mvnw`), Actuator + Micrometer Prometheus (`pom.xml`, `src/main/java/com/radioparadise/tracker/`).
  - **Frontend:** Vue 3, Vite 5, Chart.js (`frontend/package.json`, `frontend/src/`).
  - **Scripts & migrations:** Python 3 history archive/import/merge scripts and SQL migrations (`scripts/`, `scripts/migrations/`).
  - **Task runner:** `Taskfile.yml` provides `check` (`test:backend`, `test:frontend`, `build:frontend`), `test:postgres`, and Docker/dev helpers.
  - **Tests:** 18 Java test classes (`src/test/java`, including 3 Docker-backed Postgres/migration tests), 6 frontend Node test suites (`frontend/src/services/*.test.js`), 3 Python test files (`scripts/test_*.py`), 2 Postgres shell test scripts (`scripts/test-records-postgres.sh`, `scripts/test-import-rp-history-postgres.sh`), and Prometheus alert tests (`observability/prometheus/alerts.test.yml`).
  - **CI/CD & governance:** `.github/workflows/ci.yml` (PR & `main` push: Maven verify, Postgres tests, `test_archive_rp_history.py`, frontend test/build, ARM64 Docker build, GHCR publish), `.github/workflows/deploy.yml` (Oracle VM SSH deploy with SHA validation, `environment: production`, post-deploy health curl, rollback via `workflow_dispatch`), and `.github/CODEOWNERS` (`* @alpercandemir`).
  - **Context routing:** Root `AGENTS.md` exists (225 lines; primarily Java coding guidelines plus 25 lines of repo-specific constraints). No conflicting `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, or `copilot-instructions.md`.
  - **Docs & observability:** `README.md`, `docs/records-api.md`, `docs/database-index-review.md`, `docs/observability.md`, `docs/oracle-deployment.md`, and full Prometheus/Grafana/Loki/Alloy/Alertmanager/Blackbox stack in `observability/` and `compose.observability.yaml`.
  - **Missing:** `.github/pull_request_template.md`, `docs/architecture.md`, main-baseline protected CI workflow, and documented repo-memory/pruning cadence.
- **Reasonable inferences:**
  - Established, production-deployed full-stack application (`established-app-or-service`) with strong testing, deployment hygiene, and observability already in place.
  - High-blast-radius boundaries: transactional playback recording & deduplication (`SongService.saveOrUpdateSong`, `SongTrackerScheduler`), already-applied and new SQL migrations (`scripts/migrations/`), public API query/pagination/timezone contracts (`docs/records-api.md`, `RecordsController`, `SongController`), and production SSH deployment (`.github/workflows/deploy.yml`, `compose*.yaml`).
- **Unknowns & conflicts:**
  - No conflicting agent instruction files exist.
  - Remote GitHub branch ruleset / required-status-check settings on `main` cannot be inspected from local git and require manual verification in GitHub settings after workflow creation (`GAP-008`).

### Current Playbook Capability Map
| Playbook Area | Status | Observed Evidence |
| --- | --- | --- |
| Context routing | Partially implemented | `AGENTS.md` (225 lines; exceeds <=150-line router target and omits frontend, scripts, observability, `Taskfile.yml`, and `docs/` routing) |
| Architecture & boundaries | Partially implemented | Brief section in `README.md`, API contract in `docs/records-api.md`, index/perf docs in `docs/`; no dedicated `docs/architecture.md` or risk-tier boundary map |
| Repeatable verify command | Partially implemented | `Taskfile.yml` `check` runs backend Maven verify + frontend test/build, `test:postgres` runs records Postgres tests; Python script tests and full CI-parity target not yet wired |
| Durable behavioral checks & contracts | Implemented | 18 Java test suites (incl. 3 Postgres migration/query integration tests), 6 frontend tests, 3 Python test suites, Prometheus `alerts.test.yml`, `docs/records-api.md` |
| Protected governance & CI | Partially implemented | `.github/CODEOWNERS` (`* @alpercandemir`), least-privilege `.github/workflows/ci.yml` and `deploy.yml`; no main-baseline protected CI overlay yet |
| PR proof & risk tiers | Missing | No `.github/pull_request_template.md` or documented Low/Medium/High risk tier guide |
| Observability & rollout safety | Implemented | `observability/` (Prometheus, Grafana, Loki, Alloy, Alertmanager, Blackbox), `docs/observability.md` runbook, `deploy.yml` rollback (`image_sha`) & post-deploy smoke check |
| Repo memory & pruning cadence | Missing | No documented Twice Rule, Escalation Ladder, or monthly `AGENTS.md` pruning cadence |

## Capabilities to Preserve
- Existing Maven build and Java 25 / Spring Boot 4.0.1 toolchain (`pom.xml`, `./mvnw -B -ntp verify`, no unrequested dependencies or Checkstyle/formatter plugins).
- Existing frontend toolchain (`frontend/package.json`, `npm --prefix frontend test`, `npm --prefix frontend run build`).
- Existing `Taskfile.yml` task names (`check`, `test:backend`, `test:frontend`, `test:postgres`, `build:frontend`, `dev:*`, `docker:*`) and behavior.
- Existing `.github/workflows/ci.yml` and `.github/workflows/deploy.yml` untouched (no changes to production deploy flow, GHCR publish, or existing CI check names).
- Existing Java coding guidelines content in `AGENTS.md` (preserved verbatim when extracted to `docs/java-coding-guidelines.md`) and all repository-specific invariants (`SongService.saveOrUpdateSong` transactionality, bounded caches, `no-store`, absolute timestamps, immutable SQL migrations).
- Existing observability stack (`observability/`, `compose.observability.yaml`, `docs/observability.md`) and all test suites.

## Human Decisions & Accepted Assumptions
- **DEC-001 (Adoption scope):** Adopt `full-playground` — concise `AGENTS.md` router, aligned `Taskfile.yml` verify commands, `docs/architecture.md` boundary & risk-tier map, PR proof template, separate main-baseline protected CI workflow, and repo-memory/pruning cadence.
- **DEC-002 (Team & governance):** Repository is solo-maintained by `@alpercandemir`. Keep `@alpercandemir` in `.github/CODEOWNERS`; multi-engineer principal separation is `Not applicable` and compensated by automated main-baseline CI, structured PR proof, and optional GitHub branch rulesets.
- **DEC-003 (`AGENTS.md` restructuring):** Extract the detailed Java coding guidelines from root `AGENTS.md` verbatim into `docs/java-coding-guidelines.md`, and convert root `AGENTS.md` into a concise (`<= 150` lines) cross-stack context router linking to `docs/java-coding-guidelines.md`, `docs/architecture.md`, `Taskfile.yml`, `frontend/`, `scripts/`, `observability/`, and `docs/`.
- **DEC-004 (Protected CI & High-risk boundaries):** Add a new, separate main-baseline protected CI workflow (`.github/workflows/protected-verify.yml`) without modifying `ci.yml` or `deploy.yml`. Designate persistence/playback transactions (`SongService.saveOrUpdateSong`, `SongTrackerScheduler`), SQL migrations (`scripts/migrations/`), API contracts (`docs/records-api.md`, controllers/DTOs), and production deployment (`.github/workflows/deploy.yml`, `compose*.yaml`) as High-risk boundaries.

## Gaps & Readiness

| ID | Category | Status | Playbook Area | Description | Supporting Evidence | Severity & Impact | Recommended Resolution | Human Input Required | Dependent Steps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| GAP-001 | Resolvable | RESOLVED | Context routing | Root `AGENTS.md` is 225 lines (>150-line router target), focuses mainly on Java style, and omits routing for `frontend/`, `scripts/`, `observability/`, `Taskfile.yml`, and `docs/` | `wc -l AGENTS.md` = 225; verified file contents | Medium: stateless agents lack cross-stack routing and may miss verify/docs entry points | Move Java style guide verbatim to `docs/java-coding-guidelines.md`; rewrite root `AGENTS.md` as <=150-line cross-stack router preserving all repo invariants | No (approved via DEC-003) | STEP-01 |
| GAP-002 | Resolvable | RESOLVED | Architecture & boundaries | No consolidated architecture, module boundary, and risk-tier map exists | `README.md` has 12-line overview; boundaries scattered across `AGENTS.md` and `docs/` | Medium: agents must reconstruct module seams and High-risk paths from source | Create concise `docs/architecture.md` mapping backend, frontend, scripts, observability, data flows, and Low/Medium/High risk boundaries | No (approved via DEC-001, DEC-004) | STEP-02 |
| GAP-003 | Resolvable | RESOLVED | Repeatable verify command | `Taskfile.yml` `check` omits Python script unit tests and lacks a full CI-parity target covering Docker-backed Postgres tests | `Taskfile.yml` vs `.github/workflows/ci.yml` (`test_archive_rp_history.py`, `test-import-rp-history-postgres.sh`) | Medium: local `task check` diverges from CI checks | Add `test:scripts` and `check:full` (wrapping `check` + `test:scripts` + Postgres integration scripts) to `Taskfile.yml` while keeping fast `check` backward-compatible | No | STEP-03 |
| GAP-004 | Resolvable | RESOLVED | Durable behavioral checks & contracts | Critical behavioral/invariant tests exist across Java, Postgres, frontend, and Python but are not cataloged or run from a main-baseline check | `src/test/java/com/radioparadise/tracker/records/`, `PlaybackRecordingTest.java`, `SongServiceTest.java`, `scripts/test_*.py` | Medium: PRs modifying both code and tests could weaken invariant coverage undetected | Document protected invariant test list in `docs/architecture.md` and execute main-baseline tests on PRs in `.github/workflows/protected-verify.yml` | No (approved via DEC-004) | STEP-02, STEP-04 |
| GAP-005 | Resolvable | RESOLVED | Protected governance & CI | No tamper-resistant main-baseline CI workflow exists; `.github/CODEOWNERS` only has catch-all `* @alpercandemir` | `.github/workflows/` has only `ci.yml` and `deploy.yml`; `.github/CODEOWNERS` has 1 line | Medium: governance/agent files and protected tests lack explicit main-baseline enforcement | Add `.github/workflows/protected-verify.yml` running `main`-baseline invariant tests against PR code; annotate `.github/CODEOWNERS` for governance & High-risk paths | No (approved via DEC-002, DEC-004) | STEP-04, STEP-05 |
| GAP-006 | Resolvable | RESOLVED | PR proof & risk tiers | No PR template exists to standardize verification proof, risk-tier declaration, and rollback notes | `.github/` has no `pull_request_template.md` | Low: PR review relies on ad-hoc descriptions | Add lean `.github/pull_request_template.md` with verification proof, non-authoritative risk tier, and High-risk checklist | No (approved via DEC-001) | STEP-06 |
| GAP-007 | Resolvable | RESOLVED | Repo memory & pruning cadence | No documented Twice Rule, Escalation Ladder, or `AGENTS.md` pruning cadence | Checked `AGENTS.md`, `README.md`, `docs/` | Low: agent instructions can grow stale without a lightweight maintenance rule | Add concise repo-memory & pruning section to root `AGENTS.md` (Twice Rule, Escalation Ladder, monthly pruning) | No (approved via DEC-001) | STEP-01 |
| GAP-008 | Non-blocking | OPEN | Protected governance & CI | GitHub branch ruleset / required status check (`protected-verify`) activation on `main` cannot be verified or configured from local git | Local repo only; GitHub UI/API settings external | Low (solo repo): `protected-verify.yml` runs on PRs, but enforcement as a required check needs manual GitHub ruleset setup | After merging `STEP-04`, optionally add `protected-verify` and `ci` as required status checks in GitHub Settings → Branches / Rulesets | Optional manual follow-up in GitHub UI | None |
| GAP-009 | Not applicable | RESOLVED | Protected governance & CI | Multi-engineer principal separation (distinct human author and reviewer) does not apply to a solo-maintained repository | DEC-002; `.github/CODEOWNERS` (`* @alpercandemir`) | N/A | Document solo compensations (main-baseline CI, PR proof checklist, `deploy.yml` SHA ancestor validation) in `docs/architecture.md` | No | None |
| GAP-010 | Deferred | OPEN | Architecture & boundaries | No automated architectural boundary tests (e.g., ArchUnit) enforcing package layering | `pom.xml` has no ArchUnit dependency | Low: codebase is compact (~30 main Java classes) and clean | Defer until backend module count grows or boundary violations recur (Twice Rule trigger) | No | None |

## Implementation Steps

| Step | Status | Depends On | Action & Justification | Files to Create / Modify | Verification Criteria |
| --- | --- | --- | --- | --- | --- |
| STEP-01 | completed | GAP-001, GAP-007 | Extract Java coding guidelines verbatim to `docs/java-coding-guidelines.md` and rewrite root `AGENTS.md` as a concise (`<= 150` lines) cross-stack router covering backend, frontend, scripts, observability, verify commands, critical invariants, and repo-memory/pruning cadence | Create `docs/java-coding-guidelines.md`; Modify `AGENTS.md` | `AGENTS.md` <= 150 lines; all Java rules preserved verbatim in `docs/java-coding-guidelines.md`; all relative links resolve; `doctor-check` PASS |
| STEP-02 | completed | GAP-002, GAP-004 | Create concise `docs/architecture.md` documenting system modules, data flows, High/Medium/Low risk boundaries, protected invariant tests, and solo-maintainer governance compensations | Create `docs/architecture.md` | All referenced paths/classes exist; High-risk boundaries match DEC-004; linked from `AGENTS.md` |
| STEP-03 | completed | GAP-003 | Add `test:scripts` (Python unittest discovery for `scripts/test_*.py`), `test:postgres:import` (`scripts/test-import-rp-history-postgres.sh`), and `check:full` tasks to `Taskfile.yml` without breaking existing `check` or `test:*` targets | Modify `Taskfile.yml` | Existing `task check` behavior preserved; `task --list` valid YAML; Python unit tests pass locally |
| STEP-04 | completed | GAP-004, GAP-005 | Add tamper-resistant `.github/workflows/protected-verify.yml` on `pull_request` to `main` that overlays `main`-baseline protected invariant tests (playback/song service tests, Postgres migration/records tests, script tests) onto PR code with minimal `contents: read` permissions; leave `ci.yml` and `deploy.yml` untouched | Create `.github/workflows/protected-verify.yml` | Valid GitHub Actions YAML; `permissions: contents: read`; `ci.yml` and `deploy.yml` unchanged |
| STEP-05 | completed | GAP-005 | Update `.github/CODEOWNERS` to retain `* @alpercandemir` while explicitly documenting ownership of governance, agent-routed docs, protected workflows, migrations, and deploy configs | Modify `.github/CODEOWNERS` | Valid CODEOWNERS syntax; `@alpercandemir` owns `*` and all explicit High-risk/governance paths |
| STEP-06 | completed | GAP-006 | Add lean `.github/pull_request_template.md` with summary, verification proof (`task check` / `task check:full`), non-authoritative risk tier (Low / Medium / High), and High-risk/migration/rollback checklist | Create `.github/pull_request_template.md` | Concise Markdown template; aligns with `Taskfile.yml` commands and `docs/architecture.md` risk tiers |

## Integration with Existing Workflows
- **Local development:** `task check` stays fast and Docker-free for rapid iteration; `task test:scripts` adds fast Python script checks; `task check:full` provides a single command matching CI's Maven + Postgres + Python + frontend checks before opening a PR.
- **CI/CD:** `.github/workflows/ci.yml` and `.github/workflows/deploy.yml` remain completely unmodified. `.github/workflows/protected-verify.yml` runs as an additive PR check against `main`-baseline tests, so existing publish and Oracle VM deploy triggers are unaffected.
- **Agent & contributor workflows:** Root `AGENTS.md` becomes the single <=150-line entry point routing agents to `docs/java-coding-guidelines.md`, `docs/architecture.md`, `docs/records-api.md`, `docs/observability.md`, and `Taskfile.yml`.

## Deferred Improvements
- **GAP-010 (Architectural boundary tests):** Introduce ArchUnit or equivalent package-boundary checks only if the backend grows significantly or layering violations recur under the Twice Rule.
- **GAP-008 (External GitHub ruleset activation):** Manually enable `protected-verify` and `ci` as required checks on `main` in GitHub repository settings once `STEP-04` is merged to `main`.

## Risks & Rollback
- **Risks:**
  - `protected-verify.yml` overlays `main`-baseline tests onto PR code; intentional breaking test refactors (e.g., renaming internal test helper signatures) may legitimately fail `protected-verify` until coordinated across PRs or overridden by the repo owner.
  - Extracting Java rules from `AGENTS.md` to `docs/java-coding-guidelines.md` requires agents to follow the link when editing Java files; keeping the critical repo-specific invariants directly in `AGENTS.md` mitigates this.
- **Rollback:**
  - Every step creates or updates documentation, task-runner wrappers, or additive GitHub workflow/template files with zero application source or database schema changes.
  - All changes can be reverted cleanly via `git revert` with zero impact on the running application, existing `ci.yml`, or `deploy.yml`.

## Execution & Verification Log
- **2026-12-06 (init):** Plan generated at `519229f98a4d76887f3f2cc6abd71981f55d93fa` (`readiness: READY_WITH_WARNINGS`, `approval_status: pending`).
- **2026-12-06 (setup):** Approved (`all`) by `@alpercandemir`. Completed `STEP-01` through `STEP-06` (`applied_revision: working-tree`, `lifecycle_state: completed`).
  - `wc -l AGENTS.md` -> `45` (<= 150 lines), exit 0.
  - `ruby -ryaml -e "YAML.load_file('Taskfile.yml'); YAML.load_file('.github/workflows/protected-verify.yml')"` -> `YAML OK`, exit 0.
  - `task --list` -> valid Taskfile with `check`, `check:full`, `test:scripts`, `test:postgres`, `test:postgres:import`, exit 0.
  - `./mvnw -B -ntp verify` -> `Tests run: 208, Failures: 0, Errors: 0, Skipped: 34` (`BUILD SUCCESS`), exit 0.
  - `npm --prefix frontend test && npm --prefix frontend run build` -> `29 pass, 0 fail`, Vite build succeeded, exit 0.
  - `python3 -m unittest discover -s scripts -p 'test_*.py' -v` -> `Ran 38 tests, OK (skipped=13)`, exit 0.
  - Note: Docker-backed Postgres integration tests (`task test:postgres`, `task test:postgres:import`) were not run because no application code, SQL migrations, or query logic changed.
