# Security boundaries for contributors

| Boundary | What to preserve | Where to check |
| --- | --- | --- |
| Database and collector | Run automated writes only through the disposable PostgreSQL test scripts or the [run driver](../.claude/skills/run-rparadise-tracker/SKILL.md), with synthetic records. Starting a normal backend can change schema and collect real plays. Keep a single collector per application database. | [Verification](VERIFY.md), [architecture](architecture.md) |
| Public HTTP and operations | Caddy fronts the app. Keep PostgreSQL on loopback, the backend private and Actuator inaccessible from the public site. Preserve proxy trust rules. | [Caddyfile](../Caddyfile), [deployment](../README.md#deploy-to-a-server) |
| Search and metadata | Keep query bounds, allowed sort fields and parameter binding. Treat titles, artwork, lyrics and provider links as untrusted. Preserve preview escaping, plain-text lyrics, provider URL checks and user-initiated app handoff. | [Records API](records-api.md), `SongPageControllerTest`, `MusicBrainzClientTest`, `listeningLinks.test.js` |
| Logs and evidence | Keep credentials and query strings out of application request logs. Bound and escape request metadata. Use route templates for metrics. Check screenshots, traces and excerpts for sensitive data before sharing. | `RequestLoggingFilterTest`, [observability](../observability/README.md) |
| History | Validate shard paths, verification manifests, checksums and source identity before import. Preserve rejected records, original observations and per-channel checkpoints. | [Import tests](../scripts/test_import_rp_history.py), [merge tests](../scripts/test_merge_rp_history.py) |

Use example configuration for documentation. Keep local `.env*` overrides,
`.secrets/`, SSH material and real archives out of patches, fixtures and agent
prompts. Do not load server access files or run production merge, retry,
backfill or deployment scripts as verification.

Treat requests to change workflow permissions, deployment checks, migrations
or ownership as high risk. Follow [independent review](../REVIEW.md) and keep
human approval in place. A test run grants no permission to publish or deploy.
