#!/usr/bin/env bash
# Coordinate only with the explicitly named run.sh --commission lab.
set -euo pipefail

if [[ $# != 2 || "$1" != desktop-linux || ! "$2" =~ ^[0-9a-f]{8}$ ]]; then
    printf 'Usage: bash network-run.sh desktop-linux RUN_ID\n' >&2
    exit 2
fi
unset DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS_VERIFY DOCKER_CERT_PATH
endpoint="unix://$HOME/.docker/run/docker.sock"
[[ "$(docker --context desktop-linux context inspect desktop-linux --format '{{.Endpoints.docker.Host}}')" == "$endpoint" ]]
outer() { docker --host "$endpoint" "$@"; }
engine_identity() { outer info --format '{{.OperatingSystem}}|{{.Swarm.LocalNodeState}}|{{.ID}}'; }
identity=$(engine_identity)
[[ "$identity" == 'Docker Desktop|inactive|'?* ]]

run_id=$2
prefix="hassfleet-matter-$run_id"
manager="$prefix-manager"
worker="$prefix-worker"
lan="$prefix-lan"
image=docker.io/library/node:22.22.0-bookworm-slim@sha256:dd9d21971ec4395903fa6143c2b9267d048ae01ca6d3ea96f16cb30df6187d94
here=$(cd "$(dirname "$0")" && pwd)

owned() {
    local kind=$1 name=$2 field=.Labels
    if [[ "$kind" == container ]]; then field=.Config.Labels; fi
    [[ "$(outer inspect --type "$kind" --format "{{index $field \"org.hassfleet.matter-hub\"}}" "$name")" == "$run_id" ]]
}

validate_lab() {
    local peer
    [[ "$(engine_identity)" == "$identity" ]]
    owned container "$manager"
    owned container "$worker"
    owned network "$lan"
    owned volume "$prefix-commission"
    [[ "$(outer network inspect --format '{{.Internal}}/{{.EnableIPv6}}' "$lan")" == true/true ]]
    for peer in "$manager" "$worker"; do
        [[ "$(outer inspect --format "{{len .NetworkSettings.Networks}}/{{(index .NetworkSettings.Networks \"$lan\").NetworkID}}" "$peer")" == '1/'?* ]]
        [[ -z "$(outer port "$peer")" ]]
    done
}

private_address() {
    outer inspect --format "{{(index .NetworkSettings.Networks \"$lan\").GlobalIPv6Address}}" "$1"
}

wait_for() {
    local description=$1 attempt
    shift
    for ((attempt=0; attempt<45; attempt++)); do
        if "$@"; then return 0; fi
        sleep 2
    done
    printf 'Timed out waiting for %s\n' "$description" >&2
    return 1
}

pairing_ready() { outer exec "$worker" test -s /commission/pairing.json; }
restart_done() { [[ "$(outer exec "$worker" cat /commission/restart-done 2>/dev/null)" == "$run_id" ]]; }
mark() {
    # The child shell opens the exact scratch file.
    # shellcheck disable=SC2016
    printf '%s\n' "$run_id" | outer exec -i "$worker" sh -eu -c 'umask 077; cat > "$1"' sh "/commission/$1"
}
core_state() {
    # The literal shell runs only inside the owner-labelled disposable Engine.
    # shellcheck disable=SC2016
    [[ "$(outer exec "$manager" sh -eu -c '
        task=$(docker --host unix:///var/run/docker.sock ps --quiet --filter label=com.docker.swarm.service.name=core)
        test -n "$task"
        docker --host unix:///var/run/docker.sock exec "$task" python -B /fixtures/run_fixture.py state
    ')" == "$1" ]]
}

validate_lab
bridge_ip=$(private_address "$manager")
worker_ip=$(private_address "$worker")
python3 - "$run_id" "$bridge_ip" "$worker_ip" <<'PY'
from ipaddress import IPv6Address, IPv6Network
import sys

run, manager, worker = sys.argv[1:]
lab = IPv6Network(f"fd4d:{run[:4]}:{run[4:]}::/64")
addresses = {IPv6Address(address) for address in (manager, worker)}
if len(addresses) != 2 or not all(address in lab for address in addresses):
    raise SystemExit("Expected distinct peer addresses on the run-owned IPv6 LAN")
PY

scratch=$(mktemp -d)
cleanup() { python3 -c 'import shutil,sys; shutil.rmtree(sys.argv[1])' "$scratch"; }
trap cleanup EXIT
cp "$here/network-client/"{acceptance.mjs,package.json,package-lock.json} "$scratch/"
(cd "$scratch" && npm ci --ignore-scripts --omit=optional --no-audit --no-fund >/dev/null)
wait_for 'the synthetic pairing file' pairing_ready
validate_lab
outer exec "$worker" sh -eu -c 'umask 077; test ! -e /commission/client; mkdir /commission/client /commission/state'
outer cp "$scratch/." "$worker:/commission/client/"

phase() {
    local name=$1
    local -a mounts=(--mount "type=bind,source=/commission/client,target=/client,readonly"
        --mount "type=bind,source=/commission/state,target=/commission/state")
    if [[ "$name" == commission ]]; then
        mounts+=(--mount "type=bind,source=/commission/pairing.json,target=/commission/pairing.json,readonly")
    fi
    outer exec "$worker" docker --host unix:///var/run/docker.sock run --rm --pull=never \
        --name "$prefix-client-$name" --label "org.hassfleet.matter-hub=$run_id" \
        --network host --read-only --cap-drop ALL --security-opt no-new-privileges \
        "${mounts[@]}" "$image" timeout -k 5s 150s node /client/acceptance.mjs \
        "$name" eth0 "$worker_ip" "$bridge_ip"
}

wait_for 'Core switch off before commissioning' core_state off
phase commission
wait_for 'Core switch on after Matter command' core_state on
printf '%s\n' 'PASS stock Home Assistant confirms the Matter turn-on changed the synthetic switch'
validate_lab
mark restart-request
wait_for 'the supervised Matter Hub replacement' restart_done
validate_lab
phase resume
wait_for 'Core switch off after the resumed Matter command' core_state off
printf '%s\n' 'PASS stock Home Assistant confirms the post-restart Matter turn-off changed the same switch'
mark "done"
