#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 7 || ! "$3" =~ ^[0-9a-f]{8}$ ]]; then
    printf '%s\n' 'Usage: guest.sh preflight|setup|worker-check|cleanup manager|worker RUN_ID THIS_HOST THIS_IP PEER_HOST PEER_IP' >&2
    exit 2
fi
action=$1 role=$2 run_id=$3
local_host=$4 local_ip=$5 peer_host=$6 peer_ip=$7

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

case "$action:$role" in
    preflight:manager|preflight:worker|setup:manager|worker-check:worker|cleanup:manager) ;;
    *) fail 'Action does not match the assigned lab role' ;;
esac
for name in "$local_host" "$peer_host"; do
    [[ "$name" =~ ^[[:alnum:]][[:alnum:]-]*$ ]] || fail 'Expected short lab guest names'
done
[[ "$(uname -s)" == Linux && "$(hostname -s)" == "$local_host" ]] ||
    fail 'Lab guest name or operating system does not match'
[[ "$local_host" != "$peer_host" && "$local_ip" != "$peer_ip" ]] ||
    fail 'Use distinct lab guest identities'
for ip_address in "$local_ip" "$peer_ip"; do
    [[ "$ip_address" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || fail 'Expected IPv4 lab addresses'
done
ip -o -4 addr show scope global |
    awk -v address="$local_ip" '{for (i=1;i<=NF;i++) if ($i=="inet") {split($(i+1), ip, "/"); if (ip[1]==address) found=1}} END {exit !found}' ||
    fail 'Lab guest does not own the assigned IPv4 address'

unset DOCKER_CONTEXT DOCKER_HOST DOCKER_CERT_PATH DOCKER_TLS_VERIFY
engine=(docker --host unix:///var/run/docker.sock)
version=$("${engine[@]}" version --format '{{.Server.Version}}')
[[ "$version" =~ ^([0-9]+)\. && "${BASH_REMATCH[1]}" -ge 28 ]] ||
    fail 'Docker Engine 28 or later is required for loopback port publishing'
engine_state=$("${engine[@]}" info --format '{{.Swarm.LocalNodeState}} {{.Swarm.ControlAvailable}} {{.OSType}}')
if [[ "$role" == manager ]]; then
    [[ "$engine_state" == 'active true linux' ]] || fail 'The assigned lab manager is unavailable'
    expected=$(printf '%s\n' "$local_host" "$peer_host" | sort)
    [[ "$("${engine[@]}" node ls --format '{{.Hostname}}' | sort)" == "$expected" ]] ||
        fail 'Expected exactly the two assigned disposable nodes'
    [[ "$("${engine[@]}" node inspect "$local_host" --format '{{.ManagerStatus.Addr}}')" == "$local_ip:2377" ]] ||
        fail 'Lab manager advertised address does not match'
    read -r worker_advertised worker_state <<< "$("${engine[@]}" node inspect "$peer_host" --format '{{.Status.Addr}} {{.Status.State}}')"
    [[ "$worker_advertised" == "$peer_ip" && ( "$action" == cleanup || "$worker_state" == ready ) ]] ||
        fail 'Lab worker address or readiness does not match'
else
    [[ "$engine_state" == 'active false linux' ]] || fail 'The assigned lab worker is unavailable'
    [[ "$("${engine[@]}" info --format '{{range .Swarm.RemoteManagers}}{{println .Addr}}{{end}}')" == "$peer_ip:2377" ]] ||
        fail 'Lab worker is joined to a different manager'
fi
if [[ "$action" == preflight ]]; then
    printf 'PASS %s %s %s on the assigned two-guest lab\n' "$role" "$local_host" "$local_ip"
    exit
fi

here=$(cd -- "$(dirname -- "$0")" && pwd)
prefix="hfin-$run_id"
label="org.hassfleet.linux-ingress=$run_id"
state="/var/tmp/hassfleet-linux-ingress-$run_id"
owner="$run_id $local_host $local_ip $peer_host $peer_ip"
control_net="$prefix-control"
file_net="$prefix-file"
echo_net="$prefix-echo"
core="$prefix-core"
gateway="$prefix-gateway"
file="$prefix-file-editor"
echo_service="$prefix-echo-app"
echo_config="$prefix-echo-code"
gateway_port=18083
ha=ghcr.io/home-assistant/home-assistant:2026.11.3@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
file_image=ghcr.io/home-assistant/app-configurator:6.3.1@sha256:95003ec498bf6060e9bfcbd1ad71da67051fdd2088e163abceae687419702f95

wait_for() {
    local attempt
    for ((attempt=0; attempt<90; attempt++)); do
        if "$@"; then return 0; fi
        sleep 2
    done
    printf 'Timed out waiting for %s\n' "$1" >&2
    return 1
}

list_labeled() {
    local kind=$1
    local -a flags=()
    if [[ "$kind" == container ]]; then flags=(--all); fi
    "${engine[@]}" "$kind" ls --quiet "${flags[@]}" --filter "label=$label"
}

remove_labeled() {
    local kind=$1 ids item status=0
    local -a flags=()
    if [[ "$kind" == container ]]; then flags=(--force); fi
    ids=$(list_labeled "$kind") || return
    while IFS= read -r item; do
        if [[ -n "$item" ]]; then
            "${engine[@]}" "$kind" rm "${flags[@]}" "$item" >/dev/null || status=1
        fi
    done <<< "$ids"
    return "$status"
}

no_labeled_objects() {
    local kind ids
    for kind in service container config network; do
        ids=$(list_labeled "$kind") || return 1
        [[ -z "$ids" ]] || return 1
    done
}

cleanup() {
    [[ -d "$state" && ! -L "$state" && -f "$state/.owner" && ! -L "$state/.owner" &&
        "$(< "$state/.owner")" == "$owner" ]] || fail 'This run does not own the scratch directory'
    remove_labeled service || return 1
    remove_labeled container || return 1
    wait_for remove_labeled config || return 1
    wait_for remove_labeled network || return 1
    wait_for no_labeled_objects || return 1
    rm -rf -- "$state" || return 1
    printf '%s\n' 'PASS removed the owned ingress lab objects and scratch'
}

gateway_status() {
    local address=$1
    shift
    "${engine[@]}" exec "$gateway" curl --noproxy '*' -sS --max-time 3 \
        --write-out '%{http_code}' --output /dev/null "$@" "$address" 2>/dev/null
}

file_status() {
    [[ "$(gateway_status http://file-editor:8099/api/netstat)" == "$1" ]]
}

gateway_peer() {
    "${engine[@]}" inspect --format "{{(index .NetworkSettings.Networks \"$1\").IPAddress}}" "$gateway"
}

case "$action" in
    setup)
        umask 077
        listeners=$(ss -H -lnt '( sport = :80 or sport = :18083 )')
        [[ -z "$listeners" ]] || fail 'One of the ingress lab ports (80, 18083) is already in use'
        mkdir -- "$state" || fail 'The lab needs fresh per-run scratch'
        printf '%s\n' "$owner" > "$state/.owner"
        trap 'status=$?; if [[ $status != 0 ]]; then cleanup || true; fi' EXIT
        trap 'exit 130' INT
        trap 'exit 143' TERM
        mkdir -- "$state/config" "$state/socket"
        cat > "$state/config/configuration.yaml" <<'CONFIG'
frontend:
http:
  server_host: [127.0.0.1]
  server_port: 80
CONFIG
        core_token=$(openssl rand -hex 24)
        file_token=$(openssl rand -hex 24)
        echo_token=$(openssl rand -hex 24)
        file_route=$(openssl rand -hex 16)
        echo_route=$(openssl rand -hex 16)
        if ! "${engine[@]}" image inspect "$ha" >/dev/null 2>&1; then
            "${engine[@]}" pull "$ha" >/dev/null
        fi
        "${engine[@]}" network create --label "$label" --driver bridge --subnet 10.71.0.0/24 \
            --opt com.docker.network.bridge.enable_ip_masquerade=false "$control_net" >/dev/null
        "${engine[@]}" network create --label "$label" --driver overlay --internal --attachable \
            --subnet 10.72.0.0/24 "$file_net" >/dev/null
        "${engine[@]}" network create --label "$label" --driver overlay --internal --attachable \
            --subnet 10.73.0.0/24 "$echo_net" >/dev/null
        "${engine[@]}" config create --label "$label" "$echo_config" "$here/../ingress-swarm/echo_app.py" >/dev/null

        "${engine[@]}" run --detach --name "$gateway" --label "$label" --network "$control_net" \
            --publish "127.0.0.1:$gateway_port:8080" --read-only --cap-drop ALL --security-opt no-new-privileges \
            --mount "type=bind,source=$state/socket,target=/run/core,readonly" \
            --mount "type=bind,source=$here/../store,target=/bootstrap,readonly" \
            --mount "type=bind,source=$here/../ingress-swarm/gateway.py,target=/gateway.py,readonly" \
            --entrypoint python --env PYTHONPATH=/bootstrap --env PYTHONUNBUFFERED=1 \
            --env "SUPERVISOR_TOKEN=$core_token" --env "LAB_FILE_TOKEN=$file_token" --env "LAB_ECHO_TOKEN=$echo_token" \
            --env "LAB_FILE_ROUTE=$file_route" --env "LAB_ECHO_ROUTE=$echo_route" "$ha" -B /gateway.py >/dev/null
        "${engine[@]}" network connect --alias supervisor "$file_net" "$gateway"
        "${engine[@]}" network connect --alias supervisor "$echo_net" "$gateway"
        [[ "$("${engine[@]}" port "$gateway" 8080/tcp)" == "127.0.0.1:$gateway_port" ]]
        gateway_ready() {
            curl --noproxy '*' -fsS --max-time 3 --header "Authorization: Bearer $core_token" \
                "http://127.0.0.1:$gateway_port/store" >/dev/null 2>&1
        }
        wait_for gateway_ready
        printf '%s\n' 'PASS manager polls the authenticated Supervisor through a loopback-only binding'

        file_peer=$(gateway_peer "$file_net")
        echo_peer=$(gateway_peer "$echo_net")
        "${engine[@]}" service create --detach --no-resolve-image --endpoint-mode dnsrr --label "$label" --name "$file" \
            --network "name=$file_net,alias=file-editor" --constraint "node.hostname==$peer_host" \
            --mount type=tmpfs,target=/homeassistant \
            --env "SUPERVISOR_TOKEN=$file_token" --env SUPERVISOR_API=http://supervisor:8080 "$file_image" >/dev/null
        wait_for file_status 420
        printf '%s\n' 'PASS worker File editor with stock ACL denies its cross-guest gateway'
        "${engine[@]}" service update --detach --env-add "HC_ALLOWED_NETWORKS=127.0.0.1,${file_peer}/32" "$file" >/dev/null
        wait_for file_status 200
        printf '%s\n' 'PASS exact gateway task address allows the cross-guest relay'

        app_options="http://$file_peer:8080/addons/self/options/config"
        [[ "$(gateway_status "$app_options" --header "Authorization: Bearer $file_token")" == 200 ]]
        [[ "$(gateway_status "$app_options" --header "Authorization: Bearer $echo_token")" == 403 ]]
        [[ "$(gateway_status "http://$file_peer:8080/supervisor/info" --header "Authorization: Bearer $file_token")" == 403 ]]
        printf '%s\n' 'PASS File editor listener denies sibling options and manager API'

        "${engine[@]}" service create --detach --no-resolve-image --endpoint-mode dnsrr --label "$label" --name "$echo_service" \
            --network "name=$echo_net,alias=echo-app" --constraint "node.hostname==$peer_host" \
            --cap-drop ALL --user 65534:65534 --read-only --config "source=$echo_config,target=/echo_app.py" \
            --entrypoint python --env "SUPERVISOR_TOKEN=$echo_token" --env "LAB_GATEWAY_IP=$echo_peer" "$ha" -B /echo_app.py >/dev/null
        echo_ready() { [[ "$(gateway_status http://echo-app:8081/)" == 400 ]]; }
        wait_for echo_ready
        printf '%s\n' 'PASS echo task starts on worker with its own app token'

        "${engine[@]}" service create --detach --no-resolve-image --label "$label" --name "$core" \
            --network host --constraint "node.hostname==$local_host" \
            --mount "type=bind,source=$state/config,target=/config" \
            --mount "type=bind,source=$state/socket,target=/run/core" \
            --env "SUPERVISOR=127.0.0.1:$gateway_port" --env "SUPERVISOR_TOKEN=$core_token" \
            --env SUPERVISOR_CORE_API_SOCKET=/run/core/supervisor.sock "$ha" >/dev/null
        core_ready() {
            core_task=$("${engine[@]}" ps --quiet --filter "label=com.docker.swarm.service.name=$core")
            [[ -n "$core_task" ]] && "${engine[@]}" exec "$core_task" true 2>/dev/null
        }
        wait_for core_ready
        [[ "$("${engine[@]}" inspect --format '{{.HostConfig.NetworkMode}}' "$core_task")" == host ]]
        "${engine[@]}" exec -i --env "LAB_FILE_ROUTE=$file_route" --env "LAB_ECHO_ROUTE=$echo_route" \
            "$core_task" python -B - < "$here/../ingress-swarm/assert_ingress.py"
        printf '%s\n' 'PASS manager runs the stock Core task in host mode, using bridge gateway and private reverse socket'
        ;;
    worker-check)
        # The inner Bash receives the verified address as its positional argument.
        # shellcheck disable=SC2016
        timeout 3 bash -c 'exec 3<>/dev/tcp/"$1"/2377' _ "$peer_ip" ||
            fail 'Worker could not reach the assigned manager on its Swarm port'
        if curl --noproxy '*' -sS --connect-timeout 2 --max-time 3 -o /dev/null "http://$peer_ip:$gateway_port/store" 2>/dev/null; then
            fail 'Supervisor port unexpectedly accepted a connection on the manager LAN address'
        fi
        [[ "$("${engine[@]}" run --rm --network "$file_net" --read-only --cap-drop ALL \
            --entrypoint curl "$file_image" --noproxy '*' -sS --max-time 3 -w '%{http_code}' -o /dev/null \
            http://file-editor:8099/)" == 420 ]]
        printf '%s\n' 'PASS worker did not reach the manager LAN gateway port; File editor denied a separate overlay peer'
        ;;
    cleanup)
        cleanup
        ;;
esac
