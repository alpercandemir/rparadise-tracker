# Advisory incident investigation

Start with `task investigation:demo`. It builds local images and runs on a unique internal
Docker network with disposable PostgreSQL 17, a synthetic clock, fake telemetry, a mocked
Gemini HTTP transport and local mail sinks. No key, public provider or existing database
is needed. Image preparation needs Docker registry and Python package access on a cold
cache. The runtime fixtures cannot route to the Internet.

## Local proof

Use Task v3, Docker Compose v2+, OpenSSL and Python 3.11+ from the repository root.
Leave deployment, database and Docker target overrides unset. Keep the lab mounts out
of real Compose projects.

```sh
task investigation:demo
task investigation:test
task investigation:eval
task investigation:replay CASE=scrape
task recovery:preview
task recovery:test
task recovery:demo
bash scripts/check-recovery-compose.sh
task check:full
```

The recovery test task includes the investigation suite. [CI](../.github/workflows/ci.yml)
runs it in a separate ARM job, which must pass before publication. That job builds its own
copy of the recovery image. The suite does not change the released image's Python
dependencies. The SDK test uses an injected HTTP transport and synthetic credentials.
The mock service scenarios deliberately exercise the real handoff and dispatcher inside
the disposable project. Ordinary replay, evaluation and scripted results never enter the
notification feed.

Up to four cases run at a time, each in its own project. The harness prints a case's log
when it ends and starts no new cases after a failure.

The fault suite runs the same 9 → 11 → 11 event repair with investigation off, on
and unavailable. It compares the playback and archive rows, coverage, candidates,
incident outcome and original message. Other cases poll between the incident commit
and scan completion, replace an obsolete advisory before retry, and exercise the
weekly schedule with a revised finding, an abstention and a rejected API request.

| Saved case | Decision and evidence |
| --- | --- |
| `pressure` | Main gap → inspect collector → three stale mixes with healthy scrapes → inspect logs → overlapping persistence failures and connection waits support likely pressure. No deployment claim. |
| `history` | Same symptom → inspect collector → three fresh mixes → inspect history → throttle and incomplete coverage. No known missing count. |
| `missing` | No useful evidence. The host abstains without creating a planner. |
| `identity` | Inspect history then compare channels. One conflict and two verified peers justify a localized check. |
| `scrape` | A gap suggests interruption. Scrape failure removes the basis for that inference. Compare channels and abstain. Check instrumentation next. |
| `mismatch` | Committed change failed readback. Inspect links and totals. Never repeat the write. |
| `limit`, `settling`, `paused` | Explain the limit locally or skip. Zero model calls. |

The deterministic baseline already handles the mismatch and limit. It also abstains
correctly on the scrape fixture with fewer decisions than the scripted loop. The offline
scores test the wiring. They provide no measurement of model accuracy. Replay reconstructs
the observation registry from fixed synthetic counts, without reading current telemetry.
Opaque handles and elapsed time vary.

## Architecture and admission

The optional service is a single Python process on the existing private Compose network,
UID 65534, read-only root, 256 MiB, 0.5 CPU and 24 processes. It has no listening port,
Docker socket, mail secret or recovery credential. It never invokes a writer. Phase 1
still owns control, incident state, history traffic, locks, repairs, verification and delivery.

* The default 900-second Phase 1 reconciliation, ordinary success, incident inserts and the
  existing weekly schedule cost zero Gemini calls. The separate worker is off by default.
  While enabled it reads local PostgreSQL summaries every 60 seconds, up to 48 recent
  unresolved rows and three new cases per pass. Larger batches rotate through
  pages, marking coverage partial. A slow pass adds to that interval.
* Only outage, escalated degradation, review and committed readback mismatch qualify.
  The degraded alert token records Phase 1's own sustained decision. A changed source or
  archive disagreement is urgent. Pause, pending, open, settling, deferred, proposal,
  apply, unverified and resolved rows cannot start a model request. First activation
  looks back 24 hours and saves that cutoff. Phase 1 alert creation dates newly
  qualifying states even on incidents detected before the cutoff. Check older
  unresolved cases without a recent transition manually in recovery status.
* The baseline explains deterministic blockers and escalates confirmed integrity failures
  without Gemini, including a mismatch after both decisions or budget exhaustion.
  Limits and pending verification are local blockers. An unresolved question needs a
  completed scan for the affected mixes at the evidence boundary. Missing data produces
  a local insufficient-evidence result. If the scan finishes later, the first relevant
  observation can qualify as a follow-up. With live access disabled the host
  records a baseline disposition. Enabling it later does not replay unchanged incidents.
* Identical outage/degradation events detected together across mixes share a case.
  Installation, incident membership, state, reason and confirmed/restored counts define
  the decision version. Retry count, clock drift and heartbeat do not. A material change
  permits at most one follow-up within the original budget. No daily re-investigation.
* The investigator checks its switch, current control revision and incident signature
  before outbound operations and before finalization. Pauses and supersession fence late
  results. A rapid independent pause and resume changes a persistent generation marker.
  A request already submitted can finish and consume budget. If a prerequisite
  becomes unreadable the worker logs a redacted error and retries on a later poll.
* Private SQLite uses a local Docker volume, atomic claims, a 70-second lease and one
  concurrent case per installation. All replicas for an installation must share this
  volume on one host. Do not use independent copies or network filesystems. A crash
  retains reserved attempts, tool reads and a conservative allowance for the interrupted
  operation. After lease expiry the next poll resumes from sanitized observations with
  a fresh SDK context. A finished disposition never reopens because of a lease timeout.
* Limits are six HTTP attempts per incident lifetime, thirty per installation per UTC
  day, five tool reads and 60 seconds active per case lifetime. Each uninterrupted step
  has at most 12 seconds. A model attempt reserves budget at the HTTP boundary, including
  retries, unknown outcomes and final assessment. Two transient retries at most, with
  exponential delays and Retry-After. Long waits stop the case. Each request has a
  32 KiB serialized input ceiling and 1,024 output tokens. These application limits
  cannot guarantee provider billing or quotas.
* SQLite is capped at 32,768 standard 4 KiB pages (128 MiB, plus transient journal space).
  Jobs, reports and usage expire after 30 days, review snapshots after 21 days.
  After expiry the store keeps a compact installation and incident ID record with a
  critical flag to prevent another paid run. The size limit also covers those records.
  Cleanup runs on the first successful poll of a UTC day. Reserve disk space and monitor Docker
  volume usage. Preserve the ledger across restarts and upgrades. Losing it loses
  deduplication and spending history. Never fix an exhausted budget by deleting the volume.

### Evidence boundaries

The host fixes five minutes of evidence and the preceding five minutes for comparison.
For outage, use first detection. For a degraded coverage interval use its recorded end.
For review and verification use the first corresponding Phase 1 alert time,
falling back to detection when the alert is absent. The broadcast interval is separate.
An incident is a mutable summary. Its detection time cannot date every later
state change. The agent cannot reconstruct a deployment or prove what happened outside
the evidence window.

| Tool | What it can establish |
| --- | --- |
| `compare_channels` | Scan counts, prior baseline runs and coverage ages. A verified peer with an overlapping unresolved incident cannot establish locality. Later watermarks are excluded. |
| `inspect_collector` | Fixed Prometheus instant queries on `prometheus:9090`. App scrape samples, uptime, successful-poll age by channel (180 s), five-minute poll increases by outcome and pending Hikari connections. Increases are estimates. A missing sample is unknown. |
| `inspect_history` | Recorded scan errors, throttle, incomplete coverage, candidate decisions and identity disputes. No fresh RP requests. |
| `inspect_logs` | Fixed Loki metric queries on `loki:3100` for the app stream. Only counts and minute buckets with overlapping collector errors, persistence failures and wait timeouts, never lines. Missing matches cannot prove health. |
| `inspect_verification` | Recorded confirmed, applied, restored and readback facts. No retry or independent database mutation. |
| `find_similar_incidents` | Up to five earlier same-mix/reason outcomes. Context only. No prior model conclusion is evidence. |

Telemetry requests have two-second socket timeouts and a 64 KiB response cap. The
[monitoring stack](../observability/README.md) is optional. Scrape interruption alone
cannot establish collector failure. Pool occupancy alone cannot establish exhaustion.
A throttle impairs verification without proving missed broadcasts. Host code checks
case-specific citations, the observation window, contradiction and corroboration.
Unsupported assessments become insufficient evidence. Detailed reports retain the
sanitized timeline, uncertainty, alternative explanation, next read-only check and budget.

### Gemini opt-in and privacy

The image pins `google-genai==1.68.0`. See Google's [SDK guide](https://ai.google.dev/gemini-api/docs/libraries),
[function calling guide](https://ai.google.dev/gemini-api/docs/function-calling),
[key guide](https://ai.google.dev/gemini-api/docs/api-key) and
[Gemini 3.6 Flash model card](https://ai.google.dev/gemini-api/docs/models/gemini-3.6-flash).
The example uses the documented function-calling model `gemini-3.6-flash`. Verify
availability and authorization for the operator's account before choosing a model.

The only model path is stateless Gemini Developer API GenerateContent with an explicit
model and key. No model discovery, automatic function execution, hidden retries, managed
interaction session, provider switching, built-in tools or cross-case context. The host
accepts one allowed function call per turn. It returns only the matching bounded result.
Call IDs and required signed SDK parts stay in memory within the case. Do not assume a
provider has zero data retention. Review its data terms before enabling external traffic.

The remote input consists of the fixed instructions and tool schemas, state and reason
enums, relative durations, mix count, channel slots, small counts, availability flags
and opaque evidence handles. Database keys, absolute timestamps, paths, hostnames,
addresses, song metadata, logs and mail are excluded. The model supplies a typed
assessment, never operator prose, an address, a header or a repair decision.

## Prepare a future approved installation

These commands are for an operator after approval. The ordinary app and recovery release
does not start the investigator. Keep the same Compose project and an approved checkout
containing the optional overlay, image build files, migration and CLI tasks. Keep the
[recovery prerequisites](recovery.md#prepare-a-host) and existing mode unchanged.
Use a tested database and role backup before owner DDL. Apply the additive migration
once, after the recovery migration. It adds a nullable `investigation` JSONB column to
`recovery.outbox` for the sender's evidence binding and correction history. It also
adds three indexes and restricts execution of `recovery.rejected_identity(text)`.
Check other import roles that may rely on the former public grant. The dedicated
reader gets SELECT on six views. Set its password interactively, then provision the same value in
`.secrets/investigation_password`, readable only by UID 65534 (0400). Never reuse the
recovery login. No container applies migrations.

```sh
docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d radioparadise' < scripts/migrations/2026-12-29-investigation.sql
docker compose exec postgres sh -c 'psql -X -U "$POSTGRES_USER" -d radioparadise'
```

```sql
\password investigation_reader
\q
```

Set the following non-secret settings in the host's protected Compose configuration.
The default for both flags is false. Enable advisory processing first, with live
access still disabled. Lower the ceilings if appropriate.

```dotenv
INVESTIGATION_ENABLED=true
INVESTIGATION_GEMINI_ENABLED=false
INVESTIGATION_POLL_SECONDS=60
INVESTIGATION_MAX_REQUESTS_PER_INCIDENT=6
INVESTIGATION_MAX_REQUESTS_PER_DAY=30
```

The polling range is 10–900 seconds. Request ceilings can be lowered to one. Optional
`INVESTIGATION_PRICE_MODEL` must exactly match `GEMINI_MODEL`. Set positive decimal
`INVESTIGATION_INPUT_USD_PER_MILLION` and `INVESTIGATION_OUTPUT_USD_PER_MILLION` only for
a verified flat text rate. The estimate includes accounted thinking tokens at the
output rate. Missing totals, cached tokens, incomplete coverage or an unknown rate
make the estimate unavailable.

Run these Bash commands from the project directory. Build or load the independently
reviewed investigator image. Start it separately. The marker keeps the optional feed
mounted through the normal approved recovery switch and rollback. Leave it absent on
ordinary recovery-only installations. The release never supplies a Gemini secret.

```sh
base=(docker compose -p rparadise-tracker --env-file .env -f compose.yaml -f compose.recovery.yaml -f compose.investigation.yaml --profile recovery --profile investigation)
"${base[@]}" build investigation-worker
"${base[@]}" up -d --no-deps investigation-worker
touch .investigation-enabled
task recovery:deploy TARGET=production RELEASE="$TESTED_SHA" DRY_RUN=true
task recovery:deploy TARGET=production RELEASE="$TESTED_SHA"
task investigation:status TARGET=production
task recovery:status TARGET=production
```

For a separately approved live activation, configure `GEMINI_MODEL=gemini-3.6-flash`
and set `INVESTIGATION_GEMINI_ENABLED=true` deliberately. Choose exactly one overlay.
The VM's existing key stays in its original protected source. A variable in one shell
is not inherited by an unrelated deployment job. Reuse the same overlay and authorized
secret source whenever the investigator is recreated. Do not print resolved Compose
configuration, mount a complete environment file or pass a key as a CLI argument.

**Existing file.** Set `GEMINI_API_KEY_FILE` to its absolute host path in the protected
Compose environment. The overlay mounts only that file read-only at
`/run/secrets/gemini_api_key`. Check UID 65534 can read the existing file.

```sh
live=("${base[@]}" -f compose.investigation-key-file.yaml)
"${live[@]}" up -d --no-deps --force-recreate investigation-worker
"${live[@]}" exec -T investigation-worker sh -c 'test -r "$GEMINI_API_KEY_FILE" && test -s "$GEMINI_API_KEY_FILE"'
```

**Existing environment variable.** Use a protected process that already exports
`GEMINI_API_KEY`. This overlay forwards only that key to the investigator. The
environment is visible to Docker administrators.

```sh
live=("${base[@]}" -f compose.investigation-key-env.yaml)
"${live[@]}" up -d --no-deps --force-recreate investigation-worker
"${live[@]}" exec -T investigation-worker sh -c 'test -n "$GEMINI_API_KEY"'
```

These checks show local availability only. Missing, ambiguous or unreadable credentials
fail closed on admission. The SDK cannot choose an unrelated Google key. A 401/403
suspends calls persistently. Correct the source, recreate with the intended overlay,
then run `"${base[@]}" exec -T investigation-worker python -m investigation clear-denial`.
No replay or credential test is triggered.

## Operation, mail and rollback

```sh
task investigation:status TARGET=production
task investigation:report TARGET=production INCIDENT=42
task recovery:status TARGET=production INCIDENT=42
"${base[@]}" exec -T investigation-worker python -m investigation pause
"${base[@]}" exec -T investigation-worker python -m investigation resume
```

For a local project omit `TARGET=production` and optionally supply `PROJECT=...`.
Status and report read SQLite without starting a job. Times in the ledger are Unix
seconds UTC. Check the last poll and handoff, decision, last result, suspension,
failures and remaining attempts. If the store has never initialized, inspect the
redacted worker logs with `"${base[@]}" logs --tail 20 investigation-worker`.
Check the role, view permissions, volume space, UID and secret mounts first.
Pausing the investigator writes a durable stop marker on the handoff volume.
Resume discards the old projection and waits for fresh polling. The independent
[recovery pause](recovery.md#activate-and-operate) fences investigations too.
No investigation operation changes the recovery mode.

The sender always checks ordinary recovery mail first. The investigator publishes
one atomic schema-1 snapshot on a dedicated shared volume. The mail process mounts
it read-only. It validates the installation, revision, current incident, evidence
predicates and freshness. No model output text, raw trace or private ledger enters
the feed. A regular file up to 512 KiB carries up to 256 findings, 512 usage events
and 128 review snapshots from the last 16 days. A feed older than two polling
intervals plus a minute is unavailable. A blocked file read times out for the sender
after 100 ms. Truncated coverage is partial. Weekly aggregation checks the historical
incident IDs and mixes against PostgreSQL without requiring the original state to remain open.

On the next eligible dispatcher pass (normally every two seconds), corroborated
findings, a specific identity review and critical integrity issues can generate
one independent alert each. Corrections require contradictory observations for the
same mixes and window as the accepted claim. A change in a later window is an update.
The sender deduplicates by installation, case and semantic change. Pending mail carries
a binding to the exact report. When the facts change but the diagnosis still applies,
the sender refreshes the unsent text and keeps the original identity, backoff and
attempt count. It rechecks the incident and latest feed before dispatch. Recommendations
older than a day or no longer matching the incident are suppressed. A failed
investigation never requests another repair. Mail retries use the same recovery
outbox, stable SMTP Message-ID and provider rules. Ambiguous Express responses stay
pending. A crash after acceptance and before acknowledgement can duplicate a message.
Acceptance does not prove inbox delivery.

Recovery status separates `investigation_mail` accepted, pending, suppressed,
exhausted and failed-attempt counts from ordinary recovery backlog and alerts.
Inspect the incident's `mail` array. Investigation kinds start
with `investigation-`. Check `sent`, `suppressed`, `attempts` and `exhausted` alongside
the normal alert. A null sent time with no suppression or exhaustion is pending.
Use the [existing mail recovery procedure](recovery.md#monitoring-and-weekly-mail)
for exhausted delivery. Do not rerun Gemini.

The single weekly payload freezes on first enqueue. It covers the same half-open
local week as recovery, normally sent Monday 09:00 Europe/Istanbul. The latest
valid result in the period wins per case. Review counts use the last observed open
review/verification snapshot before the boundary, including older open cases.
Changes between polls can be missed. Attempts use request times, including failed
requests and retries. Synthetic work never contributes. A quiet complete week shows
zero activity. Incomplete or stale coverage is labeled. A missing section suggests
disabled integration or an already frozen weekly message. Check the activation
marker, running recovery revision, poll and handoff times, pause state, installation,
mounted feed and coverage start. Do not enqueue a second weekly report.

### Optional operator experiment

Only after explicit paid approval, mount one key source, set the selected model,
keep `INVESTIGATION_GEMINI_ENABLED=false` to exclude operational calls, and use
`INVESTIGATION_ENABLED=true` with active recovery control. Record the offline
evaluation first. Run one fixed-model pass with
`task investigation:eval-paid TARGET=production ALLOW_PAID_SYNTHETIC=yes`.
This command is deliberately separate from all tests and ordinary polling. It uses
only synthetic observations, with the same six-attempt case ceiling and shared UTC
daily ceiling. Use an idle installation with available budget. Compare diagnosis,
abstention, citation validity, unsupported claims, unnecessary calls, elapsed time
and known usage per case. A failed call or invented citation earns no credit for
abstention or correct citations. The small fixture set cannot
establish production benefit. Keep live operational access off pending review.

### Disable or roll back

Pause the investigator, stop only that service, set both flags to false and remove
the optional marker. Use the normal approved recovery release to unmount the feed,
keeping the previous compatible image and the recovery control revision. Leave
the private volume intact. Never roll back playback data to remove the advisor.

```sh
"${base[@]}" exec -T investigation-worker python -m investigation pause
"${base[@]}" stop investigation-worker
unlink .investigation-enabled
task recovery:deploy TARGET=production RELEASE="$PREVIOUS_TESTED_SHA" DRY_RUN=true
task recovery:deploy TARGET=production RELEASE="$PREVIOUS_TESTED_SHA"
task recovery:status TARGET=production
```

For a temporary rollback, leave all database objects in place. For permanent
retirement, back up the database, inspect the advisory queue, archive any required
receipts and confirm that no other installation depends on the role. Disconnect all
reader sessions first. The owner can then remove the optional objects below.
Dropping the delivery column discards the binding and prior scope needed to validate
pending messages and corrections. Keep the restriction on the rejection helper,
or restore its original grant only if the prior access policy calls for it.

```sql
BEGIN;
DROP VIEW investigation.writes, investigation.decisions, investigation.scans,
          investigation.coverage, investigation.incidents, investigation.control;
DROP SCHEMA investigation;
DROP INDEX recovery.investigation_recent, recovery.investigation_similar, recovery.investigation_sent;
DROP ROLE investigation_reader;
-- Permanent retirement only
ALTER TABLE recovery.outbox DROP COLUMN investigation;
COMMIT;
```

### Redacted local captures

The first two examples were captured by the private Express fixture. The third
was captured by the SMTP sink after retry. The Gemini counts here are mocked
HTTP attempts. The weekly fixture includes both three-request diagnoses above,
one abstention and one failed request. It injects poll coverage across the quiet
part of the synthetic week.
Addresses, identifiers from the transport and private traces are omitted.

```text
[Radio Paradise] AI Investigation • RP-0001 • Likely database connection pressure
RP-0001 • Main • outage as of 2026-12-10T15:24:15+03:00
Evidence window 2026-12-10T15:18:00+03:00 to 2026-12-10T15:23:00+03:00.
Recovery finding open. Likely database connection pressure.
Scrape healthy. Three stale mixes. 2 minute(s) with persistence errors and connection timeouts. Exact cause uncertain.
Inspect Hikari connection waits and database availability in this interval.
Elapsed 603 ms. Gemini requests 3.
Advisory only. No repair authorized.
task investigation:report INCIDENT=1
```

```text
[Radio Paradise] AI Investigation • Correction • RP-0001 • History verification impaired
RP-0001 • Main • outage as of 2026-12-10T15:25:01+03:00
Evidence window 2026-12-10T15:18:00+03:00 to 2026-12-10T15:23:00+03:00.
Recovery finding open. History verification impaired.
Previous conclusion withdrawn. Likely database connection pressure.
All three mixes fresh. Throttled history and incomplete coverage.
Check the recovery coverage watermark and throttle status. Missing count unknown.
Elapsed 693 ms. Gemini requests 3.
Advisory only. No repair authorized.
task investigation:report INCIDENT=1
```

```text
[Radio Paradise] Weekly health • 2026-12-07 – 2026-12-13 • Degraded
2026-12-07 – 2026-12-13 Europe/Istanbul [2026-12-06 21:00:00+00:00, 2026-12-13 21:00:00+00:00) UTC
auto • local • Degraded
Partial week False. Intentional pause 180s. Last success unknown.
Scheduled 60463, completed 0, failed 4, missed 60459 (possible downtime).
Verified scans Main 0, Mellow 4, RockIt! 4.
Confirmed missing 0. Verified plays 0. Open at end 2. Mail failures 0.
Check status, unknown coverage and delivery backlog.

AI Investigation • Weekly Summary
Complete
Distinct cases 3. Completed 2. Probable 1.
Insufficient evidence 1. Failed or limited 1. Reviews at end 1.
Gemini attempts 8. Tokens 105 known (partial). Cost unavailable.
RP-0001 • History verification impaired
```
