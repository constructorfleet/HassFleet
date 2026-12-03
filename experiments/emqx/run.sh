#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 || "$1" != desktop-linux || ( $# == 2 && "$2" != --websocket ) ]]; then
    printf 'Usage: bash run.sh desktop-linux [--websocket]\n' >&2
    exit 2
fi
desktop=(docker --context desktop-linux)
"${desktop[@]}" context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' |
    grep -qxF "unix://$HOME/.docker/run/docker.sock"
"${desktop[@]}" info --format '{{.Swarm.LocalNodeState}} {{.OSType}} {{.OperatingSystem}}' |
    grep -qxF 'inactive linux Docker Desktop'
cd "$(dirname "$0")"

source_revision=e0d0d4f3c65d0212347b093724d1b8a036f5578c
manifest_hash=53c5f250e4cbcec32731f2add256198578b32782de2b89ec09c1f9aab3f16003
engine=docker.io/library/docker:29.0.4-dind@sha256:c9699f4fc7365e8daad3eb48ce3b62dc118b2a5267f7be7bcd3c4e4b2f1cfb4c
image=ghcr.io/hassio-addons/emqx:0.10.1@sha256:de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d
python=docker.io/library/python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
run_id=$(openssl rand -hex 6)
prefix="hassfleet-emqx-mqtt-$run_id"
manager="$prefix-manager"
worker="$prefix-worker"
volume="$prefix-data"
outer_net="$prefix-net"
label="org.hassfleet.emqx-mqtt=$run_id"
label_key=org.hassfleet.emqx-mqtt
app=emqx
private=emqx-private
lan=emqx-synthetic-lan
api=supervisor
relay=mqtt-relay
websocket=${2:-}
paho_wheel=paho_mqtt-2.1.0-py3-none-any.whl
tmp=$(mktemp -d)
app_token=$(openssl rand -hex 24)
created_net=
created_volume=
created_manager=
created_worker=

nested() {
    local target=$1
    shift
    "${desktop[@]}" exec "$target" docker --host unix:///var/run/docker.sock "$@"
}

assert_outer() {
    local kind=$1 object=$2 format
    case "$kind" in
        container) format="{{index .Config.Labels \"$label_key\"}}" ;;
        network|volume) format="{{index .Labels \"$label_key\"}}" ;;
    esac
    [[ "$("${desktop[@]}" "$kind" inspect --format "$format" "$object")" == "$run_id" ]]
}

cleanup() {
    local status=$? error=0
    if [[ "$status" != 0 && -n "$created_manager" ]]; then
        nested "$manager" service ps "$app" >&2 || true
        nested "$manager" service logs --tail 25 "$app" >&2 || true
        nested "$manager" service logs --tail 12 "$api" >&2 || true
    fi
    if [[ -n "$created_worker" ]]; then
        { assert_outer container "$worker" && "${desktop[@]}" rm -fv "$worker" >/dev/null; } || error=1
    fi
    if [[ -n "$created_manager" ]]; then
        { assert_outer container "$manager" && "${desktop[@]}" rm -fv "$manager" >/dev/null; } || error=1
    fi
    if [[ -n "$created_volume" ]]; then
        { assert_outer volume "$volume" && "${desktop[@]}" volume rm "$volume" >/dev/null; } || error=1
    fi
    if [[ -n "$created_net" ]]; then
        { assert_outer network "$outer_net" && "${desktop[@]}" network rm "$outer_net" >/dev/null; } || error=1
    fi
    rm -rf -- "$tmp"
    if [[ "$error" != 0 ]]; then
        printf '%s\n' 'Scoped cleanup did not complete' >&2
        exit 1
    fi
    if [[ "$status" == 0 ]]; then printf '%s\n' 'PASS removed all run-owned outer containers, data volume and network'; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_for() {
    local attempt
    for ((attempt=0; attempt<105; attempt++)); do
        if "$@"; then return 0; fi
        sleep 2
    done
    printf 'Timed out waiting for %s\n' "$1" >&2
    return 1
}

node_ip() {
    "${desktop[@]}" inspect --format "{{(index .NetworkSettings.Networks \"$outer_net\").IPAddress}}" "$1"
}

assert_app() {
    assert_outer container "$manager"
    [[ "$(nested "$manager" info --format '{{.Swarm.Cluster.ID}} {{.Swarm.ControlAvailable}}')" == "$cluster true" ]]
    [[ "$(nested "$manager" service inspect --format "{{index .Spec.Labels \"$label_key\"}}" "$app")" == "$run_id" ]]
    [[ "$(nested "$manager" service inspect --format '{{.ID}}' "$app")" == "$service_id" ]]
}

task_id() {
    nested "$1" ps --quiet --filter "label=com.docker.swarm.service.name=$app"
}

broker_ready() {
    local task
    task=$(task_id "$1")
    [[ "$task" =~ ^[a-f0-9]{12}$ ]] &&
        nested "$1" exec "$task" curl -fsS --max-time 3 -o /dev/null http://127.0.0.1:18083/api/v5/status 2>/dev/null
}

probe() {
    local network=$1 mode=$2 host=$3
    nested "$manager" run --rm --label "$label" --network "$network" \
        --read-only --cap-drop ALL --security-opt no-new-privileges \
        --mount type=bind,source=/lab/fixtures/probe.py,target=/probe.py,readonly \
        --mount type=bind,source=/lab/control,target=/probe-secret,readonly \
        "$python" python -B /probe.py "$mode" "$host" "$prefix"
}

websocket_probe() {
    nested "$manager" run --rm --label "$label" --network "$lan" \
        --read-only --cap-drop ALL --security-opt no-new-privileges \
        --mount type=bind,source=/lab/fixtures,target=/fixtures,readonly \
        --mount type=bind,source=/lab/control,target=/probe-secret,readonly \
        --env "PYTHONPATH=/fixtures/$paho_wheel" \
        "$python" python -B /fixtures/websocket_probe.py "$1" "$relay" "$prefix"
}

dashboard_available() {
    nested "$manager" run --rm --label "$label" --network "$private" --cap-drop ALL --read-only \
        "$python" python -B -c '
import urllib.request
with urllib.request.urlopen("http://emqx:18083/api/v5/status", timeout=3) as response:
    assert response.status == 200' >/dev/null 2>&1
}

printf 'LAB %s\n' "$prefix"
curl -fsSL --max-time 15 "https://raw.githubusercontent.com/hassio-addons/app-emqx/$source_revision/emqx/config.yaml" > "$tmp/manifest.yaml"
[[ "$(shasum -a 256 "$tmp/manifest.yaml" | cut -d' ' -f1)" == "$manifest_hash" ]]
python3 emqx_profile.py > "$tmp/options.json" <<'OPTIONS'
{
  "env_vars": [
    {"name": "EMQX_RETAINER__BACKEND__STORAGE_TYPE", "value": "disc"},
    {"name": "EMQX_LISTENERS__TCP__DEFAULT__BIND", "value": "0.0.0.0:1883"},
    {"name": "EMQX_DASHBOARD__PASSWORD_LOGIN", "value": "both"}
  ]
}
OPTIONS
"${desktop[@]}" network create --label "$label" "$outer_net" >/dev/null
created_net=yes
"${desktop[@]}" volume create --label "$label" "$volume" >/dev/null
created_volume=yes
for target in "$manager" "$worker"; do
    "${desktop[@]}" run --detach --privileged --label "$label" \
        --name "$target" --hostname "$target" --network "$outer_net" \
        --mount "type=volume,source=$volume,target=/lab" --entrypoint dockerd "$engine" \
        --host=unix:///var/run/docker.sock --storage-driver=overlay2 --no-new-privileges=true >/dev/null
    if [[ "$target" == "$manager" ]]; then created_manager=yes; else created_worker=yes; fi
    wait_for nested "$target" info >/dev/null 2>&1
done
manager_ip=$(node_ip "$manager")
nested "$manager" swarm init --advertise-addr "$manager_ip" >/dev/null
join_token=$(nested "$manager" swarm join-token --quiet worker)
nested "$worker" swarm join --token "$join_token" --advertise-addr "$(node_ip "$worker")" "$manager_ip:2377" >/dev/null
unset join_token
cluster=$(nested "$manager" info --format '{{.Swarm.Cluster.ID}}')
manager_id=$(nested "$manager" info --format '{{.Swarm.NodeID}}')
worker_id=$(nested "$worker" info --format '{{.Swarm.NodeID}}')
[[ -n "$cluster" && -n "$manager_id" && -n "$worker_id" && "$manager_id" != "$worker_id" ]]

nested "$manager" pull "$image" >/dev/null &
manager_pull=$!
nested "$worker" pull "$image" >/dev/null &
worker_pull=$!
nested "$manager" pull "$python" >/dev/null &
python_pull=$!

nested "$manager" network create --label "$label" --driver overlay --internal --attachable "$private" >/dev/null
nested "$manager" network create --label "$label" --driver overlay --internal --attachable "$lan" >/dev/null
"${desktop[@]}" exec "$manager" sh -c 'mkdir -p /lab/data/emqx /lab/config /lab/ssl /lab/fixtures /lab/control
    chmod 700 /lab/control
    printf "%s" emqx@127.0.0.1 >/lab/data/emqx/node.name'
"${desktop[@]}" cp "$tmp/options.json" "$manager:/lab/data/options.json"
for file in probe.py app_api.py tcp_relay.py; do "${desktop[@]}" cp "$file" "$manager:/lab/fixtures/$file"; done
if [[ -n "$websocket" ]]; then
    paho_url=https://files.pythonhosted.org/packages/c4/cb/00451c3cf31790287768bb12c6bec834f5d292eaf3022afc88e14b8afc94
    curl -fsSL --max-time 15 "$paho_url/$paho_wheel" > "$tmp/$paho_wheel"
    [[ "$(shasum -a 256 "$tmp/$paho_wheel" | cut -d' ' -f1)" == 6db9ba9b34ed5bc6b6e3812718c7e06e2fd7444540df2455d2c51bd58808feee ]]
    "${desktop[@]}" cp "$tmp/$paho_wheel" "$manager:/lab/fixtures/$paho_wheel"
    "${desktop[@]}" cp websocket_probe.py "$manager:/lab/fixtures/websocket_probe.py"
fi

wait "$python_pull"
nested "$manager" run --rm --label "$label" --network none --cap-drop ALL --read-only \
    --mount type=bind,source=/lab/control,target=/private "$python" python -B -c '
import json, os, secrets
from pathlib import Path
os.umask(0o077)
Path("/private/credentials.json").write_text(json.dumps({
    "dashboard": "Qx!" + secrets.token_hex(16),
    "mqtt": secrets.token_urlsafe(24),
}))'
nested "$manager" service create --detach --no-resolve-image --label "$label" --name "$api" \
    --network "$private" --constraint "node.id==$manager_id" --cap-drop ALL --read-only \
    --env "LAB_APP_TOKEN=$app_token" \
    --mount type=bind,source=/lab/fixtures/app_api.py,target=/api.py,readonly \
    --mount type=bind,source=/lab/data/options.json,target=/options.json,readonly \
    "$python" python -B /api.py >/dev/null

fixture_ready() {
    nested "$manager" run --rm --label "$label" --network "$private" --cap-drop ALL --read-only \
        "$python" python -B -c '
import urllib.error, urllib.request
try:
    urllib.request.urlopen("http://supervisor:8080/info", timeout=2)
except urllib.error.HTTPError as err:
    if err.code == 401: exit(0)
exit(1)' >/dev/null 2>&1
}
wait_for fixture_ready

wait "$manager_pull"
[[ "$(nested "$manager" image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}} {{json .Config.Volumes}}' "$image")" == "$source_revision null" ]]
service_id=$(nested "$manager" service create --detach --no-resolve-image --label "$label" --name "$app" \
    --network "$private" --constraint "node.id==$manager_id" --replicas 1 --update-order stop-first --stop-grace-period 45s \
    --cap-drop ALL --cap-add CHOWN --cap-add SETUID --cap-add SETGID \
    --env "SUPERVISOR_TOKEN=$app_token" --env SUPERVISOR_API=http://supervisor:8080 \
    --mount type=bind,source=/lab/data,target=/data \
    --mount type=bind,source=/lab/config,target=/config \
    --mount type=bind,source=/lab/ssl,target=/ssl,readonly \
    --mount type=tmpfs,target=/var/lib/nginx,tmpfs-mode=0755,tmpfs-size=16777216 "$image")
assert_app
wait_for broker_ready "$manager"
old_task=$(task_id "$manager")
privilege=$(nested "$manager" inspect --format '{{.HostConfig.Privileged}} {{.HostConfig.NetworkMode}}' "$old_task")
[[ "$privilege" == false\ * && "$privilege" != *\ host ]] || { printf 'Unexpected task isolation: %s\n' "$privilege" >&2; exit 1; }
# Docker evaluates the dollar-prefixed variables within its Go template.
# shellcheck disable=SC2016
networks=$(nested "$manager" inspect --format '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}' "$old_task")
[[ "$networks" == "$private" ]] || { printf 'Unexpected task network: %s\n' "$networks" >&2; exit 1; }
[[ "$(nested "$manager" inspect --format '{{range .HostConfig.CapDrop}}{{println .}}{{end}}' "$old_task" | sed 's/^CAP_//')" == ALL ]] || { printf '%s\n' 'App task did not drop all default capabilities' >&2; exit 1; }
caps=$(nested "$manager" inspect --format '{{range .HostConfig.CapAdd}}{{println .}}{{end}}' "$old_task" | sed '/^$/d;s/^CAP_//' | sort)
[[ "$caps" == "$(printf '%s\n' CHOWN SETGID SETUID)" ]] || { printf 'App task capabilities differ from the profile\n%s\n' "$caps" >&2; exit 1; }
binds=$(nested "$manager" inspect --format '{{range .Mounts}}{{if eq .Type "bind"}}{{println .Destination .RW}}{{end}}{{end}}' "$old_task" | sed '/^$/d' | sort)
[[ "$binds" == "$(printf '%s\n' '/config true' '/data true' '/ssl false')" ]] || { printf 'App task has unexpected bind mounts\n%s\n' "$binds" >&2; exit 1; }
nested "$manager" exec "$old_task" grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/1/status || { printf '%s\n' 'NoNewPrivileges was not observed' >&2; exit 1; }
[[ -z "$(nested "$manager" service inspect --format '{{range .Endpoint.Spec.Ports}}{{println .PublishedPort}}{{end}}' "$app")" ]] || { printf '%s\n' 'App published an undeclared port' >&2; exit 1; }
printf '%s\n' 'PASS stock image starts on its private overlay with scoped mounts and no published ports'

wait_for dashboard_available
probe "$private" setup "$app"

nested "$manager" service create --detach --no-resolve-image --label "$label" --name "$relay" \
    --network "$private" --network "$lan" --constraint "node.id==$manager_id" --cap-drop ALL --read-only \
    --env "LAB_MQTT_WEBSOCKET=${websocket:+1}" \
    --mount type=bind,source=/lab/fixtures/tcp_relay.py,target=/relay.py,readonly \
    "$python" python -B /relay.py >/dev/null
[[ -z "$(nested "$manager" service inspect --format '{{range .Endpoint.Spec.Ports}}{{println .PublishedPort}}{{end}}' "$relay")" ]]
relay_ready() {
    nested "$manager" run --rm --label "$label" --network "$lan" --cap-drop ALL --read-only \
        "$python" python -B -c '
import socket
import sys
for port in (1883, 8083) if sys.argv[1] == "--websocket" else (1883,):
    socket.create_connection(("mqtt-relay", port), timeout=3).close()
' "$websocket" >/dev/null 2>&1
}
wait_for relay_ready
probe "$lan" read "$relay"
nested "$manager" run --rm --label "$label" --network "$lan" --cap-drop ALL --read-only \
    "$python" python -B -c '
import socket
try:
    socket.create_connection(("mqtt-relay", 18083), timeout=3)
except OSError:
    exit(0)
raise SystemExit("Unexpected dashboard access on synthetic LAN")'
printf '%s\n' 'PASS synthetic LAN uses its MQTT-only relay while dashboard remains private'
if [[ -n "$websocket" ]]; then websocket_probe setup; fi

cookie_hash=$("${desktop[@]}" exec "$manager" sha256sum /lab/data/emqx/node.cookie)
assert_app
nested "$manager" service scale --detach "$app=0" >/dev/null
source_stopped() {
    local active_tasks
    active_tasks=$(task_id "$manager") || return 1
    [[ -z "$active_tasks" && "$(nested "$manager" info --format '{{.Swarm.NodeID}}')" == "$manager_id" &&
        "$(nested "$manager" node inspect "$manager_id" --format '{{.Status.State}}')" == ready ]]
}
wait_for source_stopped
candidate_tasks=$(task_id "$worker")
[[ -z "$candidate_tasks" ]]
printf '%s\n' 'PASS source node stayed reachable and old broker task exited before handoff'

wait "$worker_pull"
assert_app
nested "$manager" service update --detach --constraint-rm "node.id==$manager_id" \
    --constraint-add "node.id==$worker_id" --replicas 1 "$app" >/dev/null
wait_for broker_ready "$worker"
wait_for dashboard_available
[[ -z "$(task_id "$manager")" && "$(task_id "$worker")" != "$old_task" ]]
[[ "$("${desktop[@]}" exec "$worker" sha256sum /lab/data/emqx/node.cookie)" == "$cookie_hash" ]]
[[ "$("${desktop[@]}" exec "$worker" cat /lab/data/emqx/node.name)" == emqx@127.0.0.1 ]]
probe "$private" verify "$app"
probe "$lan" read "$relay"
if [[ -n "$websocket" ]]; then websocket_probe verify; fi
printf '%s\n' 'PASS clean worker replacement retains EMQX identity, dashboard password, MQTT user and message'
