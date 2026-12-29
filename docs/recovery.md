# Playback recovery worker

The optional `recovery-worker` service compares Main (0), Mellow (1) and RockIt!
(2) with station playlists while Spring Boot continues recording. It runs on
the existing Compose network even during an app restart. It needs PostgreSQL,
outbound HTTPS and a mail route. It has no host ports, Docker socket,
host scheduler or application health dependency. The container runs as UID
65534 with a read-only filesystem, 256 MiB, half a CPU and 32 processes.

## Local proof

Run from the root with Task v3, Python 3.11+, OpenSSL and local Docker Compose v2
or later. Leave database, deployment and Docker target overrides unset.

```sh
task recovery:preview
task recovery:demo
task recovery:test
bash scripts/check-recovery-compose.sh
task check:full
```

Preview requires only Task and Python. The demo and focused tests build the
worker and use the history wrapper to create uniquely named, internal-only
Compose networks. They mount a fake clock and provider routing only in the
fixture, create disposable PostgreSQL 17 and verify STARTTLS using a temporary
certificate. No operator credentials, published ports or live playlists are
needed. Four scenarios run at a time, each in its own project. The harness prints
a scenario's log and captured messages when it ends, and removes its project. After
a failure it starts no new scenarios.

| Fixed fixture on 10 December 2026 UTC | Expected evidence |
| --- | --- |
| Observe | 9 events, unchanged archive, one proposal for B and C |
| Auto | 9 → 11 events. B at 12:04 increments to 2 and C at 12:08 starts at 1. A stays at 12:00:18 and D remains latest at 12:12:21 |
| Timer and recreation | 11 → 11 → 11, just one recovery email |
| D absent | One outage alert after repeated evidence, no inserts. Once D arrives, one recovery update with the same incident ID |
| Conflicting identity or inaccessible history | No writes. One review or sustained coverage alert. No invented missing count |

The demo explicitly selects the local SMTP sink. The focused suite also
exercises the default 000form Express route through a private HTTPS fixture.
It checks that a verification refusal keeps the message pending, a later retry
succeeds, and optional SMTP fallback sends only one copy. A redirect without
acknowledgement leaves the message pending even when fallback is enabled.
Other scenarios cover a post-commit crash, failed readback,
a later verified archive import, rollback, two replicas,
stale plans, rejected rows, access loss, pause and weekly scheduling. Stubbed
Docker commands exercise the actual release script without a server. The
records wrapper in `check:full` races the Java transaction against the SQL lock
and a historical update on the same song while another channel remains writable.

## Prepare a host

These are operator actions for a future approved release. The default app stack
does not start the worker. Keep `.recovery-enabled` absent for the initial app
upgrade. Use the same checkout, project `rparadise-tracker` and private network as
the existing production deployment. Use a Docker-authorized account.

1. Back up the database with `pg_dump -Fc`, save role definitions separately and
   test restoring to an isolated database. Retain the previous image digest,
   configuration and secret files securely. Verify free disk space and plan a
   maintenance window for schema/index locks.
2. Deploy the compatible app first through Deploy. Check all collector instances
   run this revision or later with `PlaybackEventRepository.lockChannel` before
   reads. The JDBC application name is `rp-collector-lock-v1`. Retire older
   containers and maintenance writers. There must be one live collector.
3. Have the migration owner apply the archive migration if needed, then the
   new migration **once** against the existing Instant-based application schema.
   It creates the login with no password. Use the interactive password prompt
   to set a unique strong credential and provision that same value in
   `.secrets/recovery_password`. Do not put passwords into SQL history.

```sh
docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d radioparadise' < scripts/migrations/2026-11-12-add-rp-history-archive.sql
docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d radioparadise' < scripts/migrations/2026-12-28-recovery.sql
docker compose exec postgres sh -c 'psql -X -U "$POSTGRES_USER" -d radioparadise'
```

```sql
\password recovery_worker
SELECT application_name, count(*) FROM pg_stat_activity
WHERE datname=current_database() GROUP BY application_name;
-- Only after verifying the deployed collector lock protocol on every writer.
UPDATE recovery.installation SET collector_protocol=1;
```

This owner attestation is required for auto, including when the app is down.
Set it back to 0 before retiring compatible collectors. The worker also rejects
a connected legacy default JDBC client. It cannot certify arbitrary third-party
writers. The runtime role has recovery state access, specific archive reads and
inserts, append-only playback access and limited song columns. It cannot grant
itself compatibility, run owner migrations or delete application rows.

## Configuration and email

Use the deployment `.env` on the host. For a separate local project the CLI
uses the ignored `.env.recovery.local`. The same route handles incident alerts
and weekly reports. All modes still require the PostgreSQL password file.

| `RECOVERY_EMAIL_PROVIDER` | Delivery | Mail settings |
| --- | --- | --- |
| `000form` (default) | HTTPS form forwarded to a verified inbox | Only `RECOVERY_EMAIL_TO` after one-time verification |
| `000form-smtp` | 000form Express first, SMTP on definite failure | Verified recipient and all SMTP settings below |
| `smtp` | Authenticated STARTTLS only | Recipient and all SMTP settings below |

**Upgrading an existing worker.** An unset or empty provider now selects
000form Express, even if SMTP credentials are present. To keep sending
exclusively through SMTP, set `RECOVERY_EMAIL_PROVIDER=smtp` before recreating
the worker. Replace any retired provider value with one of the three settings
above. The default route does not mount the host SMTP password.

For local testing without a sender account, open [000form Express](https://000form.com/express),
enter the receiving address in **Verify your email** and follow the link in
that inbox. Put the same address in `.env.recovery.local`, replacing the example below.
The worker never requests a verification email on its own.

```dotenv
RECOVERY_MODE=observe
RECOVERY_EMAIL_PROVIDER=000form
RECOVERY_EMAIL_TO=operator@example.invalid
```

Express is a free shared forwarding service. It requires no API key, Gmail
credentials or temporary mailbox. It receives the destination address in the
HTTPS request path and the worker name, subject and message in the
[form fields](https://000form.com/express/guide). The worker sets the optional
form CAPTCHA to `false` as in the Express example, since it has no interactive
browser. The forwarded email can include the worker's public IP and approximate
location. Keep sensitive
information out of messages and avoid logging request paths. Anyone who knows
the recipient address can submit to the endpoint, so treat alerts as
untrusted and check worker status before acting on them.

Before enabling auto mode, the worker checks the configured services. It
opens a TLS connection for Express and checks SMTP login only when SMTP is
enabled. These checks send no email and cannot confirm recipient verification.
Confirm receipt before relying on this service for operational alerts.

With fallback enabled, the worker tries SMTP once if it cannot connect to
Express or Express explicitly rejects the message. If a submission times out,
returns a server error or lacks an acknowledgement, the message stays in the
outbox for a delayed retry. This avoids sending an immediate second copy.

For auto mode with SMTP fallback, supply both addresses, the SMTP host, login
and the two secret files. To use SMTP alone set `RECOVERY_EMAIL_PROVIDER=smtp`.

```dotenv
RECOVERY_MODE=auto
RECOVERY_SCAN_INTERVAL_SECONDS=900
RECOVERY_LOOKBACK_HOURS=24
RECOVERY_SETTLE_MINUTES=10
RECOVERY_MAX_AUTO_RECORDS=20
RECOVERY_ALERT_AFTER_MINUTES=30
RECOVERY_EMAIL_PROVIDER=000form-smtp
RECOVERY_EMAIL_TO=operator@example.invalid
RECOVERY_EMAIL_FROM=alerts@example.invalid
RECOVERY_SMTP_HOST=smtp.example.invalid
RECOVERY_SMTP_PORT=587
RECOVERY_SMTP_USER=example-login
RECOVERY_DISPLAY_TIMEZONE=Europe/Istanbul
RECOVERY_WEEKLY_DAY=MONDAY
RECOVERY_WEEKLY_TIME=09:00
```

For SMTP routes mount the provider's password in `.secrets/recovery_smtp_password`.
Both secret files must be regular files readable by UID 65534, typically
owner 65534 and mode 0400 under a private directory. The SMTP mount appears as
`/run/secrets/smtp_password` inside the worker. This keeps the Alertmanager
credential separate. Use a single plain mailbox for each address. The worker
requires certificate-verified STARTTLS, authenticates before sending and checks
login before enabling auto. Keep personal addresses out of source control.

For a temporary hosted sender, [Resend SMTP](https://resend.com/docs/send-with-smtp)
uses `smtp.resend.com`, port 587, user `resend`, and a Resend sending key as
the mounted password. The [test sender](https://resend.com/docs/knowledge-base/403-error-resend-dev-domain)
`onboarding@resend.dev` can only send to the Resend account's own address.
Use a verified sender domain for ongoing delivery. The destination inbox
requires no sending credentials.

The initial default is `observe`. Set `RECOVERY_MODE=paused` to provision a
silent worker. The setting initializes an empty control row exactly once.
Mode and revision survive recreation. Change them with the commands below.
Use a scan interval of 10–86400 seconds, 1–72 hours of lookback, 1–1440 minutes
for settlement and escalation, and 1–100 records for both incident and scan
limits. Use a valid IANA zone, uppercase English weekday and 24-hour HH:MM.
Recreate only the worker through the approved release flow after config changes.

## Activate and operate

After prerequisites are ready, enable the worker on the host and request an
approved release. Check the service list without printing environment values.

```sh
touch .recovery-enabled
docker compose -p rparadise-tracker --env-file .env -f compose.yaml -f compose.recovery.yaml --profile recovery config --services
task recovery:deploy TARGET=production RELEASE="$TESTED_SHA" DRY_RUN=true
task recovery:deploy TARGET=production RELEASE="$TESTED_SHA"
task recovery:status TARGET=production
```

Use the full tested 40-character lowercase commit SHA. The deployment task
needs an authenticated GitHub CLI and submits a worker-only request to the
protected Deploy workflow. Follow the Actions summary for the result.
Without `TARGET=production`, operational tasks select `rparadise-tracker-local`.
Use `PROJECT=...` to select a different existing local Compose project.
All lifecycle commands share the same [Compose selection](../scripts/recovery-compose.sh).
No host Python is needed for these commands.

| Task with `TARGET=production` on the Docker host | Result |
| --- | --- |
| `task recovery:status` | Revision, heartbeat, control, coverage, runs, incidents, verification, outbox and weekly times. Append `INCIDENT=42` for RP-0042, its keys, decisions and mail |
| `task recovery:logs` | Last 120 timestamped worker log lines, filtered to structured records |
| `task recovery:pause` | Persist pause and drain in-flight work. Repeat on a pending drain. Accepted messages and committed rows remain |
| `task recovery:resume` | Restore prior active mode. If auto checks fail, stay paused and use observe |
| `task recovery:observe` | Activate scans, proposals and mail with playback writes disabled |
| `task recovery:auto` | Check schema, collector compatibility and mail configuration, then enable eligible online repairs |
| `task recovery:scan` | Queue or coalesce a bounded scan and print its ID. Paused workers reject it |
| `task recovery:deploy` | Pass `RELEASE="$TESTED_SHA"` to request an approved worker update |

A paused worker continues heartbeats, status and metrics. Scans and all sends
are held. A resume rechecks committed repairs, refreshes evidence and suppresses
obsolete mail. In an emergency, pause then stop only this service. Remove the
host opt-in marker if it must stay disabled during subsequent app updates.

```sh
task recovery:pause TARGET=production
docker compose -p rparadise-tracker --env-file .env -f compose.yaml -f compose.recovery.yaml --profile recovery stop recovery-worker
```

## Evidence, verification and failure handling

The worker polls the same two RP history endpoints as the archive script,
using the last event as the backward cursor. It requests at most 48 attempts
per scan, 16 pages per mix, 500 rows and 2 MB per response, and 2,000 rows per
channel window. Requests start at least one second apart with finite timeouts,
bounded jittered retries and provider cooldown. Verified cache overlap lets a
later scan continue backward after a page limit. An inaccessible boundary,
stale response, source hole, conflicting payload, unidentifiable rejection or
hard limit leaves coverage incomplete. Review long outages beyond those limits
offline. Never run the archive merge alongside active writers.

On a refresh, the worker matches the ordered sequence of RP event IDs within
each mix. It tolerates changes to `listener_rating`, `ratings_num` and
`ratings_dist`, plus a `play_time` adjustment of at most 500 ms from the
original cached broadcast. The original payload, station timestamp and importer
key stay together. Successive adjustments cannot move that reference.
Other changes, including a different song, duration or identity, still block
coverage with `changed_source`.

An observation must belong unambiguously to the same broadcast under both
timestamps. A play crossing a boundary holds the affected gap for review.
The worker checks both windows for near misses and waits for the later
settlement time. A previously imported play remains linked to its exact key.
When coverage becomes verifiable again, an earlier warning can resolve with
zero restored plays. This means the worker cleared the warning without a repair.

A long song alone gives no evidence of loss. Distinct completed station
broadcasts and repeated checks can establish an open interruption. The worker
waits for a later matching observation before writing. It matches same-mix RP
song IDs or exact artist/title/album inside half-open broadcast windows bounded
by the next track and duration plus 60 seconds. The 20-minute fallback helps
find observations. Missing duration, near misses, conflicting references,
uncertain boundaries, oversized incidents and inconsistent statistics block
automatic repair. Each incident uses the preceding observed broadcast as its
anchor. An ineligible interval stays intact.

The archive importer defines the canonical source key. A repair transaction
checks ownership, mode revision, archive locks and the shared channel lock
before re-reading observations and the latest tuple. It inserts station times
and provenance, updates only touched counts and first/last times, and records
the applied keys with the incident. A new database snapshot checks the links,
metadata identity, aggregates and checkpoint before queuing success. The
worker can resume an unverified commit without replaying it. Inspect a failed
readback immediately. The deployment procedure never rolls back data.

## Monitoring and weekly mail

The optional monitoring stack can scrape the private service on port 9109.
Install the updated Prometheus config, alerts and Grafana dashboard with the
existing [monitoring procedure](../observability/README.md). Opt in by writing
the following to the untracked `observability/prometheus/recovery-targets.json`
and loading the configuration. Omit the file on disabled installations.

```json
[{"targets":["recovery-worker:9109"]}]
```

The dashboard shows pause duration. Stale heartbeat remains actionable during
pause. Overdue scans and held mail are suppressed. Monitor the whole VM from
outside it. A failed database cannot record a notification, and a broken mail
route cannot report its own outage through that route.

Default weekly delivery is Monday at 09:00 Istanbul time for the previous
complete local Monday-to-Monday week. UTC boundaries account for daylight
saving. A missed deadline queues just the latest due week after restart or
resume. Earlier missed weeks are audited. Manual scans and restart retries do
not consume scheduled slots. Examples from the synthetic calendar fixture
with a daily cadence follow.

```text
Weekly health • 2026-12-07 – 2026-12-13 • Healthy
Scheduled 7, completed 7, failed 0, missed 0. All three mixes covered.
Confirmed missing 0. Verified plays 0. Open at end 0. Mail failures 0.

Weekly health • 2026-12-21 – 2026-12-27 • Degraded
Intentional pause 604800s. Last success unknown. Scheduled 0, completed 0.
Open at end 3. Check status, unknown coverage and delivery backlog.
```

For missing mail, check status for mode, heartbeat, local due time, last
delivery, oldest pending entry and exhausted attempts. Inspect `email_provider`
and `last_mail_failure` in status. `VerificationRequired` means 000form
rejected the destination. Verify the exact configured address on the Express
page and allow the next scheduled retry. Logs identify which route accepted
mail. Acknowledgement indicates provider acceptance, with final inbox delivery
still subject to filtering. Delivery retries independently up to eight attempts with increasing
delays. To release exhausted entries after fixing the cause, run
`RECOVERY_TARGET=production bash scripts/recovery-ops.sh retry-mail`.
SMTP message IDs stay stable. Express must return a successful HTTP status
and a JSON boolean `success: true`.
`RedirectUnconfirmed` means Express returned a redirect without confirming
acceptance. The worker ignores that URL, records the failure and defers to
the normal outbox retry schedule. Check the inbox before retrying manually.
Any provider may deliver a duplicate after a lost acknowledgement.
Retention prunes old runs, delivery failures and
delivered/suppressed message bodies in bounded batches after 90 days.
Unresolved evidence, unsent mail, transition history and provenance remain.

## Delivery and rollback

[CI](../.github/workflows/ci.yml) tests the ARM64 image with isolated fixtures,
then passes that tested image to the existing publish job on successful main
pushes. [Deploy](../.github/workflows/deploy.yml) keeps the existing main
ancestry check, production environment, serialization and SSH checks.
An automatic release first compares its commit with the last one released.
If only files that never reach an image or the host changed, such as docs, tests
or CI, it ends without asking for approval or restarting anything. The worker then
keeps reporting the earlier revision. The [scope script](../scripts/recovery-release-target.sh)
lists those files, and any unlisted file counts as shipped. If the last release failed, was
rejected or did not record its commit, the release goes ahead. Manual releases
and rollbacks always run.
Automatic scope then compares the installed app SHA and the approved revision.
A mixed release updates and smoke-tests the app first. A worker-only release
skips the app, proxy, database and recording retry installation.

The [host script](../scripts/rollout-recovery.sh) resolves the published SHA
tag to a digest, checks the image revision and preflights the schema and mode.
It starts only the worker with no dependencies and verifies its actual image,
new heartbeat and unchanged control revision. A failed switch stops that
revision, attempts the previous local image and verifies rollback. The job
fails visibly even after successful rollback. If the old image is unsafe or
absent, keep the service stopped and inspect the failed prerequisite. For a
planned rollback dispatch the previous compatible tested SHA. Pause and stop
the worker before an incompatible collector rollback.

**Data rollback is separate.** Pause, capture incident status and keys, stop
all writers and take a fresh backup. Restore the pre-change backup to a
separate database and compare the affected song IDs, original observations,
source records, merge links and checkpoints with the current backup. Preserve
legitimate later plays. Rehearse an owner-reviewed correction limited to the
exact verified incident keys, including all referencing ledgers and rebuilt
statistics for affected songs. Check counts, min/max instants, source mappings
and latest tuples before committing. Use a full restore only with an explicit
plan to replay intervening data. Restart the compatible collector, verify the
Records API, and bring the worker back in observe mode for inspection.
