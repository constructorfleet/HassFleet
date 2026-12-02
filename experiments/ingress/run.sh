#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || $1 != desktop-linux ]]; then
    printf 'Usage: bash run.sh desktop-linux\n' >&2
    exit 2
fi
desktop=(docker --context desktop-linux)
"${desktop[@]}" context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' |
    grep -qxF "unix://$HOME/.docker/run/docker.sock"
"${desktop[@]}" info --format '{{.OperatingSystem}}' | grep -qxF 'Docker Desktop'

cd "$(dirname "$0")"
app=ghcr.io/home-assistant/app-configurator:6.3.1@sha256:95003ec498bf6060e9bfcbd1ad71da67051fdd2088e163abceae687419702f95
probe=docker.io/curlimages/curl:8.18.0@sha256:d94d07ba9e7d6de898b6d96c1a072f6f8266c687af78a74f380087a0addf5d17
prefix="hassfleet-ingress-$(openssl rand -hex 6)"
backend="$prefix-app"
network="$prefix-net"
relay="$prefix-relay"
fixture="$prefix-supervisor"
token=$(openssl rand -hex 24)

cleanup() {
    status=$?
    if [[ $status != 0 ]]; then
        "${desktop[@]}" logs --tail 30 "$backend" >&2 2>/dev/null || true
    fi
    "${desktop[@]}" rm -fv "$backend" "$relay" "$fixture" >/dev/null 2>&1 || true
    "${desktop[@]}" network rm "$network" >/dev/null 2>&1 || true
}
trap cleanup EXIT

"${desktop[@]}" pull "$app" >/dev/null
"${desktop[@]}" pull "$probe" >/dev/null
"${desktop[@]}" network create --internal --label io.hassfleet.ingress-probe "$network" >/dev/null
"${desktop[@]}" run --detach --name "$fixture" --label io.hassfleet.ingress-probe \
    --network "$network" --network-alias supervisor --entrypoint python3 \
    --env "LAB_TOKEN=$token" \
    --mount "type=bind,source=$PWD/supervisor_fixture.py,target=/fixture.py,readonly" \
    "$app" /fixture.py >/dev/null
"${desktop[@]}" run --detach --name "$relay" --label io.hassfleet.ingress-probe \
    --network "$network" --entrypoint sleep "$probe" 300 >/dev/null
relay_ip=$("${desktop[@]}" inspect --format "{{(index .NetworkSettings.Networks \"$network\").IPAddress}}" "$relay")

start_backend() {
    "${desktop[@]}" run --detach --name "$backend" --label io.hassfleet.ingress-probe \
        --network "$network" --network-alias file-editor \
        --tmpfs /homeassistant:rw --env "SUPERVISOR_TOKEN=$token" "$@" "$app" >/dev/null
}

http_status() {
    local container="$1" url="$2"
    "${desktop[@]}" exec "$container" curl -sS --max-time 3 -o /dev/null -w '%{http_code}' "$url"
}

wait_ready() {
    local attempt
    for ((attempt=0; attempt<25; attempt++)); do
        if [[ $(http_status "$backend" http://127.0.0.1:8099/api/netstat 2>/dev/null) == 200 ]]; then
            return 0
        fi
        sleep 1
    done
    printf 'File editor did not become ready\n' >&2
    return 1
}

start_backend
wait_ready
printf '%s\n' 'PASS stock local backend returns HTTP 200'
[[ $(http_status "$relay" http://file-editor:8099/api/netstat) == 420 ]]
printf '%s\n' 'PASS stock backend rejects relay with HTTP 420'
"${desktop[@]}" rm -fv "$backend" >/dev/null

start_backend --env "HC_ALLOWED_NETWORKS=127.0.0.1,${relay_ip}/32"
wait_ready
[[ $(http_status "$relay" http://file-editor:8099/) == 200 ]]
"${desktop[@]}" exec "$relay" curl -fsS --max-time 3 http://file-editor:8099/ |
    grep -i 'hass configurator\|file editor' >/dev/null
printf '%s\n' 'PASS profiled backend serves File editor through the admitted relay with HTTP 200'
[[ $("${desktop[@]}" run --rm --network "$network" "$probe" -sS --max-time 3 \
    -o /dev/null -w '%{http_code}' http://file-editor:8099/) == 420 ]]
printf '%s\n' 'PASS profiled backend rejects a separate peer with HTTP 420'
