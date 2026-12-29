# Verify a change

Use this procedure directly, with `$repo-verify` in Codex or with
`/repo-verify` in Claude Code. Add the intended behavior or a base revision
when useful, for example `/repo-verify Check recovery after a failed playback insert`.
Both skills use this guide. [Taskfile.yml](../Taskfile.yml) owns the commands.
If the skill is unavailable, ask the agent to follow `docs/VERIFY.md` directly.

## Select the checks

1. Start from the original intent. Run `git status --short --untracked-files=all`
   and `git diff HEAD`. For a branch also inspect `git diff <base>...HEAD`
   against the intended base. Include new files and affected callers. For a
   clean tree with no narrower request, run `task check` and report its scope.
2. Identify the failure a user, collector or operator would see. Use the union
   of the applicable rows below. Respect the stricter requirement in
   [AGENTS.md](../AGENTS.md) and the [risk tiers](architecture.md#risk-tiers--change-boundaries).
   A test-only change needs the suite that actually executes that test.
3. Run from the repository root with Task v3, Java 25, Node 24 and Python 3.11+
   as needed. Run `npm --prefix frontend ci` on a fresh checkout or changed
   lockfile. Use a local Docker daemon for database suites.

| Changed area or effect | Local checks | Evidence to look for |
| --- | --- | --- |
| Non-contract docs or skill entry points | `task check`, inspect changed links and commands | Both skill paths resolve to this guide, linked files exist and task names agree with `task --list` |
| UI, styles, routes, browser fixtures or frontend build | `task test:frontend`, `task build:frontend`, `task test:browser` | Inspect the affected journey and screenshots below |
| Java services, frontend services, scripts, Taskfile or other medium-risk changes | `task check` and `task test:scripts` | Exercise changed behavior. Add the browser suite for UI effects |
| Persistence, transaction, query or migration | `task test:postgres` in addition to the applicable tier | Actual HTTP responses, committed rows, rollback, indexes and timestamp semantics |
| History archive, import or reconciliation | `task test:scripts` and `task test:postgres:import` in addition to the applicable tier | Provenance, rejected inputs, retries and checkpoint preservation |
| Recovery worker, release or shared writer lock | `task recovery:preview`, `task recovery:test`, `task recovery:demo`, `bash scripts/check-recovery-compose.sh` and `task check:full` | [Recovery evidence](recovery.md#local-proof), Java race, replay, durable pause, weekly reports and rollout failure |
| Collector metrics or alerts | Applicable tier plus the relevant [local configuration and rule checks](../observability/README.md#configuration-validation) | Stable names and labels, failure and recovery, alert timing |
| High-risk changes including playback, API contracts, protected governance and deployment | `task check:full`, plus browser checks for UI effects | Include a rollback note and require the applicable remote checks and human review |

`task check` runs Maven verification, Node service tests and the frontend build.
`task check:full` includes those, Python tests and both disposable PostgreSQL
suites. Avoid repeating covered steps. Neither target runs Playwright, builds
the CI ARM64 image or performs the protected base-branch overlay.

**Database isolation.** For database suites, use only the two [records](../scripts/test-records-postgres.sh)
and [history](../scripts/test-import-rp-history-postgres.sh) test wrappers via
Task or Bash. They create and remove PostgreSQL 17 containers. Start with no
inherited datasource overrides, active backfill profile or database test flags.
Never manually enable those flags or supply an existing database or container.
Use synthetic fixtures and stub providers. If Docker is unavailable, report
the missing proof. Ordinary Maven and Python runs skip database-only cases.
The recovery tasks use the history wrapper's `--recovery` branch. It creates a
unique internal Compose project with its own PostgreSQL 17, synthetic playlists,
a private HTTPS fixture for 000form Express and an SMTP sink.
Never pass it a deployment target or an external recipient.

To look at a change in the running app, use the
[run driver](../.claude/skills/run-rparadise-tracker/SKILL.md). It is also allowed:
it creates its own disposable PostgreSQL 17 container, seeds synthetic rows and
stubs every provider. It adds evidence and does not replace a suite above.

## Check behavior

- **Playback.** `PlaybackRestartPostgresTest` closes one Spring context and starts
  another on the same database. Three ongoing plays stay at three even when
  Main gains artwork. Mellow changing B → A → B adds exactly two. In
  `RecordsPostgresTest` a rejected event must leave the counter, timestamps
  and last event intact without a test transaction. Retrying twice adds one play.
- **Details and caching.** Compare counts and first/last instants before and
  after enrichment or provider failure. Check DTO snapshots, coalesced misses,
  expiry after loading and bounded eviction. API responses use `no-store`.
  HTML entry pages revalidate with `no-cache`.
- **Records.** Compare identical dates in UTC and New York across a DST change,
  then repeat the first request. Check returned instants, stable ID tie breaks,
  totals and validation errors against the [API contract](records-api.md).
- **Imports.** Repeating a verified shard or merge adds no events. An interrupted
  import can retry. The same recording on two mixes stays separate. Check
  both original observation times and broadcast provenance after reconciliation.

## Inspect the browser

Run `task test:browser:install` once and again when the pinned Playwright
version changes. Run `task test:browser`. Playwright builds Vue and starts a
private Vite preview on `127.0.0.1:4173`. It refuses a busy port. Synthetic
API and artwork responses, a controlled clock and a New York timezone keep
the run independent of Spring, real data and music providers.

| Journey | Expected observations |
| --- | --- |
| On air | Three desktop mixes, one visible mix at 390px and 320px. Missing and broken covers have named fallbacks. An unchanged tick fetches only current songs. A change reloads just that mix's log and leaves details open. |
| Keyboard and details | Enter opens a ranked song, focus moves inside, Escape returns focus, Space selects a decade. Reload and Back preserve the underlying view. A fresh `/song/11` shows 12 Main plays while Songs retains 17 combined plays. |
| Records | Search, change mix, sort and cross a page boundary. Reload retains filters. History sends the browser zone and shows observed and broadcast rows. The table can scroll horizontally while the page fits. |

Open the HTML report after a run, or watch one flow in a visible browser.

```bash
(cd frontend && ./node_modules/.bin/playwright show-report ../target/playwright/report)
npm --prefix frontend run test:browser -- e2e/records.spec.js --headed
```

Inspect the named PNG attachments for clipping and missing content. The
polling test attaches the ordered API paths as **On air requests**. Failures
also retain a screenshot and trace under `target/playwright/results/`. Open
the trace in the report to compare DOM snapshots, console and request URLs.
Each run replaces these artifacts. CI runs the same suite in its `browser` job
and keeps the report and traces for seven days only when it fails. Use
`--repeat-each=5` after the npm `--` to investigate intermittency. Keep
failures visible. Do not update the public README screenshots as part of
verification.

Vite verifies client routing. `SongPageControllerTest` separately checks
Spring's stored-data preview, escaping and 404. Browser fixtures cannot prove
live provider behavior, packaged deployment routing or native mobile app handoff.

## Report evidence

Record the scope and risk, exact commands and outcomes, observed behavior,
artifact paths, failures, skipped checks and residual risk. For a new
regression test, demonstrate failure on the old behavior or a single
deliberate defect in a disposable source copy, then pass on the intended tree.
Exclude secrets, local data and Git metadata from that copy. Never inject
faults into a shared checkout or deployment. Use the [review procedure](../REVIEW.md)
and [PR template](../.github/pull_request_template.md) for handoff.
