#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || "$1" != desktop-linux ]]; then
    printf 'Usage: bash run.sh desktop-linux\n' >&2
    exit 2
fi

desktop=(docker --context desktop-linux)
"${desktop[@]}" context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' |
    grep -qxF "unix://$HOME/.docker/run/docker.sock"
"${desktop[@]}" info --format '{{.OperatingSystem}}' | grep -qxF 'Docker Desktop'

here=$(cd "$(dirname "$0")" && pwd)
prefix="hassfleet-transport-$(openssl rand -hex 6)"
label=io.hassfleet.transport
volume="$prefix-volume"
network="$prefix-net"
server="$prefix-api"
password=$(openssl rand -hex 24)
python_image=docker.io/library/python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
mqtt=ghcr.io/home-assistant/app-mosquitto:7.1.3@sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1
editor=ghcr.io/home-assistant/app-configurator:6.3.1@sha256:95003ec498bf6060e9bfcbd1ad71da67051fdd2088e163abceae687419702f95
options=/addons/self/options/config
# This positional argument expands in the container shell.
# shellcheck disable=SC2016
library='source /usr/lib/bashio/bashio.sh; bashio::api.supervisor GET "$1" false .transport'

cleanup() {
    "${desktop[@]}" rm -f "$server" >/dev/null 2>&1 || true
    "${desktop[@]}" network rm "$network" >/dev/null 2>&1 || true
    "${desktop[@]}" volume rm "$volume" >/dev/null 2>&1 || true
}
trap cleanup EXIT

"${desktop[@]}" network create --internal --label "$label=$prefix" "$network" >/dev/null
"${desktop[@]}" volume create --label "$label=$prefix" "$volume" >/dev/null
"${desktop[@]}" run --detach --name "$server" --label "$label=$prefix" \
    --network "$network" --network-alias supervisor --cap-drop ALL \
    --mount "type=volume,source=$volume,target=/fixture" \
    --mount "type=bind,source=$here/fixture.py,target=/probe.py,readonly" \
    --env "LAB_BEARER=$password" "$python_image" python -B /probe.py >/dev/null

wait_for_socket() {
    for ((attempt=0; attempt<25; attempt++)); do
        if "${desktop[@]}" exec "$server" test -S /fixture/supervisor.sock; then return 0; fi
        sleep 1
    done
    printf 'Unix listener did not start\n' >&2
    return 1
}
wait_for_socket

app_options() {
    local name=$1 image=$2
    local result
    local socket_mount="type=volume,source=$volume,target=/fixture,readonly"
    result=$("${desktop[@]}" run --rm --network none --entrypoint curl \
        --cap-drop ALL --mount "$socket_mount" "$image" \
        --unix-socket /fixture/supervisor.sock --fail --silent --max-time 5 "http://supervisor$options")
    grep -qF '"transport": "unix"' <<<"$result"
    printf 'PASS %s: stock curl retrieves the mounted Unix-socket response\n' "$name"

    if result=$("${desktop[@]}" run --rm --network none --entrypoint /bin/bash \
        --cap-drop ALL --mount "$socket_mount" \
        --env SUPERVISOR_SOCKET=/fixture/supervisor.sock "$image" \
        -c "$library" bash "$options" 2>&1); then
        printf '%s unexpectedly read app options using only SUPERVISOR_SOCKET\n' "$name" >&2
        return 1
    fi
    grep -qF 'Could not resolve host: supervisor' <<<"$result"
    printf 'PASS %s: embedded Bashio requires TCP for app options\n' "$name"

    result=$("${desktop[@]}" run --rm --network "$network" --entrypoint /bin/bash \
        --cap-drop ALL --env SUPERVISOR_API=http://supervisor:8080 \
        --env "SUPERVISOR_TOKEN=$password" "$image" -c "$library" bash "$options")
    [[ "$result" == tcp ]]
    printf 'PASS %s: embedded Bashio reads app options via authenticated TCP\n' "$name"
}

app_options Mosquitto "$mqtt"
app_options 'File editor' "$editor"

"${desktop[@]}" stop "$server" >/dev/null
"${desktop[@]}" rm "$server" >/dev/null
"${desktop[@]}" network rm "$network" >/dev/null
"${desktop[@]}" volume rm "$volume" >/dev/null
trap - EXIT
