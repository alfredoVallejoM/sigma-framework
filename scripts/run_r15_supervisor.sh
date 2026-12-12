#!/usr/bin/env bash
set -euo pipefail
umask 0022

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
workspace=${1:-"$repo/../$(basename -- "$repo")-r15-local-data"}
if [[ $# -gt 0 ]]; then shift; fi
campaigns=("$@")
if [[ ${#campaigns[@]} -eq 0 ]]; then
  campaigns=(wave1 wave2 wave3a amendment stat engineering)
fi
selected=" "
for campaign in "${campaigns[@]}"; do
  case "$campaign" in
    wave1|wave2|wave3a|amendment|stat|engineering) ;;
    *) printf 'Unknown campaign: %s\n' "$campaign" >&2; exit 2 ;;
  esac
  if [[ "$selected" == *" $campaign "* ]]; then
    printf 'Duplicate campaign: %s\n' "$campaign" >&2
    exit 2
  fi
  selected+="$campaign "
done
python_bin=${PYTHON_BIN:-python3.13}
workers=${R15_WORKERS:-2}
mkdir -p -- "$workspace"
workspace=$(cd -- "$workspace" && pwd)
state="$workspace/r15-supervisor.state"
log="$workspace/r15-supervisor.log"
child=

exec >> "$log" 2>&1
cd -- "$repo"

record() {
  printf '%s %s\n' "$(date --iso-8601=seconds)" "$*"
  printf '%s\n' "$*" > "$state"
}

finish() {
  local rc=$?
  trap - EXIT INT TERM HUP
  if [[ -n "$child" ]]; then
    kill -TERM -- "-$child" 2>/dev/null || true
    wait "$child" || true
  fi
  record "supervisor-exit=$rc"
  exit "$rc"
}

run() {
  setsid "$@" &
  child=$!
  wait "$child"
  child=
}

trap finish EXIT
trap 'exit 143' TERM HUP
trap 'exit 130' INT

for campaign in wave1 wave2 wave3a amendment stat engineering; do
  [[ "$selected" == *" $campaign "* ]] || continue
  record "$campaign-preflight-start"
  run "$python_bin" -m scripts.run_r15_local check --workspace "$workspace" --campaign "$campaign"
  campaign_workers=$workers
  [[ "$campaign" != stat ]] || campaign_workers=1
  record "$campaign-resume-start workers=$campaign_workers"
  run "$python_bin" -m scripts.run_r15_local run --workspace "$workspace" --campaign "$campaign" --workers "$campaign_workers"
  record "$campaign-audit-start"
  run "$python_bin" -m scripts.run_r15_local audit --workspace "$workspace" --campaign "$campaign"
  record "$campaign-audit-pass"
done

if [[ ${#campaigns[@]} -ne 6 ]]; then
  record "selected-campaigns-complete final-pending"
  exit 0
fi

record "final-start"
run "$python_bin" -m scripts.run_r15_local final --workspace "$workspace"
run "$python_bin" -m scripts.extract_r15_local --workspace "$workspace" --output "$workspace/r15-extraction.json"
record "final-candidate-ready"
