## Summary
- **Intent:** <!-- What changed and why? -->
- **Observable behavior (before → after):** <!-- What changes for users, API clients, or operators? -->

## Risk Tier (Non-authoritative — see `docs/architecture.md`)
- [ ] **Low** — Reversible UI or non-contract documentation change
- [ ] **Medium** — Service/script/frontend service/alerting/workflow change
- [ ] **High** — Persistence/playback transactions, SQL migrations, API contracts, `deploy.yml`, or `compose*.yaml`

## Verification Proof
<!-- Paste commands run and outcomes; do not claim checks that were not run. -->
- [ ] `task check` (`./mvnw -B -ntp verify`, frontend test, frontend build)
- [ ] `task test:scripts` (`scripts/test_*.py`)
- [ ] `task test:postgres` / `task test:postgres:import` (required for persistence, query, migration, or history import changes)

## Untested Gaps & Rollback
- **Untested gaps / known trade-offs:** <!-- None, or list explicitly -->
- **Rollback plan:** <!-- e.g., `git revert`, or `deploy.yml` `workflow_dispatch` with previous `image_sha` -->
