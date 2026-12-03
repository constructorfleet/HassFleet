#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || $1 != desktop-linux ]]; then
    printf 'Usage: bash ingress.sh desktop-linux\n' >&2
    exit 2
fi

unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH
endpoint="unix://$HOME/.docker/run/docker.sock"
[[ "$(docker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}')" == "$endpoint" ]]
desktop() { docker --host "$endpoint" "$@"; }
engine() { desktop info --format '{{.OperatingSystem}}|{{.Swarm.LocalNodeState}}|{{.ID}}'; }
identity=$(engine)
[[ "$identity" == 'Docker Desktop|inactive|'?* ]]
[[ "$(desktop info --format '{{.OSType}}/{{.Architecture}}')" == 'linux/aarch64' ]]

here=$(cd "$(dirname "$0")" && pwd)
base=$(cd "$here/.." && pwd)
prefix="hassfleet-emqx-ingress-$(openssl rand -hex 5)"
key=org.hassfleet.emqx-ingress
label="$key=$prefix"
control="$prefix-control"
private="$prefix-private"
config="$prefix-core-config"
socket="$prefix-core-socket"
data="$prefix-data"
gateway="$prefix-gateway"
backend="$prefix-app"
core="$prefix-core"
seed="$prefix-seed"
ha=ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
emqx=ghcr.io/hassio-addons/emqx@sha256:de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d

remove_owned() {
    local kind=$1 name=$2 actual field
    field=.Labels
    if [[ "$kind" == container ]]; then field=.Config.Labels; fi
    if ! actual=$(desktop inspect --type "$kind" --format "{{index $field \"$key\"}}" \
        "$name" 2>/dev/null); then
        return 0
    fi
    if [[ "$actual" != "$prefix" ]]; then
        printf 'Refusing to remove a %s with a different owner label\n' "$kind" >&2
        return 1
    fi
    if [[ "$kind" == container ]]; then
        desktop rm --force --volumes "$name" >/dev/null
    else
        desktop "$kind" rm "$name" >/dev/null
    fi
}

cleanup() {
    local status=$? failed=0 item
    trap - EXIT
    if [[ "$(engine 2>/dev/null || true)" != "$identity" ]]; then
        printf 'Cleanup refused because the Docker engine identity changed\n' >&2
        exit 1
    fi
    for item in "$seed" "$core" "$backend" "$gateway"; do
        remove_owned container "$item" || failed=1
    done
    for item in "$control" "$private"; do remove_owned network "$item" || failed=1; done
    for item in "$config" "$socket" "$data"; do remove_owned volume "$item" || failed=1; done
    if ((failed)); then exit 1; fi
    printf 'PASS owned containers, networks and volumes removed on unchanged Desktop engine\n'
    exit "$status"
}
trap cleanup EXIT

for image in "$ha" "$emqx"; do
    desktop image inspect "$image" >/dev/null 2>&1 || desktop pull --platform linux/arm64 "$image" >/dev/null
done
for net in "$control" "$private"; do
    desktop network create --internal --label "$label" "$net" >/dev/null
    [[ "$(desktop network inspect --format '{{.Internal}}' "$net")" == true ]]
done
for volume in "$config" "$socket" "$data"; do desktop volume create --label "$label" "$volume" >/dev/null; done
subnet=$(desktop network inspect --format '{{(index .IPAM.Config 0).Subnet}}' "$control")
app_subnet=$(desktop network inspect --format '{{(index .IPAM.Config 0).Subnet}}' "$private")
core_token=$(openssl rand -hex 24)
app_token=$(openssl rand -hex 24)
route=$(openssl rand -hex 24)

desktop run --rm --name "$seed" --label "$label" --network none --cap-drop ALL \
    --security-opt no-new-privileges --mount "type=volume,source=$data,target=/data" \
    --entrypoint sh "$ha" -eu -c '
        mkdir -p /data/emqx
        printf "%s\n" "emqx@127.0.0.1" > /data/emqx/node.name
    '

desktop run --detach --name "$gateway" --label "$label" --network "$control" \
    --network-alias supervisor --cap-drop ALL --security-opt no-new-privileges --read-only \
    --entrypoint python \
    --env "LAB_CONTROL_NET=$subnet" --env "LAB_BACKEND_NET=$app_subnet" \
    --env "LAB_APP_TOKEN=$app_token" --env "LAB_EMQX_ROUTE=$route" --env "SUPERVISOR_TOKEN=$core_token" \
    --mount "type=volume,source=$socket,target=/run/core,readonly" \
    --mount "type=bind,source=$base/store/supervisor.py,target=/lab/supervisor.py,readonly" \
    --mount "type=bind,source=$base/store/fixtures,target=/lab/fixtures,readonly" \
    --mount "type=bind,source=$here/ingress_gateway.py,target=/lab/ingress_gateway.py,readonly" \
    "$ha" -B /lab/ingress_gateway.py >/dev/null
desktop network connect --alias supervisor "$private" "$gateway"
for ((attempt=0; attempt<15; attempt++)); do
    if [[ "$(desktop exec "$gateway" curl --silent --max-time 2 --output /dev/null \
        --write-out '%{http_code}' http://127.0.0.1:8080/)" == 403 ]]; then
        break
    fi
    sleep 1
done
[[ $attempt != 15 ]]

desktop run --detach --name "$backend" --label "$label" --network "$private" \
    --network-alias emqx --security-opt no-new-privileges \
    --env SUPERVISOR_API=http://supervisor:8080 --env "SUPERVISOR_TOKEN=$app_token" \
    --mount "type=volume,source=$data,target=/data" --tmpfs /config --tmpfs /ssl \
    "$emqx" >/dev/null
backend_ip=$(desktop inspect --format "{{(index .NetworkSettings.Networks \"$private\").IPAddress}}" "$backend")
[[ -n "$backend_ip" && "$(desktop port "$backend")" == "" ]]
ready=no
for ((attempt=0; attempt<100; attempt++)); do
    [[ "$(desktop inspect --format '{{.State.Running}}' "$backend")" == true ]] || break
    if desktop exec "$gateway" curl --fail --silent --max-time 2 --output /dev/null \
        http://emqx:18083/api/v5/status; then
        ready=yes
        break
    fi
    sleep 1
done
if [[ "$ready" != yes ]]; then
    printf 'Pinned EMQX did not expose its dashboard on the private backend network\n' >&2
    desktop logs "$backend" 2>&1 | grep -E 'Something went wrong contacting the API|Failed to get addon config|Unknown log_level|failed to properly bring all the services up' >&2 || true
    exit 1
fi
printf 'PASS gateway reached the pinned stock ARM64 EMQX dashboard and verified no published app port\n'
# Expand the workload bearer only inside the app container.
# shellcheck disable=SC2016
desktop exec "$backend" sh -eu -c '
    api=http://supervisor:8080
    status() {
        curl --silent --max-time 3 --output /dev/null --write-out "%{http_code}" "$@"
    }
    test "$(status "$api/addons/self/options/config")" = 401
    test "$(status -H "Authorization: Bearer $SUPERVISOR_TOKEN" "$api/addons/self/options/config")" = 200
    test "$(status -H "Authorization: Bearer $SUPERVISOR_TOKEN" "$api/supervisor/info")" = 403
'
printf 'PASS workload bearer reads its own startup options and the relay denies management access\n'

desktop run --detach --name "$core" --label "$label" --network "$control" \
    --env SUPERVISOR=supervisor:8080 --env "SUPERVISOR_TOKEN=$core_token" \
    --env SUPERVISOR_CORE_API_SOCKET=/run/core/supervisor.sock \
    --mount "type=volume,source=$config,target=/config" \
    --mount "type=volume,source=$socket,target=/run/core" \
    --mount "type=bind,source=$here/ingress_assert.py,target=/lab/ingress_assert.py,readonly" \
    --mount "type=bind,source=$base/ingress-swarm/assert_ingress.py,target=/lab/assert_ingress.py,readonly" \
    "$ha" >/dev/null
desktop exec --env "LAB_EMQX_ROUTE=$route" --env "LAB_EMQX_IP=$backend_ip" "$core" \
    python -Bu /lab/ingress_assert.py
