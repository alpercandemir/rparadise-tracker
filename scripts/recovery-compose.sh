# Sourced by the operator CLI and the protected host rollout.
case "$target" in
    local)
        project=${RECOVERY_PROJECT:-rparadise-tracker-local}
        options=(--env-file /dev/null)
        if [[ -f .env.recovery.local ]]; then options+=(--env-file .env.recovery.local); fi
        options+=(-f compose.yaml -f compose.recovery.yaml) ;;
    production)
        options=(--env-file .env -f compose.yaml -f compose.recovery.yaml) ;;
    test)
        [[ $project =~ ^rpdemo[a-f0-9]{12}$ && -n ${FIXTURES:-} ]] || exit 2
        options=(--env-file /dev/null -f compose.recovery.yaml -f scripts/recovery_demo/compose.yaml) ;;
    *) echo "Unknown recovery target" >&2; exit 2 ;;
esac
echo "Recovery environment=$target project=$project" >&2
worker_compose() {
    local files=("${options[@]}")
    if [[ $target == production && -f .investigation-enabled ]]; then
        files+=(-f compose.investigation.yaml)
    fi
    docker compose -p "$project" "${files[@]}" --profile recovery "$@"
}
