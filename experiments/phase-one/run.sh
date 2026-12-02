#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 || "$1" != desktop-linux ||
      ( $# == 2 && "$2" != --bootstrap-only ) ]]; then
    printf 'Usage: bash run.sh desktop-linux [--bootstrap-only]\n' >&2
    exit 2
fi

unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH
context_endpoint=$(docker --context desktop-linux context inspect desktop-linux     --format '{{.Endpoints.docker.Host}}')
local_endpoint="unix://$HOME/.docker/run/docker.sock"
if [[ "$context_endpoint" != "$local_endpoint" ]]; then
    printf 'Expected the local Docker Desktop Unix endpoint\n' >&2
    exit 1
fi

outer() { docker --host "$local_endpoint" "$@"; }
engine_identity() {
    outer info --format '{{.OperatingSystem}}|{{.Swarm.LocalNodeState}}|{{.ID}}'
}

identity=$(engine_identity)
if [[ "$identity" != 'Docker Desktop|inactive|'?* ]]; then
    printf 'Expected the local Docker Desktop engine outside Swarm mode\n' >&2
    exit 1
fi

prefix="hfp1-$(openssl rand -hex 6)"
label_key=org.hassfleet.phase-one
label="$label_key=$prefix"
manager="$prefix-manager"
controller="$prefix-controller"
outer_net="$prefix-outer"
socket_volume="$prefix-socket"
state_volume="$prefix-state"
nested_endpoint=unix:///manager/docker.sock
dind=docker.io/library/docker:29.0.4-dind@sha256:c9699f4fc7365e8daad3eb48ce3b62dc118b2a5267f7be7bcd3c4e4b2f1cfb4c

remove_owned() {
    local kind=$1 name=$2 actual field
    if [[ "$kind" == container ]]; then
        field=.Config.Labels
    else
        field=.Labels
    fi
    if ! actual=$(outer inspect --type "$kind" --format "{{index $field \"$label_key\"}}"         "$name" 2>/dev/null); then
        return
    fi
    if [[ "$actual" != "$prefix" ]]; then
        printf 'Cleanup left %s %s because its owner label differs\n' "$kind" "$name" >&2
        return 1
    fi
    if [[ "$kind" == container ]]; then
        outer rm --force --volumes "$name" >/dev/null
    else
        outer "$kind" rm "$name" >/dev/null
    fi
}

finish() {
    local status=$? failed=0
    trap - EXIT
    if [[ "$(engine_identity 2>/dev/null || true)" != "$identity" ]]; then
        printf 'Cleanup skipped because the Docker Desktop engine identity changed\n' >&2
        failed=1
    else
        remove_owned container "$controller" || failed=1
        remove_owned container "$manager" || failed=1
        remove_owned volume "$state_volume" || failed=1
        remove_owned volume "$socket_volume" || failed=1
        remove_owned network "$outer_net" || failed=1
    fi
    if (( status == 0 && failed != 0 )); then status=1; fi
    exit "$status"
}

nested() {
    outer exec "$manager" docker --host "$nested_endpoint" "$@"
}

trap finish EXIT
outer network create --label "$label" "$outer_net" >/dev/null
outer volume create --label "$label" "$socket_volume" >/dev/null
outer run --detach --label "$label" --name "$manager" --privileged     --network "$outer_net" --mount "type=volume,source=$socket_volume,target=/manager"     "$dind" dockerd --host "$nested_endpoint" >/dev/null

for ((attempt=0; attempt<30; attempt++)); do
    if nested info --format '{{.Swarm.LocalNodeState}}' >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
[[ "$attempt" -lt 30 ]]
[[ "$(nested info --format '{{.Swarm.LocalNodeState}}')" == inactive ]]
nested swarm init --advertise-addr eth0 >/dev/null
[[ "$(nested info --format '{{.Swarm.ControlAvailable}}')" == true ]]
[[ "$(nested node ls --quiet | wc -l | tr -d ' ')" == 1 ]]
[[ "$(engine_identity)" == "$identity" ]]
printf 'PASS isolated single-node Docker Swarm over its private Unix socket\n'

if [[ "${2:-}" != --bootstrap-only ]]; then
    printf 'The Phase 1 CLI adapter has not been wired into this runner\n' >&2
    exit 2
fi
