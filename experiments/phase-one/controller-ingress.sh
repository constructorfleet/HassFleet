#!/usr/bin/env bash
# This file is sourced only by the guarded disposable Phase 1 runner.
# shellcheck disable=SC2154

stage_controller_ingress() {
    outer network create --internal --label "$label" "$core_net" >/dev/null
    outer volume create --label "$label" "$core_volume" >/dev/null
    outer volume create --label "$label" "$core_socket_volume" >/dev/null
    [[ "$(outer network inspect --format '{{.Scope}}|{{.Driver}}|{{.Internal}}' "$core_net")" \
        == 'local|bridge|true' ]]
    local subnet peers
    subnet=$(outer network inspect --format '{{(index .IPAM.Config 0).Subnet}}' "$core_net")
    peers=$(python3 -c 'import ipaddress,sys; net = ipaddress.IPv4Network(sys.argv[1]); print(net[2], net[3])' "$subnet")
    read -r controller_ip core_ip <<< "$peers"
    manager_ip=$(outer inspect --format "{{(index .NetworkSettings.Networks \"$outer_net\").IPAddress}}" "$manager")
    dashboard_address="http://$manager_ip:19083"
    outer run --rm --label "$label" --name "$setup" --network none \
        --mount "type=volume,source=$state_volume,target=/lab" \
        --mount "type=bind,source=$here,target=/probe,readonly" \
        "$python_image" python -B /probe/controller_ingress_stage.py /lab/config.json \
        "$controller_ip" "$core_ip" "$manager_ip"
}

controller_dashboard_ready() {
    outer exec "$controller" python -B -c 'import sys
from urllib.request import build_opener, ProxyHandler
with build_opener(ProxyHandler({})).open(sys.argv[1], timeout=2) as response:
    assert response.status == 200
' "$dashboard_address/api/v5/status"
}

check_ingress_core_peer() {
    outer exec "$controller" python -B -c 'import sys
from http.client import HTTPConnection
from pathlib import Path
token = Path("/lab/core-token").read_text().strip()
with_token = {"Authorization": "Bearer " + token}
connection = HTTPConnection(sys.argv[1], 19181, timeout=3)
try:
    connection.request("GET", "/ingress/panels", headers=with_token)
    assert connection.getresponse().status == 403
finally:
    connection.close()
print("PASS the Core bearer is denied from a different network peer")
' "$controller_ip"
}

check_dashboard_peer_isolation() {
    local peer_net="$prefix-mqtt-peers" broker_address task
    nested network create --driver overlay --internal --attachable \
        --label "$label" "$peer_net" >/dev/null
    [[ "$(nested service inspect --format '{{json .Spec.TaskTemplate.Networks}}' "$service" |
        python3 -c 'import json,sys; print(" ".join(n["Target"] for n in json.load(sys.stdin)))')" == "$overlay" ]]
    task=$(running_container)
    broker_address=$(nested inspect --format \
        "{{(index .NetworkSettings.Networks \"$prefix-apps\").IPAddress}}" "$task")
    nested run --rm --label "$label" --network "$peer_net" --cap-drop ALL --read-only \
        --user 65534:65534 --security-opt no-new-privileges "$python_image" python -B -c 'import socket, sys
from ipaddress import IPv4Address
address = str(IPv4Address(sys.argv[1]))
try:
    with socket.create_connection((address, 18083), timeout=2):
        raise AssertionError("An unrelated overlay reached the dashboard")
except OSError:
    print("PASS an unrelated Swarm overlay cannot connect to the EMQX dashboard port")
' "$broker_address"
}

start_ingress_core() {
    local image=ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
    local core_token
    outer image inspect "$image" >/dev/null 2>&1 || outer pull "$image" >/dev/null
    core_token=$(outer exec "$controller" cat /lab/core-token)
    SUPERVISOR_TOKEN="$core_token" outer run --detach --label "$label" --name "$core" \
        --network "$core_net" --ip "$core_ip" \
        --mount "type=volume,source=$core_volume,target=/config" \
        --mount "type=volume,source=$core_socket_volume,target=/run/core" \
        --mount "type=bind,source=$here/controller_ingress_assert.py,target=/lab/controller_ingress_assert.py,readonly" \
        --mount "type=bind,source=$here/dashboard_scram.py,target=/lab/dashboard_scram.py,readonly" \
        --mount "type=bind,source=$project/experiments/ingress-swarm/assert_ingress.py,target=/lab/assert_ingress.py,readonly" \
        --mount "type=bind,source=$project/experiments/emqx/ingress_assert.py,target=/lab/ingress_assert.py,readonly" \
        --env SUPERVISOR=supervisor:19181 --env SUPERVISOR_TOKEN \
        --env SUPERVISOR_CORE_API_SOCKET=/run/core/supervisor.sock "$image" >/dev/null
    [[ -z "$(outer port "$core")" ]]
    [[ "$(outer network inspect --format '{{len .Containers}}' "$core_net")" == 2 ]]
    outer exec --env "LAB_DIRECT_DASHBOARD=$dashboard_address/api/v5/status" \
        "$core" python -Bu /lab/controller_ingress_assert.py
}

verify_controller_ingress() {
    local name=$1 relay="$prefix-dashboard" relay_net="$prefix-dashboard-net"
    local relay_volume="$prefix-dashboard"
    nested network create --driver bridge --label "$label" "$relay_net" >/dev/null
    nested volume create --label "$label" "$relay_volume" >/dev/null
    emqx_stage_file "$relay_volume" relay.py < "$here/controller_ingress_relay.py"
    nested run --detach --name "$relay" --label "$label" --network "$relay_net" \
        --publish "$manager_ip:19083:18083" --cap-drop ALL --read-only --security-opt no-new-privileges \
        --mount "type=volume,source=$relay_volume,target=/lab,readonly" \
        "$python_image" python -B /lab/relay.py "$name" >/dev/null
    nested network connect "$overlay" "$relay"
    [[ "$(nested port "$relay" 18083/tcp)" == "$manager_ip:19083" ]]
    [[ -z "$(outer port "$manager")" && -z "$(outer port "$controller")" ]]
    wait_for controller_dashboard_ready
    check_ingress_core_peer
    check_dashboard_peer_isolation
    start_ingress_core
}
