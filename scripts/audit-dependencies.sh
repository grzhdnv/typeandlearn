#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

report_dir=dependency-audit
mkdir -p "$report_dir"
status=0

run_audit() {
    local name="$1"
    shift
    local report="$report_dir/$name.json"

    if "$@" > "$report"; then
        printf '%s audit passed. Report: %s\n' "$name" "$report"
    else
        local result=$?
        printf '%s audit exited with status %s. Report: %s\n' "$name" "$result" "$report" >&2
        status=1
    fi
}

# Audit the deployment target independent of the local host platform.
run_audit python uv audit --locked --python-version 3.14 \
    --python-platform x86_64-unknown-linux-gnu --output-format json
run_audit npm-workspace npm audit --package-lock-only --include=dev --json
run_audit npm-frontend npm --prefix apps/frontend audit --package-lock-only --include=dev --json

exit "$status"
