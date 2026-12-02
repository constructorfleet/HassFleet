#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || "$1" != desktop-linux ]]; then
    printf 'Usage: bash run.sh desktop-linux\n' >&2
    exit 2
fi
desktop=(docker --context desktop-linux)
"${desktop[@]}" context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' |
    grep -qxF "unix://$HOME/.docker/run/docker.sock"
"${desktop[@]}" info --format '{{.OperatingSystem}} {{.Architecture}}' |
    grep -qxF 'Docker Desktop aarch64'

here=$(cd -- "$(dirname -- "$0")" && pwd)
ha=ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
engine=docker.io/library/docker:29.0.4-dind@sha256:c9699f4fc7365e8daad3eb48ce3b62dc118b2a5267f7be7bcd3c4e4b2f1cfb4c
api=docker.io/library/python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
mqtt=ghcr.io/home-assistant/app-mosquitto:7.1.3@sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1
prefix="hassfleet-lifecycle-$(openssl rand -hex 4)"
label=org.hassfleet.lifecycle-run
manager="$prefix-manager"
worker="$prefix-worker"
core="$prefix-core"
gateway="$prefix-gateway"
controller="$prefix-controller"
outer="$prefix-nodes"
core_network="$prefix-core-net"
overlay=mosquitto-lab
service='core-mosquitto'
tmp=$(mktemp -d)
browser=(npx --yes --package @playwright/cli@0.1.25 playwright-cli "-s=$prefix")
core_token=$(openssl rand -hex 32)
app_token=$(openssl rand -hex 24)
sibling_token=$(openssl rand -hex 24)
mqtt_password=$(openssl rand -hex 24)
owner_password=$(openssl rand -hex 24)
started_browser=
containers=()
volumes=()
networks=()

nested() {
    local node=$1
    shift
    "${desktop[@]}" exec "$node" docker --host unix:///engine/docker.sock "$@"
}

cleanup() {
    local status=$?
    if [[ "$status" != 0 ]]; then
        if [[ -s "$tmp/playwright.txt" ]]; then
            sed "s/$owner_password/[lab credential]/g" "$tmp/playwright.txt" >&2
        fi
        "${desktop[@]}" logs --tail 55 "$gateway" >&2 2>/dev/null || true
        "${desktop[@]}" logs --tail 25 "$controller" >&2 2>/dev/null || true
        "${desktop[@]}" logs --tail 25 "$core" >&2 2>/dev/null || true
        nested "$manager" service ps --no-trunc "$service" >&2 2>/dev/null || true
    fi
    if [[ -n "$started_browser" ]]; then
        (cd "$tmp" && "${browser[@]}" close >/dev/null 2>&1) || true
    fi
    for container in "${containers[@]}"; do
        "${desktop[@]}" rm -fv "$container" >/dev/null || true
    done
    for volume in "${volumes[@]}"; do
        "${desktop[@]}" volume rm "$volume" >/dev/null || true
    done
    for network in "${networks[@]}"; do
        "${desktop[@]}" network rm "$network" >/dev/null || true
    done
    rm -rf "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_for() {
    for ((attempt=0; attempt<50; attempt++)); do
        if "$@"; then return 0; fi
        sleep 1
    done
    printf 'Timed out waiting for %s\n' "$1" >&2
    return 1
}

printf 'LAB %s\n' "$prefix"
for network in "$outer" "$core_network"; do
    "${desktop[@]}" network create --label "$label=$prefix" "$network" >/dev/null
    networks+=("$network")
done
for suffix in data control engine core; do
    volume="$prefix-$suffix"
    "${desktop[@]}" volume create --label "$label=$prefix" "$volume" >/dev/null
    volumes+=("$volume")
done
"${desktop[@]}" run -d --privileged --label "$label=$prefix" \
    --name "$manager" --hostname "$manager" --network "$outer" \
    --mount "type=volume,source=$prefix-data,target=/lab" \
    --mount "type=volume,source=$prefix-control,target=/control" \
    --mount "type=volume,source=$prefix-engine,target=/engine" \
    --entrypoint dockerd "$engine" --host=unix:///engine/docker.sock --storage-driver=vfs >/dev/null
containers+=("$manager")
"${desktop[@]}" run -d --privileged --label "$label=$prefix" \
    --name "$worker" --hostname "$worker" --network "$outer" --tmpfs /engine \
    --entrypoint dockerd "$engine" --host=unix:///engine/docker.sock --storage-driver=vfs >/dev/null
containers+=("$worker")
wait_for nested "$manager" info >/dev/null 2>&1
wait_for nested "$worker" info >/dev/null 2>&1
address() {
    "${desktop[@]}" inspect --format "{{(index .NetworkSettings.Networks \"$outer\").IPAddress}}" "$1"
}
manager_ip=$(address "$manager")
nested "$manager" swarm init --advertise-addr "$manager_ip" >/dev/null
join_token=$(nested "$manager" swarm join-token --quiet worker)
nested "$worker" swarm join --token "$join_token" --advertise-addr "$(address "$worker")" "$manager_ip:2377" >/dev/null
unset join_token
nested "$manager" node ls --format 'SWARM {{.Hostname}} {{.Status}}'
network_id=$(nested "$manager" network create --driver overlay --attachable "$overlay")

manifest="$here/../store/fixtures/mosquitto.yaml"
[[ "$(shasum -a 256 "$manifest" | cut -d' ' -f1)" == "$(cat "$here/../swarm/manifest.sha256")" ]]
ruby -r yaml -r json -e 'puts JSON.generate(YAML.safe_load(File.read(ARGV.fetch(0))))' "$manifest" > "$tmp/manifest.json"
LAB_MQTT_PASSWORD="$mqtt_password" ruby -r json -e '
    options = JSON.parse(File.read(ARGV.fetch(0))).fetch("options")
    options["logins"] = [{"username" => "lab", "password" => ENV.fetch("LAB_MQTT_PASSWORD")}]
    options["log_dest"] = ["stdout"]
    puts JSON.generate(options)
' "$tmp/manifest.json" > "$tmp/options.json"
"${desktop[@]}" exec "$manager" sh -c 'mkdir -p /lab/data /lab/options /lab/ssl /lab/share && chgrp 65534 /control && chmod 2770 /control'
"${desktop[@]}" cp "$tmp/manifest.json" "$manager:/lab/manifest.json"
"${desktop[@]}" cp "$tmp/options.json" "$manager:/lab/options/options.json"
# The pinned manifest's default TLS filenames enable its standard TLS listeners.
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=hassfleet-lab \
    -keyout "$tmp/privkey.pem" -out "$tmp/fullchain.pem" >/dev/null 2>&1
"${desktop[@]}" cp "$tmp/privkey.pem" "$manager:/lab/ssl/privkey.pem"
"${desktop[@]}" cp "$tmp/fullchain.pem" "$manager:/lab/ssl/fullchain.pem"
"${desktop[@]}" cp "$here/../swarm/api_fixture.py" "$manager:/lab/api_fixture.py"

nested "$manager" pull "$mqtt" >/dev/null
nested "$worker" pull "$mqtt" >/dev/null
nested "$manager" pull "$api" >/dev/null
nested "$manager" service create --detach --no-resolve-image --name supervisor \
    --network "$overlay" --constraint "node.hostname==$manager" \
    --env "LAB_APP_TOKEN=$app_token" --env "LAB_SIBLING_TOKEN=$sibling_token" \
    --mount type=bind,source=/lab/api_fixture.py,target=/probe.py,readonly \
    --mount type=bind,source=/lab/options,target=/broker-options,readonly \
    "$api" python -B /probe.py /broker-options/options.json 0.0.0.0 80 >/dev/null

"${desktop[@]}" run -d --pull never --label "$label=$prefix" --name "$controller" --network none \
    --read-only --cap-drop ALL --security-opt no-new-privileges --user 0:65534 \
    --mount "type=volume,source=$prefix-engine,target=/engine,readonly" \
    --mount "type=volume,source=$prefix-control,target=/control" \
    --mount "type=volume,source=$prefix-data,target=/lab" \
    --mount "type=bind,source=$here/broker.py,target=/broker.py,readonly" \
    --env "LAB_NODE=$manager" --env "LAB_NETWORK=$network_id" --env "LAB_APP_TOKEN=$app_token" \
    --entrypoint python "$ha" -B /broker.py >/dev/null
containers+=("$controller")

"${desktop[@]}" run -d --pull never --label "$label=$prefix" --name "$gateway" \
    --network "$core_network" --network-alias supervisor --read-only --cap-drop ALL \
    --security-opt no-new-privileges --user 65534:65534 \
    --mount "type=volume,source=$prefix-control,target=/control,readonly" \
    --mount "type=bind,source=$here/../store,target=/bootstrap,readonly" \
    --mount "type=bind,source=$here/gateway.py,target=/gateway.py,readonly" \
    --env PYTHONPATH=/bootstrap --env "SUPERVISOR_TOKEN=$core_token" \
    --entrypoint python "$ha" -B /gateway.py >/dev/null
containers+=("$gateway")
ready_gateway() {
    "${desktop[@]}" exec "$gateway" curl --silent --fail --max-time 2 \
        --header "Authorization: Bearer $core_token" http://127.0.0.1:8080/store >/dev/null
}
wait_for ready_gateway

"${desktop[@]}" run -d --pull never --label "$label=$prefix" --name "$core" \
    --network "$core_network" --publish 127.0.0.1::80 \
    --mount "type=volume,source=$prefix-core,target=/config" \
    --env "SUPERVISOR=supervisor:8080" --env "SUPERVISOR_TOKEN=$core_token" "$ha" >/dev/null
containers+=("$core")
port=$("${desktop[@]}" port "$core" 80/tcp | cut -d: -f2)
origin="http://127.0.0.1:$port"
wait_for curl --silent --fail --max-time 2 --output /dev/null "$origin/api/onboarding"
started_browser=yes
(cd "$tmp" && "${browser[@]}" open "$origin" > "$tmp/playwright.txt" 2>&1)

phase() {
    local stage=$1
    local script
    script=$(sed -e "s/__PHASE__/$stage/g" -e "s/__PASSWORD__/$owner_password/g" "$here/assert-browser.js")
    (cd "$tmp" && "${browser[@]}" run-code "$script" > "$tmp/playwright.txt" 2>&1)
    grep -Fq "\"phase\":\"$stage\",\"passed\":true" "$tmp/playwright.txt"
    printf 'BROWSER PASS %s\n' "$stage"
}

service_replicas() {
    nested "$manager" service inspect --format '{{.Spec.Mode.Replicated.Replicas}}' "$service"
}
mqtt_command() {
    local tool=$1
    shift
    nested "$worker" run --rm --network "$overlay" --entrypoint timeout "$mqtt" \
        8 "$tool" -h "$service" -p 1883 -u lab -P "$mqtt_password" "$@"
}
mqtt_write() {
    mqtt_command mosquitto_pub -q 1 -r -t hassfleet/lifecycle -m "$prefix" >/dev/null 2>&1
}

phase onboard
phase install
[[ "$(service_replicas)" == 0 ]]
printf 'SWARM PASS manifest-pinned installation created a stopped service\n'
phase configure
certificate_option_configured() {
    "${desktop[@]}" exec "$manager" cat /lab/options/options.json |
        ruby -r json -e 'exit(JSON.parse(STDIN.read).fetch("require_certificate") ? 0 : 1)'
}
wait_for certificate_option_configured
printf 'SWARM PASS the native configuration save changed the runtime options file\n'
phase start
[[ "$(service_replicas)" == 1 ]]
wait_for mqtt_write
[[ "$(mqtt_command mosquitto_sub -q 1 -C 1 -W 4 -t hassfleet/lifecycle)" == "$prefix" ]]
nested "$manager" service ps "$service" --format 'TASK {{.Node}} {{.DesiredState}} {{.CurrentState}}'
task=$(nested "$manager" ps --quiet --filter "label=com.docker.swarm.service.name=$service")
nested "$manager" exec "$task" grep -q '^require_certificate true$' /etc/mosquitto/mosquitto.conf
printf 'SWARM PASS stock app consumed the TLS setting and a different node exchanged MQTT data\n'
phase logs
phase stop
[[ "$(service_replicas)" == 0 ]]
[[ -z "$(nested "$manager" ps --quiet --filter "label=com.docker.swarm.service.name=$service")" ]]
printf 'SWARM PASS fixed-placement task is stopped on its reachable Engine\n'
phase remove
app_removed() {
    local installed
    installed=$(nested "$manager" service ls --format '{{.Name}}') &&
        ! grep -qxF "$service" <<< "$installed"
}
wait_for app_removed
printf 'SWARM PASS native uninstall removed the Swarm service\n'
phase catalog-reset
"${desktop[@]}" logs "$gateway" 2>&1 |
    grep -E '^(GET|POST) /addons/core_mosquitto/(install|options|start|logs|stop|uninstall)(/[^ ]+)? 200$'
