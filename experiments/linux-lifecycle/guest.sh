#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 7 ]] || [[ ! "$3" =~ ^[0-9a-f]{8}$ ]]; then
    printf '%s\n' 'Usage: guest.sh ACTION manager|worker RUN_ID THIS_HOST THIS_IP PEER_HOST PEER_IP [CHECK]' >&2
    exit 2
fi
action=$1
role=$2
run_id=$3
local_host=$4
local_ip=$5
peer_host=$6
peer_ip=$7
shift 7

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

[[ "$(uname -s)" == Linux && "$(hostname -s)" == "$local_host" ]] ||
    fail 'Lab guest name or operating system does not match'
[[ "$local_host" != "$peer_host" && "$local_ip" != "$peer_ip" ]] ||
    fail 'Distinct lab guest identities required'
for value in "$local_ip" "$peer_ip"; do
    [[ "$value" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || fail 'IPv4 lab addresses required'
done
ip -o -4 addr show scope global |
    awk -v address="$local_ip" '{for (i=1;i<=NF;i++) if ($i=="inet") {split($(i+1), ip, "/"); if (ip[1]==address) found=1}} END {exit !found}' ||
    fail 'Lab guest does not own the assigned IPv4 address'
unset DOCKER_CONTEXT DOCKER_HOST DOCKER_CERT_PATH DOCKER_TLS_VERIFY
engine=(docker --host unix:///var/run/docker.sock)
case "$role" in
    manager)
        [[ "$("${engine[@]}" info --format '{{.Swarm.LocalNodeState}} {{.Swarm.ControlAvailable}} {{.OSType}}')" == 'active true linux' ]] ||
            fail 'Lab manager Engine is unavailable'
        [[ "$("${engine[@]}" node inspect "$local_host" --format '{{.ManagerStatus.Addr}}')" == "$local_ip:2377" ]] ||
            fail 'Lab manager advertises a different address'
        [[ "$("${engine[@]}" node inspect "$peer_host" --format '{{.Status.Addr}}')" == "$peer_ip" ]] ||
            fail 'Lab worker joined from a different address'
        expected=$(printf '%s\n' "$local_host" "$peer_host" | sort)
        [[ "$("${engine[@]}" node ls --format '{{.Hostname}}' | sort)" == "$expected" ]] ||
            fail 'Expected exactly the two signed-off disposable nodes'
        ;;
    worker)
        [[ "$("${engine[@]}" info --format '{{.Swarm.LocalNodeState}} {{.Swarm.ControlAvailable}} {{.OSType}}')" == 'active false linux' ]] ||
            fail 'Lab worker Engine is unavailable'
        [[ "$("${engine[@]}" info --format '{{range .Swarm.RemoteManagers}}{{println .Addr}}{{end}}')" == "$peer_ip:2377" ]] ||
            fail 'Lab worker is joined to a different manager'
        ;;
    *)
        fail 'Unknown lab role'
        ;;
esac
if [[ "$action" == preflight ]]; then
    printf 'PASS %s %s %s on the signed-off two-guest Swarm\n' "$role" "$local_host" "$local_ip"
    exit
fi

here=$(cd -- "$(dirname -- "$0")" && pwd)
prefix="hflc-$run_id"
state="/var/tmp/hassfleet-linux-lifecycle-$run_id"
label="org.hassfleet.linux-lifecycle=$run_id"
network="$prefix-overlay"
core="$prefix-core"
gateway="$prefix-gateway"
controller="$prefix-controller"
app_api="$prefix-app-api"
app='core-mosquitto'
ha=ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
mqtt=ghcr.io/home-assistant/app-mosquitto:7.1.3@sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1
python=docker.io/library/python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
umask 077

needs_manager() {
    [[ "$role" == manager ]] || fail 'This action requires the signed-off manager'
}

owns_scratch() {
    [[ -d "$state" && ! -L "$state" && -d /lab && ! -L /lab &&
        -f /lab/.hassfleet-lifecycle && "$(< /lab/.hassfleet-lifecycle)" == "$run_id" ]] ||
        fail 'This run does not own the scratch directories'
}

case "$action" in
    setup)
        needs_manager
        [[ ! -e "$state" && ! -L "$state" && ! -e /lab && ! -L /lab ]] ||
            fail 'The broker needs fresh scratch at /lab and its unique run directory'
        installed=$("${engine[@]}" service ls --format '{{.Name}}')
        if grep -qxF "$app" <<< "$installed"; then fail 'The dedicated lab service name is already in use'; fi
        if ss -H -lnt '( sport = :18123 or sport = :18082 )' | grep -q .; then
            fail 'One of the assigned lab ports is already in use'
        fi
        for image in "$ha" "$mqtt" "$python"; do "${engine[@]}" pull "$image" >/dev/null; done
        mkdir "$state" /lab
        printf '%s\n' "$run_id" > /lab/.hassfleet-lifecycle
        mkdir "$state/config" "$state/control" /lab/data /lab/options /lab/ssl /lab/share
        chgrp 65534 "$state/control"
        chmod 2770 "$state/control"

        openssl rand -hex 24 > "$state/owner-password"
        openssl rand -hex 24 > "$state/mqtt-password"
        core_token=$(openssl rand -hex 32)
        app_token=$(openssl rand -hex 24)
        sibling_token=$(openssl rand -hex 24)
        manifest="$here/../store/fixtures/mosquitto.yaml"
        [[ "$(sha256sum "$manifest" | cut -d' ' -f1)" == "$(< "$here/../swarm/manifest.sha256")" ]] ||
            fail 'Mosquitto manifest does not match the pin'
        "${engine[@]}" run --rm --network none --read-only --cap-drop ALL \
            --mount "type=bind,source=$manifest,target=/manifest.yaml,readonly" \
            --mount type=bind,source=/lab,target=/lab \
            --env "LAB_MQTT_PASSWORD=$(< "$state/mqtt-password")" --entrypoint python "$ha" -B -c '
import json
import os
from pathlib import Path
import yaml
os.umask(0o077)
manifest = yaml.safe_load(Path("/manifest.yaml").read_text())
Path("/lab/manifest.json").write_text(json.dumps(manifest))
options = manifest["options"]
options["logins"] = [{"username": "lab", "password": os.environ["LAB_MQTT_PASSWORD"]}]
options["log_dest"] = ["stdout"]
Path("/lab/options/options.json").write_text(json.dumps(options))
'
        openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=hassfleet-lab \
            -keyout /lab/ssl/privkey.pem -out /lab/ssl/fullchain.pem >/dev/null 2>&1
        cat > "$state/config/configuration.yaml" <<CONFIG
default_config:
http:
  server_port: 18123
  server_host: [127.0.0.1, $local_ip]
CONFIG
        network_id=$("${engine[@]}" network create --label "$label" --driver overlay --attachable "$network")
        "${engine[@]}" service create --detach --no-resolve-image --label "$label" --name "$app_api" \
            --network "name=$network,alias=supervisor" --constraint "node.hostname==$local_host" \
            --env "LAB_APP_TOKEN=$app_token" --env "LAB_SIBLING_TOKEN=$sibling_token" \
            --mount "type=bind,source=$here/../swarm/api_fixture.py,target=/probe.py,readonly" \
            --mount type=bind,source=/lab/options,target=/options,readonly \
            "$python" python -B /probe.py /options/options.json 0.0.0.0 80 >/dev/null

        "${engine[@]}" run -d --name "$controller" --label "$label" --network none \
            --read-only --cap-drop ALL --security-opt no-new-privileges --user 0:65534 \
            --mount type=bind,source=/var/run/docker.sock,target=/engine/docker.sock,readonly \
            --mount "type=bind,source=$state/control,target=/control" \
            --mount "type=bind,source=$here/../lifecycle/broker.py,target=/broker.py,readonly" \
            --mount type=bind,source=/lab,target=/lab \
            --env "LAB_NODE=$local_host" --env "LAB_NETWORK=$network_id" --env "LAB_APP_TOKEN=$app_token" \
            --entrypoint python "$ha" -B /broker.py >/dev/null

        "${engine[@]}" run -d --name "$gateway" --label "$label" --network host \
            --read-only --cap-drop ALL --security-opt no-new-privileges --user 65534:65534 \
            --mount "type=bind,source=$state/control,target=/control,readonly" \
            --mount "type=bind,source=$here/../store,target=/bootstrap,readonly" \
            --mount "type=bind,source=$here/../lifecycle/gateway.py,target=/adapter/gateway.py,readonly" \
            --env PYTHONPATH=/adapter:/bootstrap --env "SUPERVISOR_TOKEN=$core_token" \
            --entrypoint python "$ha" -B -c '
from aiohttp import web
from gateway import dispatch

app = web.Application(client_max_size=4096)
app.router.add_route("*", "/{tail:.*}", dispatch)
web.run_app(app, host="127.0.0.1", port=18082, access_log=None)
' >/dev/null
        for ((attempt=0; attempt<45; attempt++)); do
            if curl -fsS --max-time 2 --header "Authorization: Bearer $core_token" \
                http://127.0.0.1:18082/store >/dev/null 2>&1; then
                break
            fi
            sleep 1
        done
        [[ "$attempt" -lt 45 ]] || fail 'Core-facing private gateway did not become ready'
        "${engine[@]}" run -d --name "$core" --label "$label" --network host \
            --mount "type=bind,source=$state/config,target=/config" --env SUPERVISOR=127.0.0.1:18082 \
            --env "SUPERVISOR_TOKEN=$core_token" "$ha" >/dev/null
        [[ "$("${engine[@]}" inspect --format '{{.HostConfig.NetworkMode}}' "$core")" == host ]]
        printf 'PASS stock Core uses host networking and a Supervisor bound directly to loopback\n'
        ;;
    check)
        needs_manager
        owns_scratch
        case "${1:-}" in
            install)
                [[ "$("${engine[@]}" service inspect --format '{{.Spec.Mode.Replicated.Replicas}} {{.Spec.TaskTemplate.ContainerSpec.Image}}' "$app")" == "0 $mqtt" ]]
                printf 'PASS exact stock app image and stopped service observed by manager\n'
                ;;
            configure)
                grep -Eq '"require_certificate": true[,}]' /lab/options/options.json
                printf 'PASS native setting persisted in the runtime options file\n'
                ;;
            start)
                for ((attempt=0; attempt<20; attempt++)); do
                    task=$("${engine[@]}" ps -q --filter "label=com.docker.swarm.service.name=$app")
                    if [[ "$task" =~ ^[a-f0-9]{12}$ ]] &&
                        "${engine[@]}" exec "$task" grep -q '^require_certificate true$' /etc/mosquitto/mosquitto.conf 2>/dev/null; then
                        break
                    fi
                    sleep 1
                done
                [[ "$attempt" -lt 20 ]] || fail 'Stock task did not render the admitted TLS option'
                "${engine[@]}" service ps "$app" --format 'TASK {{.Node}} {{.DesiredState}} {{.CurrentState}}'
                printf 'PASS real stock app loaded the saved option\n'
                ;;
            stop)
                [[ "$("${engine[@]}" service inspect --format '{{.Spec.Mode.Replicated.Replicas}}' "$app")" == 0 ]]
                [[ -z "$("${engine[@]}" ps -q --filter "label=com.docker.swarm.service.name=$app")" ]]
                printf 'PASS the reachable owner has no running app task\n'
                ;;
            remove)
                installed=$("${engine[@]}" service ls --format '{{.Name}}')
                if grep -qxF "$app" <<< "$installed"; then fail 'The installed service remains'; fi
                printf 'PASS uninstall removed the actual managed service\n'
                ;;
            *)
                fail 'Unknown manager check'
                ;;
        esac
        ;;
    owner-password)
        needs_manager
        owns_scratch
        cat "$state/owner-password"
        ;;
    mqtt-password)
        needs_manager
        owns_scratch
        cat "$state/mqtt-password"
        ;;
    overlay-check)
        [[ "$role" == worker ]] || fail 'Overlay confirmation requires the signed-off worker'
        curl -fsS --max-time 3 --output /dev/null "http://$peer_ip:18123/" ||
            fail 'Worker cannot confirm Core is reachable on the signed-off LAN'
        printf 'PASS stock Core is reachable on its manager LAN address from the worker\n'
        if curl -sS --connect-timeout 2 --max-time 3 --output /dev/null "http://$peer_ip:18082/store" 2>/dev/null; then
            fail 'The Core-to-Supervisor listener is unexpectedly reachable from the LAN'
        fi
        printf 'PASS the manager LAN address exposes no Supervisor gateway
'
        read -r password
        [[ "$password" =~ ^[0-9a-f]{48}$ ]] || fail 'Expected one disposable MQTT password on stdin'
        "${engine[@]}" pull "$mqtt" >/dev/null
        "${engine[@]}" run --rm --network "$network" --entrypoint timeout "$mqtt" \
            8 mosquitto_pub -h "$app" -p 1883 -u lab -P "$password" -q 1 -r \
            -t hassfleet/linux-lifecycle -m "$prefix"
        value=$("${engine[@]}" run --rm --network "$network" --entrypoint timeout "$mqtt" \
            8 mosquitto_sub -h "$app" -p 1883 -u lab -P "$password" -q 1 -C 1 -W 4 \
            -t hassfleet/linux-lifecycle)
        [[ "$value" == "$prefix" ]]
        printf 'PASS signed-off worker exchanged authenticated MQTT traffic with the manager task\n'
        ;;
    cleanup)
        needs_manager
        owns_scratch
        services=$("${engine[@]}" service ls --format '{{.Name}}')
        if grep -qxF "$app" <<< "$services"; then
            [[ "$("${engine[@]}" service inspect --format '{{index .Spec.Labels "org.hassfleet.lifecycle"}}' "$app")" == mosquitto ]] ||
                fail 'The fixed service name belongs to another workload'
            "${engine[@]}" service rm "$app" >/dev/null
        fi
        if grep -qxF "$app_api" <<< "$services"; then
            "${engine[@]}" service rm "$app_api" >/dev/null
        fi
        for object in "$core" "$gateway" "$controller"; do
            if "${engine[@]}" container inspect "$object" >/dev/null 2>&1; then
                "${engine[@]}" rm -f "$object" >/dev/null
            fi
        done
        "${engine[@]}" network rm "$network" >/dev/null
        rm -rf -- "$state" /lab
        printf 'PASS removed the signed-off run resources\n'
        ;;
    *)
        fail 'Unknown lab action'
        ;;
esac
