#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || $1 != desktop-linux ]]; then
    printf 'Usage: bash run-native.sh desktop-linux\n' >&2
    exit 2
fi
desktop=(docker --context desktop-linux)
"${desktop[@]}" context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' |
    grep -qxF "unix://$HOME/.docker/run/docker.sock"
"${desktop[@]}" info --format '{{.OperatingSystem}}' | grep -qxF 'Docker Desktop'

cd "$(dirname "$0")"
store=$(cd ../store && pwd)
app=ghcr.io/home-assistant/app-configurator:6.3.1@sha256:95003ec498bf6060e9bfcbd1ad71da67051fdd2088e163abceae687419702f95
ha=ghcr.io/home-assistant/home-assistant:2026.11.3@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
prefix="hassfleet-ingress-$(openssl rand -hex 6)"
config="$prefix-config"
backend="$prefix-app"
app_net="$prefix-app-net"
core_net="$prefix-core-net"
core="$prefix-core"
gateway="$prefix-supervisor"
core_token=$(openssl rand -hex 24)
app_token=$(openssl rand -hex 24)
route_token=$(openssl rand -hex 16)

cleanup() {
    status=$?
    if [[ $status != 0 ]]; then
        for name in "$core" "$gateway" "$backend"; do
            printf 'Inspecting lab error for %s\n' "$name" >&2
            "${desktop[@]}" logs --tail 12 "$name" >&2 2>/dev/null || true
        done
    fi
    "${desktop[@]}" rm -fv "$core" "$backend" "$gateway" >/dev/null 2>&1 || true
    "${desktop[@]}" network rm "$core_net" "$app_net" >/dev/null 2>&1 || true
    "${desktop[@]}" volume rm "$config" >/dev/null 2>&1 || true
}
trap cleanup EXIT

for image in "$app" "$ha"; do "${desktop[@]}" pull "$image" >/dev/null; done
for network in "$core_net" "$app_net"; do
    "${desktop[@]}" network create --internal --label io.hassfleet.ingress-probe "$network" >/dev/null
done
"${desktop[@]}" volume create --label io.hassfleet.ingress-probe "$config" >/dev/null
"${desktop[@]}" run --detach --name "$gateway" --label io.hassfleet.ingress-probe \
    --network "$core_net" --network-alias supervisor --entrypoint python \
    --cap-drop ALL --read-only --security-opt no-new-privileges --user 65534:65534 \
    --env "SUPERVISOR_TOKEN=$core_token" --env "LAB_APP_TOKEN=$app_token" \
    --env "LAB_ROUTE_TOKEN=$route_token" --env PYTHONPATH=/store --env PYTHONUNBUFFERED=1 \
    --mount "type=bind,source=$store/supervisor.py,target=/store/supervisor.py,readonly" \
    --mount "type=bind,source=$store/fixtures,target=/store/fixtures,readonly" \
    --mount "type=bind,source=$PWD/native_fixture.py,target=/native_fixture.py,readonly" \
    "$ha" -B /native_fixture.py >/dev/null
"${desktop[@]}" network connect --alias supervisor "$app_net" "$gateway"
gateway_ip=$("${desktop[@]}" inspect --format "{{(index .NetworkSettings.Networks \"$app_net\").IPAddress}}" "$gateway")

for ((attempt=0; attempt<30; attempt++)); do
    if "${desktop[@]}" exec "$gateway" curl -fsS --max-time 2 \
        --header "Authorization: Bearer $app_token" \
        http://127.0.0.1:8080/addons/self/options/config >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
if [[ $attempt == 30 ]]; then
    printf 'Gateway did not become ready\n' >&2
    exit 1
fi

"${desktop[@]}" run --detach --name "$backend" --label io.hassfleet.ingress-probe \
    --network "$app_net" --network-alias file-editor --tmpfs /homeassistant:rw \
    --env "SUPERVISOR_TOKEN=$app_token" --env SUPERVISOR_API=http://supervisor:8080 \
    --env "HC_ALLOWED_NETWORKS=127.0.0.1,${gateway_ip}/32" "$app" >/dev/null
ready=
for ((attempt=0; attempt<30; attempt++)); do
    if "${desktop[@]}" exec "$backend" curl -fsS --max-time 2 \
        http://127.0.0.1:8099/api/netstat >/dev/null 2>&1; then
        ready=yes
        break
    fi
    sleep 1
done
if [[ $ready != yes ]]; then
    printf 'File editor did not become ready\n' >&2
    exit 1
fi

"${desktop[@]}" run --detach --name "$core" --label io.hassfleet.ingress-probe \
    --network "$core_net" --mount "type=volume,source=$config,target=/config" \
    --env SUPERVISOR=supervisor:8080 --env "SUPERVISOR_TOKEN=$core_token" "$ha" >/dev/null
"${desktop[@]}" exec -i --env "LAB_ROUTE_TOKEN=$route_token" "$core" \
    python -B - < assert_native.py
