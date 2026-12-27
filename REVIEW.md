# Reviewing Radio Paradise Tracker

## Independent pass

Use a fresh Codex or Claude Code session, or a human reviewer. Give the
reviewer the original request and acceptance criteria, the base and tested
revisions, the complete patch, relevant [contracts](docs/architecture.md),
and raw verification results including failures and skips. Leave the
implementer's interpretation out of the first pass.

1. Reconstruct the change. For a PR inspect `git diff <base>...HEAD`. For local
   changes also inspect `git diff HEAD` and `git status --short --untracked-files=all`.
   Read new source files in full. A diff of tracked files alone misses them.
2. Read the affected callers, tests and contracts. Trace one successful case
   and one failure or retry from input to stored data or visible output.
   Compare the tests before and after. Would the old failure still pass?
3. Compare the supplied evidence with [VERIFY.md](docs/VERIFY.md). Reproduce
   the highest-risk behavior locally with synthetic data when possible.
   A reviewer reports findings without editing files or approving the change.
4. Report findings by severity with file and line, triggering input, expected
   and actual outcome, impact and a focused regression check. Separate
   confirmed defects from open questions. If none are found, say what was
   exercised and what remains unverified.

## Review priorities

| Change | First failure to rule out |
| --- | --- |
| Playback and scheduling | A failed event insert commits a count, advances the scheduler or reports a successful poll. After restart, an ongoing play counts again, or one mix suppresses another. Check a real A → B → A replay too. |
| Metadata and history | A stale entity overwrites listening statistics or accepted links. Reimport changes an observation, merges across channels, duplicates a broadcast or advances a live checkpoint. |
| Queries and caches | Date boundaries lose an hour or a day, cached pages cross filters, or tied results overlap pages. Check UTC instants, DTO snapshots, cache bounds, expiry, shared loads, API `no-store` and HTML revalidation. See [query contracts](docs/records-api.md). |
| Performance and monitoring | An unbounded scan replaces a bounded page, polling fans out to every log or detail provider, or a metric name or tag changes. Compare request counts, [index evidence](docs/database-index-review.md) and alert rules. |
| User journeys | Back or refresh loses filters, a playback ID opens the wrong song, combined totals change, focus gets lost or controls overflow a narrow screen. Inspect the actual browser report. |
| Governance and security | A test disappears, a guard accepts a real database, or a workflow gains permissions. Check [security boundaries](docs/SECURITY.md) and [ownership](.github/CODEOWNERS). |

Use the [PR template](.github/pull_request_template.md) for risk, proof,
gaps and rollback. Preserve human approval, CI and [protected verification](.github/workflows/protected-verify.yml).
The latter overlays tests from the base branch on PRs. Check the candidate's
new tests separately. A local pass cannot establish the remote status.

## Recurring findings

For a confirmed defect, capture the smallest failing example and check that
the fix passes it. When a finding repeats, compare both occurrences and choose
the lowest effective step in the [Twice Rule](AGENTS.md#repo-memory--pruning-cadence).
Prefer a regression test or executable check. If human judgment is still needed,
add the observable check to [VERIFY.md](docs/VERIFY.md) or clarify the contract.
Keep only routing in the agent instructions. Remove redundant guidance once a
check covers it, retaining the reason and any human approval boundary.
Propose protected CI changes separately for maintainer review.
