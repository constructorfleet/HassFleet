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
engine=docker.io/library/docker:29.0.4-dind@sha256:c9699f4fc7365e8daad3eb48ce3b62dc118b2a5267f7be7bcd3c4e4b2f1cfb4c
file_app=ghcr.io/home-assistant/app-configurator:6.3.1@sha256:95003ec498bf6060e9bfcbd1ad71da67051fdd2088e163abceae687419702f95
ha=ghcr.io/home-assistant/home-assistant:2026.11.3@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
prefix="hassfleet-ingress-swarm-$(openssl rand -hex 6)"
manager="$prefix-manager"
worker="$prefix-worker"
outer="$prefix-net"
core_token=$(openssl rand -hex 24)
file_token=$(openssl rand -hex 24)
echo_token=$(openssl rand -hex 24)
file_route=$(openssl rand -hex 16)
echo_route=$(openssl rand -hex 16)

nested() {
    local node=$1
    shift
    "${desktop[@]}" exec "$node" docker --host unix:///var/run/docker.sock "$@"
}

nested_input() {
    local node=$1
    shift
    "${desktop[@]}" exec -i "$node" docker --host unix:///var/run/docker.sock "$@"
}

cleanup() {
    local status=$?
    if [[ $status != 0 ]]; then
        for service in supervisor file-editor echo-app core; do
            printf 'Inspecting lab error for %s\n' "$service" >&2
            nested "$manager" service ps "$service" >&2 || true
            nested "$manager" service logs --tail 12 "$service" 2>&1 |
                sed -e "s/$file_route/<file-route>/g" -e "s/$echo_route/<echo-route>/g" >&2 || true
        done
    fi
    "${desktop[@]}" rm -fv "$manager" "$worker" >/dev/null 2>&1 || true
    "${desktop[@]}" network rm "$outer" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_for() {
    local attempt
    for ((attempt=0; attempt<45; attempt++)); do
        if "$@"; then return 0; fi
        sleep 2
    done
    printf 'Timed out waiting for %s\n' "$1" >&2
    return 1
}

node_ip() {
    "${desktop[@]}" inspect --format "{{(index .NetworkSettings.Networks \"$outer\").IPAddress}}" "$1"
}

task() {
    nested "$1" ps --quiet --filter "label=com.docker.swarm.service.name=$2"
}

gateway_ip_on() {
    nested "$manager" inspect --format "{{(index .NetworkSettings.Networks \"$1\").IPAddress}}" "$gateway"
}

local_file_ready() {
    local file
    file=$(task "$worker" file-editor)
    [[ -n "$file" ]] && nested "$worker" exec "$file" curl -fsS --max-time 3 \
        http://127.0.0.1:8099/api/netstat >/dev/null 2>&1
}

gateway_http() {
    nested "$manager" exec "$gateway" curl --silent --max-time 3 \
        --write-out '%{http_code}' --output /dev/null "$@"
}

printf 'LAB %s\n' "$prefix"
"${desktop[@]}" network create --label io.hassfleet.ingress-swarm "$outer" >/dev/null
for node in "$manager" "$worker"; do
    "${desktop[@]}" run --detach --privileged --label io.hassfleet.ingress-swarm \
        --name "$node" --hostname "$node" --network "$outer" \
        --entrypoint dockerd "$engine" --host=unix:///var/run/docker.sock --storage-driver=overlay2 >/dev/null
    wait_for nested "$node" info >/dev/null 2>&1
done
manager_ip=$(node_ip "$manager")
nested "$manager" swarm init --advertise-addr "$manager_ip" >/dev/null
join_token=$(nested "$manager" swarm join-token --quiet worker)
nested "$worker" swarm join --token "$join_token" --advertise-addr "$(node_ip "$worker")" "$manager_ip:2377" >/dev/null
unset join_token

nested "$manager" pull "$ha" >/dev/null &
manager_pull=$!
nested "$worker" pull "$ha" >/dev/null &
worker_core_pull=$!
nested "$worker" pull "$file_app" >/dev/null &
worker_file_pull=$!

nested "$manager" network create --driver overlay --internal --subnet 10.71.0.0/24 control >/dev/null
nested "$manager" network create --driver overlay --internal --attachable --subnet 10.72.0.0/24 file-private >/dev/null
nested "$manager" network create --driver overlay --internal --subnet 10.73.0.0/24 echo-private >/dev/null
nested_input "$manager" config create catalog-bootstrap - < ../store/supervisor.py >/dev/null
nested_input "$manager" config create catalog-manifest - < ../store/fixtures/mosquitto.yaml >/dev/null
nested_input "$manager" config create gateway-code - < gateway.py >/dev/null
nested_input "$manager" config create echo-code - < echo_app.py >/dev/null
nested "$manager" volume create core-socket >/dev/null

wait "$manager_pull"
nested "$manager" service create --detach --no-resolve-image --endpoint-mode dnsrr --name supervisor \
    --network control --network file-private --network echo-private \
    --constraint "node.hostname==$manager" --cap-drop ALL --read-only \
    --mount type=volume,source=core-socket,target=/run/core,readonly \
    --config source=catalog-bootstrap,target=/lab/supervisor.py --config source=catalog-manifest,target=/lab/fixtures/mosquitto.yaml \
    --config source=gateway-code,target=/lab/gateway.py --entrypoint python \
    --env "SUPERVISOR_TOKEN=$core_token" --env "LAB_FILE_TOKEN=$file_token" --env "LAB_ECHO_TOKEN=$echo_token" \
    --env "LAB_FILE_ROUTE=$file_route" --env "LAB_ECHO_ROUTE=$echo_route" --env PYTHONUNBUFFERED=1 \
    "$ha" -B /lab/gateway.py >/dev/null

gateway_ready() {
    gateway=$(task "$manager" supervisor)
    [[ -n "$gateway" && "$(gateway_http http://127.0.0.1:8080/ 2>/dev/null)" == 403 ]]
}
wait_for gateway_ready
file_peer=$(gateway_ip_on file-private)
echo_peer=$(gateway_ip_on echo-private)

wait "$worker_file_pull"
nested "$manager" service create --detach --no-resolve-image --endpoint-mode dnsrr --name file-editor \
    --network file-private --constraint "node.hostname==$worker" \
    --mount type=tmpfs,target=/homeassistant \
    --env "SUPERVISOR_TOKEN=$file_token" --env SUPERVISOR_API=http://supervisor:8080 "$file_app" >/dev/null
wait_for local_file_ready
file_acl_status() {
    [[ "$(gateway_http http://file-editor:8099/api/netstat 2>/dev/null)" == "$1" ]]
}
wait_for file_acl_status 420
printf '%s\n' 'PASS stock File editor denies its cross-node relay with HTTP 420'

nested "$manager" service update --detach --env-add "HC_ALLOWED_NETWORKS=127.0.0.1,${file_peer}/32" file-editor >/dev/null
wait_for file_acl_status 200
[[ "$(nested "$worker" run --rm --network file-private --entrypoint curl "$file_app" \
    --silent --max-time 3 --write-out '%{http_code}' --output /dev/null http://file-editor:8099/)" == 420 ]]
printf '%s\n' 'PASS exact relay task IP admits the cross-node gateway; a separate overlay peer receives HTTP 420'

file_task=$(task "$worker" file-editor)
api_status() {
    local token=$1
    shift
    nested "$worker" exec "$file_task" curl --silent --max-time 3 --write-out '%{http_code}' --output /dev/null \
        --header "Authorization: Bearer $token" "$@"
}
[[ "$(api_status "$file_token" http://supervisor:8080/addons/self/options/config)" == 200 ]]
[[ "$(api_status "$echo_token" http://supervisor:8080/addons/self/options/config)" == 403 ]]
[[ "$(api_status "$file_token" http://supervisor:8080/supervisor/info)" == 403 ]]
printf '%s\n' 'PASS File editor token reads own options; sibling token and manager route are denied on its overlay'

wait "$worker_core_pull"
nested "$manager" service create --detach --no-resolve-image --endpoint-mode dnsrr --name echo-app \
    --network echo-private --constraint "node.hostname==$worker" --cap-drop ALL --user 65534:65534 --read-only \
    --config source=echo-code,target=/echo_app.py --entrypoint python \
    --env "SUPERVISOR_TOKEN=$echo_token" --env "LAB_GATEWAY_IP=$echo_peer" \
    "$ha" -B /echo_app.py >/dev/null
echo_ready() { [[ "$(gateway_http http://echo-app:8081/ 2>/dev/null)" == 400 ]]; }
wait_for echo_ready
printf '%s\n' 'PASS echo app starts with its own scoped token on its own overlay'

nested "$manager" service create --detach --no-resolve-image --endpoint-mode dnsrr --name core \
    --network control --constraint "node.hostname==$manager" \
    --mount type=volume,source=core-socket,target=/run/core \
    --env "SUPERVISOR_TOKEN=$core_token" --env SUPERVISOR=supervisor:8080 \
    --env SUPERVISOR_CORE_API_SOCKET=/run/core/supervisor.sock "$ha" >/dev/null
core_ready() {
    core=$(task "$manager" core)
    [[ -n "$core" ]] && nested "$manager" exec "$core" true 2>/dev/null
}
wait_for core_ready
nested_input "$manager" exec -i --env "LAB_FILE_ROUTE=$file_route" --env "LAB_ECHO_ROUTE=$echo_route" \
    "$core" python -B - < assert_ingress.py
