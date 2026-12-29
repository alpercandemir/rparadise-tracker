#!/usr/bin/env bash
# Print what must be released to move from OLD to NEW: none, worker or mixed.
# An automatic worker-only rollout is safe only against the app actually on the host.
set -euo pipefail
old=${1:-}
new=${2:?release required}
# These never reach an image or the host. Anything unlisted counts as shipped.
unshipped=(
    ':(exclude)*.md' ':(exclude)docs/**' ':(exclude)LICENSE' ':(exclude).gitignore'
    ':(exclude).agents/**' ':(exclude).claude/**' ':(exclude).reflexive/**'
    ':(exclude).github/CODEOWNERS' ':(exclude).github/workflows/ci.yml'
    ':(exclude).github/workflows/protected-verify.yml'
    ':(exclude).env.example' ':(exclude)compose.dev.yaml'
    ':(exclude)src/test/**' ':(exclude)frontend/src/*.test.js'
    ':(exclude)frontend/e2e/**' ':(exclude)frontend/playwright.config.js'
    ':(exclude)scripts/recovery_demo/**' ':(exclude)scripts/test_*.py'
    ':(exclude)scripts/test-*.sh' ':(exclude)scripts/check-*-compose.sh'
    # Operators build and start the investigator by hand. Deploy never delivers it.
    ':(exclude)scripts/investigation/**' ':(exclude)scripts/investigation-ops.sh'
    ':(exclude)Dockerfile.investigation*' ':(exclude)compose.investigation*.yaml'
)
worker=(
    ':(exclude)scripts/recovery/**' ':(exclude)scripts/*recovery*'
    ':(exclude)scripts/migrations/*recovery.sql' ':(exclude)Dockerfile.recovery*'
    ':(exclude)compose.recovery.yaml' ':(exclude)Taskfile.yml' ':(exclude).github/workflows/*'
)
# A git error counts as a change.
changed_outside() { ! git diff --quiet "$old" "$new" -- . "$@"; }

if [[ ! $old =~ ^[0-9a-f]{40}$ ]] || ! git merge-base --is-ancestor "$old" "$new" ||
    changed_outside "${unshipped[@]}" "${worker[@]}"; then
    echo mixed
elif changed_outside "${unshipped[@]}"; then
    echo worker
else
    echo none
fi
