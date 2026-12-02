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
ha=ghcr.io/home-assistant/home-assistant:2026.11.3@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
file_app=ghcr.io/home-assistant/app-configurator:6.3.1@sha256:95003ec498bf6060e9bfcbd1ad71da67051fdd2088e163abceae687419702f95
prefix="hassfleet-credentials-$(openssl rand -hex 6)"
label=io.hassfleet.credential-lifecycle
manager="$prefix-manager"
worker="$prefix-worker"
outer="$prefix-net"
core_token=$(openssl rand -hex 24)
file_token=$(openssl rand -hex 24)
replacement_token=$(openssl rand -hex 24)
echo_token=$(openssl rand -hex 24)
unknown_token=$(openssl rand -hex 24)
file_route=$(openssl rand -hex 16)
echo_route=$(openssl rand -hex 16)
options_url=http://supervisor:8080/addons/self/options/config

node() {
    local target=$1
    shift
    "${desktop[@]}" exec "$target" "$@"
}

docker_on() {
    local target=$1
    shift
    node "$target" docker --host unix:///var/run/docker.sock "$@"
}

manager_docker() {
    docker_on "$manager" "$@"
}

cleanup() {
    local status=$?
    if [[ $status != 0 ]]; then
        for service in supervisor file-editor echo-app core; do
            manager_docker service ps "$service" >&2 || true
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
    for ((attempt=0; attempt<70; attempt++)); do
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
    docker_on "$1" ps --quiet --filter "label=com.docker.swarm.service.name=$2"
}

publish_tokens() {
    local file_entry=null
    if [[ -n "$1" ]]; then file_entry="\"$1\""; fi
    printf '{"file":%s,"echo":"%s"}\n' "$file_entry" "$echo_token" |
        "${desktop[@]}" exec -i "$manager" sh -c '
            umask 077
            cat > /lab-authority/next.json
            mv -f /lab-authority/next.json /lab-authority/tokens.json'
}

gateway_peer() {
    manager_docker inspect --format "{{(index .NetworkSettings.Networks \"$1\").IPAddress}}" "$gateway"
}

gateway_status() {
    manager_docker exec "$gateway" curl -sS --max-time 3 -o /dev/null -w '%{http_code}' "$1" 2>/dev/null
}

current_app_status() {
    local task_id=$1 url=$2
    # shellcheck disable=SC2016
    docker_on "$worker" exec "$task_id" sh -c '
        curl -sS --max-time 3 -o /dev/null -w "%{http_code}" \
            --header "Authorization: Bearer $SUPERVISOR_TOKEN" "$1"' _ "$url"
}

file_probe_status() {
    docker_on "$worker" run --rm --network file-private --read-only --cap-drop ALL \
        --entrypoint curl "$file_app" -sS --max-time 3 -o /dev/null -w '%{http_code}' "$@" "$options_url"
}

printf 'LAB %s\n' "$prefix"
"${desktop[@]}" network create --label "$label" "$outer" >/dev/null
for target in "$manager" "$worker"; do
    "${desktop[@]}" run --detach --privileged --label "$label" \
        --name "$target" --hostname "$target" --network "$outer" --entrypoint dockerd "$engine" \
        --host=unix:///var/run/docker.sock --storage-driver=overlay2 >/dev/null
    wait_for docker_on "$target" info >/dev/null 2>&1
done
manager_ip=$(node_ip "$manager")
manager_docker swarm init --advertise-addr "$manager_ip" >/dev/null
join_token=$(manager_docker swarm join-token --quiet worker)
docker_on "$worker" swarm join --token "$join_token" --advertise-addr "$(node_ip "$worker")" "$manager_ip:2377" >/dev/null
unset join_token

manager_docker pull "$ha" >/dev/null &
manager_pull=$!
docker_on "$worker" pull "$ha" >/dev/null &
worker_ha_pull=$!
docker_on "$worker" pull "$file_app" >/dev/null &
worker_file_pull=$!

manager_docker network create --driver overlay --internal --subnet 10.71.0.0/24 control >/dev/null
manager_docker network create --driver overlay --internal --attachable --subnet 10.72.0.0/24 file-private >/dev/null
manager_docker network create --driver overlay --internal --subnet 10.73.0.0/24 echo-private >/dev/null
manager_docker volume create core-socket >/dev/null
node "$manager" mkdir -p /lab/previous /lab/store/fixtures /lab-authority
publish_tokens "$file_token"
for script in authority.py rotation_gateway.py assert_lifecycle.py; do
    "${desktop[@]}" cp "$script" "$manager:/lab/$script"
done
for script in gateway.py assert_ingress.py; do
    "${desktop[@]}" cp "../ingress-swarm/$script" "$manager:/lab/previous/$script"
done
"${desktop[@]}" cp ../store/supervisor.py "$manager:/lab/store/supervisor.py"
"${desktop[@]}" cp ../store/fixtures/mosquitto.yaml "$manager:/lab/store/fixtures/mosquitto.yaml"
"${desktop[@]}" exec -i "$manager" docker --host unix:///var/run/docker.sock config create echo-code - < ../ingress-swarm/echo_app.py >/dev/null

wait "$manager_pull"
manager_docker service create --detach --no-resolve-image --endpoint-mode dnsrr --name supervisor \
    --network control --network file-private --network echo-private --constraint "node.hostname==$manager" \
    --read-only --cap-drop ALL --mount type=volume,source=core-socket,target=/run/core,readonly \
    --mount type=bind,source=/lab,target=/lab,readonly \
    --mount type=bind,source=/lab-authority,target=/lab-authority,readonly \
    --entrypoint python --env PYTHONPATH=/lab/previous:/lab/store --env PYTHONUNBUFFERED=1 \
    --env "SUPERVISOR_TOKEN=$core_token" --env LAB_FILE_TOKEN=fixture-unused --env LAB_ECHO_TOKEN=fixture-unused \
    --env "LAB_FILE_ROUTE=$file_route" --env "LAB_ECHO_ROUTE=$echo_route" \
    "$ha" -B /lab/rotation_gateway.py >/dev/null
gateway_ready() {
    gateway=$(task "$manager" supervisor)
    [[ -n "$gateway" && "$(gateway_status http://127.0.0.1:8080/)" == 403 ]]
}
wait_for gateway_ready
file_peer=$(gateway_peer file-private)
echo_peer=$(gateway_peer echo-private)

wait "$worker_file_pull"
manager_docker service create --detach --no-resolve-image --endpoint-mode dnsrr --name file-editor \
    --network file-private --constraint "node.hostname==$worker" --mount type=tmpfs,target=/homeassistant \
    --env "HC_ALLOWED_NETWORKS=127.0.0.1,${file_peer}/32" \
    --env "SUPERVISOR_TOKEN=$file_token" --env SUPERVISOR_API=http://supervisor:8080 "$file_app" >/dev/null
file_ready() {
    file_task=$(task "$worker" file-editor)
    [[ "$file_task" =~ ^[0-9a-f]{12}$ && "$file_task" != "${old_task:-}" &&
        "$(gateway_status http://file-editor:8099/api/netstat)" == 200 ]]
}
wait_for file_ready
old_task=$file_task
[[ "$(current_app_status "$old_task" "$options_url")" == 200 ]]
[[ "$(file_probe_status)" == 401 ]]
[[ "$(file_probe_status --header "Authorization: Bearer $unknown_token")" == 403 ]]
[[ "$(file_probe_status --header "Authorization: Bearer $echo_token")" == 403 ]]
[[ "$(current_app_status "$old_task" http://supervisor:8080/supervisor/info)" == 403 ]]
printf '%s\n' 'PASS live File editor worker bearer reads own options; missing, unknown, cross-app and manager access denied'

publish_tokens "$replacement_token"
[[ "$(task "$worker" file-editor)" == "$old_task" ]]
[[ "$(current_app_status "$old_task" "$options_url")" == 403 ]]
printf '%s\n' 'PASS old bearer receives HTTP 403 from the same still-running File editor worker task after rotation'
manager_docker service update --detach --update-order stop-first \
    --env-add "SUPERVISOR_TOKEN=$replacement_token" file-editor >/dev/null
wait_for file_ready
[[ "$(current_app_status "$file_task" "$options_url")" == 200 ]]
[[ "$(file_probe_status --header "Authorization: Bearer $file_token")" == 403 ]]
printf '%s\n' 'PASS replacement task accepts only the current bearer while retired bearer remains denied'

wait "$worker_ha_pull"
manager_docker service create --detach --no-resolve-image --endpoint-mode dnsrr --name echo-app \
    --network echo-private --constraint "node.hostname==$worker" --read-only --cap-drop ALL --user 65534:65534 \
    --config source=echo-code,target=/echo_app.py --entrypoint python \
    --env "SUPERVISOR_TOKEN=$echo_token" --env "LAB_GATEWAY_IP=$echo_peer" "$ha" -B /echo_app.py >/dev/null
echo_ready() { [[ "$(gateway_status http://echo-app:8081/)" == 400 ]]; }
wait_for echo_ready

manager_docker service create --detach --no-resolve-image --endpoint-mode dnsrr --name core \
    --network control --constraint "node.hostname==$manager" \
    --mount type=volume,source=core-socket,target=/run/core \
    --mount type=bind,source=/lab,target=/lab,readonly \
    --env "SUPERVISOR_TOKEN=$core_token" --env SUPERVISOR=supervisor:8080 \
    --env SUPERVISOR_CORE_API_SOCKET=/run/core/supervisor.sock "$ha" >/dev/null
core_ready() {
    core_task=$(task "$manager" core)
    [[ -n "$core_task" ]] && manager_docker exec "$core_task" true 2>/dev/null
}
wait_for core_ready
manager_docker exec --env PYTHONPATH=/lab/previous \
    --env "LAB_FILE_ROUTE=$file_route" --env "LAB_ECHO_ROUTE=$echo_route" "$core_task" python -B /lab/assert_lifecycle.py

publish_tokens ""
[[ "$(task "$worker" file-editor)" == "$file_task" ]]
[[ "$(current_app_status "$file_task" "$options_url")" == 403 ]]
[[ "$(current_app_status "$(task "$worker" echo-app)" "$options_url")" == 200 ]]
printf '%s\n' 'PASS revocation denies the current running File editor task without affecting the sibling echo identity'
