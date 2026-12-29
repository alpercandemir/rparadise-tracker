#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
action=${1:?command required}
target=${RECOVERY_TARGET:-local}
project=${RECOVERY_PROJECT:-rparadise-tracker}
[[ $project =~ ^[a-z0-9][a-z0-9_-]*$ ]] || exit 2
if [[ $action == deploy ]]; then
    [[ $target == production && ${RELEASE:-} =~ ^[a-f0-9]{40}$ ]] || {
        echo "Set TARGET=production and RELEASE to the tested full SHA." >&2; exit 2; }
    echo "production via Deploy on main, recovery-worker only, revision $RELEASE"
    case ${DRY_RUN:-false} in
        true|1) exit 0 ;;
        false|0) ;;
        *) echo 'Invalid DRY_RUN' >&2; exit 2 ;;
    esac
    exec gh workflow run deploy.yml --repo alpercandemir/rparadise-tracker --ref main \
        -f image_sha="$RELEASE" -f target=worker
fi
source scripts/recovery-compose.sh
case "$action" in
    logs) worker_compose logs --no-log-prefix --timestamps --tail=120 recovery-worker |
        awk '/^[^ ]+ \{"(build|mode|worker|dispatch|run|error)"/ {print}' ;;
    status|pause|resume|auto|observe|scan|retry-mail)
        args=("$action")
        if [[ $action == status && -n ${INCIDENT:-} ]]; then
            [[ $INCIDENT =~ ^[0-9]+$ ]] || exit 2
            args+=(--incident "$INCIDENT")
        fi
        worker_compose exec -T recovery-worker python -m recovery "${args[@]}" ;;
    *) exit 2 ;;
esac
