#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 3 ]] || [[ ! "$1" =~ ^[0-9a-f]{8}$ || ! "$2" =~ ^[1-9][0-9]{0,4}$ ]] ||
    [[ "$2" -gt 65535 ]]; then
    printf '%s\n' 'Usage: browser.sh RUN_ID LOOPBACK_PORT onboard|install|configure|start|logs|stop|remove|catalog-reset|close' >&2
    exit 2
fi
run_id=$1
port=$2
phase=$3
here=$(cd -- "$(dirname -- "$0")" && pwd)
browser=(npx --yes --package @playwright/cli@0.1.25 playwright-cli "-s=hflc-$run_id")
scratch="${TMPDIR:-/tmp}/hflc-browser-$run_id"
umask 077
case "$phase" in
    onboard)
        read -r password
        [[ "$password" =~ ^[0-9a-f]{48}$ ]]
        mkdir "$scratch"
        ;;
    install|configure|start|logs|stop|remove|catalog-reset|close)
        [[ -d "$scratch" && ! -L "$scratch" ]]
        password=
        ;;
    *)
        exit 2
        ;;
esac
cd "$scratch"
if [[ "$phase" == close ]]; then
    "${browser[@]}" close >/dev/null
    cd /
    rm -rf -- "$scratch"
    exit 0
fi
output=$(mktemp "$scratch/attempt.XXXXXX")
trap 'rm -f -- "$output"' EXIT
if [[ "$phase" == onboard ]]; then
    "${browser[@]}" open "http://127.0.0.1:$port/" > "$output" 2>&1
fi
assertion=$(sed -e "s/__PHASE__/$phase/g" -e "s/__PASSWORD__/$password/g" "$here/../lifecycle/assert-browser.js")
if "${browser[@]}" run-code "$assertion" > "$output" 2>&1 &&
    grep -Fq "\"phase\":\"$phase\",\"passed\":true" "$output"; then
    printf 'BROWSER PASS %s\n' "$phase"
else
    if [[ -n "$password" ]]; then
        sed "s/$password/[lab credential]/g" "$output" >&2
    else
        cat "$output" >&2
    fi
    exit 1
fi
