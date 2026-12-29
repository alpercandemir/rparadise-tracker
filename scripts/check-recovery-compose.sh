#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export GRAFANA_ADMIN_PASSWORD=fixture PG_EXPORTER_PASSWORD=fixture APP_IMAGE=example.invalid/app:fixture
compose=(docker compose --env-file /dev/null -p recovery-validation -f compose.yaml)
"${compose[@]}" config --quiet
if "${compose[@]}" config --services | grep -Fxq recovery-worker; then exit 1; fi
for overlay in local production; do
    files=(-f compose.yaml)
    if [[ $overlay == production ]]; then
        files=(-f compose.yaml -f compose.observability.yaml -f compose.production.yaml)
    fi
    worker=(docker compose --env-file /dev/null -p recovery-validation "${files[@]}" -f compose.recovery.yaml --profile recovery)
    for provider in default 000form 000form-smtp smtp; do
        if [[ $provider == default ]]; then
            unset RECOVERY_EMAIL_PROVIDER
        else
            export RECOVERY_EMAIL_PROVIDER=$provider
        fi
        "${worker[@]}" config --quiet
        "${worker[@]}" config --format json | python3 -c '
import json, os, sys
from pathlib import Path

config = json.load(sys.stdin)
worker = config["services"]["recovery-worker"]
provider = os.environ.get("RECOVERY_EMAIL_PROVIDER", "000form")
assert worker["environment"]["RECOVERY_EMAIL_PROVIDER"] == provider
source, = (s["source"] for s in worker["secrets"] if s["target"] == "smtp_password")
expected = Path("/dev/null") if provider == "000form" else Path(".secrets/recovery_smtp_password").absolute()
assert Path(config["secrets"][source]["file"]) == expected
'
        echo "Validated $overlay recovery-worker with $provider"
    done
done
