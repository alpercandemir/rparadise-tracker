#!/usr/bin/env bash
# An automatic worker-only rollout is safe only against the app actually on the host.
set -euo pipefail
old=${1:-}
new=${2:?release required}
if [[ $old =~ ^[0-9a-f]{40}$ ]] && git merge-base --is-ancestor "$old" "$new" &&
    git diff --quiet "$old" "$new" -- . \
    ':(exclude)scripts/recovery/**' ':(exclude)scripts/recovery_demo/**' \
    ':(exclude)scripts/*recovery*' ':(exclude)scripts/migrations/*recovery.sql' \
    ':(exclude)Dockerfile.recovery*' ':(exclude)compose.recovery.yaml' \
    ':(exclude)docs/**' ':(exclude)README.md' ':(exclude)Taskfile.yml' \
    ':(exclude).github/workflows/*' ':(exclude).env.example'; then
    echo worker
else
    echo mixed
fi
