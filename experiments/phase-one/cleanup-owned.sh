#!/usr/bin/env bash
# Run in a fresh process to keep teardown independent of the caller's traps.
set -uo pipefail

status=$1
failed=$2
local_endpoint=$3
identity=$4
prefix=$5
mode=$6
emqx_browser=$7
label_key=org.hassfleet.phase-one

if [[ "$local_endpoint" != "unix://$HOME/.docker/run/docker.sock" ||
      "$identity" != 'Docker Desktop|inactive|'?* ||
      ! "$prefix" =~ ^hfp1-[0-9a-f]{12}$ ]]; then
    printf 'Cleanup skipped because the local lab identity is invalid\n' >&2
    exit 1
fi
outer() { docker --host "$local_endpoint" "$@"; }
if [[ "$(outer info --format '{{.OperatingSystem}}|{{.Swarm.LocalNodeState}}|{{.ID}}' 2>/dev/null)" != "$identity" ]]; then
    printf 'Cleanup skipped because the Docker Desktop engine identity changed\n' >&2
    exit 1
fi
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=experiments/phase-one/owned-resources.sh
source "$here/owned-resources.sh"

if [[ "$emqx_browser" == 1 ]]; then
    remove_owned container "$prefix-browser-relay" || failed=1
    remove_owned network "$prefix-browser-net" || failed=1
fi
if [[ "$mode" == --browser || "$mode" == --emqx-ingress ]]; then
    remove_owned container "$prefix-core" || failed=1
fi
remove_owned container "$prefix-controller" || failed=1
remove_owned container "$prefix-setup" || failed=1
if [[ "$mode" == --browser || "$mode" == --emqx-ingress ]]; then
    if [[ "$mode" == --browser ]]; then
        remove_owned container "$prefix-anchor" || failed=1
    fi
    remove_owned volume "$prefix-core" || failed=1
    remove_owned network "$prefix-core-net" || failed=1
fi
if [[ "$mode" == --emqx-ingress ]]; then
    remove_owned volume "$prefix-core-socket" || failed=1
fi
remove_owned container "$prefix-manager" || failed=1
remove_owned volume "$prefix-state" || failed=1
remove_owned volume "$prefix-socket" || failed=1
remove_owned network "$prefix-outer" || failed=1
if (( status == 0 && failed != 0 )); then status=1; fi
exit "$status"
