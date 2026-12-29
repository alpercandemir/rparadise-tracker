#!/usr/bin/env bash
# Invoked on the Docker host only by the existing environment-approved Deploy job.
set -euo pipefail
revision=${1:?full release SHA required}
[[ $revision =~ ^[a-f0-9]{40}$ ]] || exit 2
if [[ ! -f .recovery-enabled ]]; then
    echo 'Worker intentionally disabled. No recovery release selected.'
    exit 0
fi
target=production
project=rparadise-tracker
source scripts/recovery-compose.sh
exec 9>.recovery-rollout.lock
flock -w 10 9
registry=ghcr.io/alpercandemir/rparadise-tracker-recovery
tag="$registry:sha-$revision"
service=recovery-worker
image_revision() {
    docker image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$1"
}
old=""
if [[ -f compose.recovery.yaml ]]; then
    old=$(worker_compose ps -q "$service")
fi
previous=""
old_sha=none
if [[ -n $old ]]; then
    previous=$(docker inspect --format '{{.Image}}' "$old")
    old_sha=$(image_revision "$previous")
fi
echo "Worker previous=$old_sha requested=$revision"
docker pull "$tag" >/dev/null
pinned=$(docker image inspect --format '{{index .RepoDigests 0}}' "$tag")
[[ $pinned == "$registry"@sha256:* && $(image_revision "$pinned") == "$revision" ]] || {
    echo 'Recovery image identity mismatch. Existing service unchanged.' >&2; exit 1; }
export RECOVERY_IMAGE=$pinned
# Validate the new overlay and prerequisites before touching the old worker.
options=(--env-file .env -f compose.yaml -f compose.recovery.yaml.next)
expected=$(worker_compose run --rm --no-deps -T "$service" python -m recovery preflight) || {
    echo 'Check recovery migration, grants, collector protocol and mail settings. Existing service unchanged.' >&2
    exit 1
}
[[ $expected =~ ^(paused|auto|observe)\ [0-9]+$ ]] || exit 1
if [[ $expected == *" 0" ]]; then expected="${expected% *} 1"; fi
switch_worker() {
    local image=$1 sha=$2 actual id identity
    export RECOVERY_IMAGE=$image
    id=$(docker image inspect --format '{{.Id}}' "$image") || return 1
    worker_compose up --force-recreate --no-build --pull never --no-deps --wait --wait-timeout 100 -d "$service" || return 1
    actual=$(worker_compose ps -q "$service") || return 1
    [[ -n $actual && $(docker inspect --format '{{.Image}}' "$actual") == "$id" ]] || return 1
    identity=$(worker_compose exec -T "$service" python -m recovery identity) || return 1
    [[ $identity == "$expected $sha" ]]
}
if switch_worker "$pinned" "$revision"; then
    mv compose.recovery.yaml.next compose.recovery.yaml
    printf '%s\n' "$pinned" > .recovery-image
    echo "Worker healthy revision=$revision image=$pinned mode/revision=$expected"
    exit 0
fi
worker_compose stop --timeout 45 "$service"
options=(--env-file .env -f compose.yaml -f compose.recovery.yaml)
if [[ -n $previous && $old_sha =~ ^[0-9a-f]{40}$ ]]; then
    # An existing local immutable image ID is sufficient even if its registry tag moved.
    rollback="$registry:rollback-$old_sha"
    docker tag "$previous" "$rollback"
    if switch_worker "$rollback" "$old_sha"; then
        echo "Worker activation failed. Rollback healthy revision=$old_sha mode/revision=$expected"
        exit 1
    fi
    worker_compose stop --timeout 45 "$service"
fi
echo 'Worker stopped. No verified rollback available. Inspect prerequisites before retrying.'
exit 1
