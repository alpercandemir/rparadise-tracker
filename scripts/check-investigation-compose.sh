#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
unset GEMINI_API_KEY GEMINI_API_KEY_FILE
base=(docker compose --env-file /dev/null -p investigation-validation -f compose.yaml -f compose.recovery.yaml --profile recovery)
"${base[@]}" config --quiet
if "${base[@]}" config --services | grep -Fxq investigation-worker; then exit 1; fi
export GEMINI_API_KEY=fixture-only GEMINI_API_KEY_FILE=/tmp/fixture-only
for source in none file env; do
    files=(-f compose.investigation.yaml --profile investigation)
    if [[ $source != none ]]; then files+=(-f "compose.investigation-key-$source.yaml"); fi
    INVESTIGATION_ENABLED=true "${base[@]}" "${files[@]}" config --format json | python3 -c '
import json,sys
services=json.load(sys.stdin)["services"]
reader=services["investigation-worker"]
mail=services["recovery-worker"]
assert not reader.get("ports") and reader["read_only"]
assert all("GEMINI" not in str(v) and "gemini_api_key" not in str(v) for v in mail.values())
assert all("RECOVERY_" not in key for key in reader["environment"])
assert {v["source"] for v in reader["secrets"]} == ({"investigation_password","gemini_api_key"} if sys.argv[1]=="file" else {"investigation_password"})
assert ("GEMINI_API_KEY" in reader["environment"]) == (sys.argv[1]=="env")
assert mail["environment"]["INVESTIGATION_ENABLED"] == reader["environment"]["INVESTIGATION_ENABLED"] == "true"
assert any(v["target"]=="/handoff" and v["read_only"] for v in mail["volumes"])
assert not any(v["target"]=="/private" for v in mail["volumes"])
' "$source"
    echo "Validated investigation overlay ($source)"
done
