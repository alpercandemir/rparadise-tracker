#!/usr/bin/env bash
set -euo pipefail
target=${RECOVERY_TARGET:-local}
project=${RECOVERY_PROJECT:-rparadise-tracker}
[[ $project =~ ^[a-z0-9][a-z0-9_-]*$ && $target =~ ^(production|local)$ ]] || exit 2
source scripts/recovery-compose.sh
args=("$1")
case "$1" in
    report)
        [[ ${INCIDENT:-} =~ ^[1-9][0-9]*$ ]] || exit 2
        args+=(--incident "$INCIDENT") ;;
    status) ;;
    eval-paid)
        [[ ${ALLOW_PAID_SYNTHETIC:-} == yes ]] || { echo "Explicit ALLOW_PAID_SYNTHETIC=yes required" >&2; exit 2; }
        args+=(--allow-paid-synthetic) ;;
    *) exit 2 ;;
esac
docker compose -p "$project" "${options[@]}" -f compose.investigation.yaml --profile recovery --profile investigation exec -T investigation-worker python -m investigation "${args[@]}"
