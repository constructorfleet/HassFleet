#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || "$1" != desktop-linux ]]; then
    printf 'Usage: bash run.sh desktop-linux\n' >&2
    exit 2
fi

docker --context desktop-linux context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' |
    grep -qxF "unix://$HOME/.docker/run/docker.sock"
docker --context desktop-linux info --format '{{.OperatingSystem}}' | grep -qxF 'Docker Desktop'
desktop=(docker --context desktop-linux)
here=$(cd "$(dirname "$0")" && pwd)
engine=docker.io/library/docker:29.0.4-dind@sha256:c9699f4fc7365e8daad3eb48ce3b62dc118b2a5267f7be7bcd3c4e4b2f1cfb4c
prefix="hassfleet-swarm-$(openssl rand -hex 6)"
manager="$prefix-manager"
worker="$prefix-worker"
outer_net="$prefix-net"
volume="$prefix-data"
app=core-mosquitto
overlay=hassfleet-lab
tmp=$(mktemp -d)
created_net=
created_volume=
created_manager=
created_worker=

cleanup() {
    local status=$?
    if [[ "$status" != 0 && -n "$created_manager" ]]; then
        nested "$manager" service ps --no-trunc "$app" >&2 2>/dev/null || true
        nested "$manager" service logs --tail 35 "$app" >&2 2>/dev/null || true
        "${desktop[@]}" logs --tail 10 "$manager" >&2 2>/dev/null || true
    fi
    if [[ -n "$created_worker" ]]; then "${desktop[@]}" rm -fv "$worker" >/dev/null || true; fi
    if [[ -n "$created_manager" ]]; then "${desktop[@]}" rm -fv "$manager" >/dev/null || true; fi
    if [[ -n "$created_volume" ]]; then "${desktop[@]}" volume rm "$volume" >/dev/null || true; fi
    if [[ -n "$created_net" ]]; then "${desktop[@]}" network rm "$outer_net" >/dev/null || true; fi
    rm -rf "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

nested() {
    local node=$1
    shift
    "${desktop[@]}" exec "$node" docker --host unix:///var/run/docker.sock "$@"
}

wait_for() {
    for ((attempt=0; attempt<60; attempt++)); do
        if "$@"; then return 0; fi
        sleep 2
    done
    printf 'Timed out waiting for %s\n' "$1" >&2
    return 1
}

printf 'LAB %s\n' "$prefix"
"${desktop[@]}" network create --label io.hassfleet.phase0 "$outer_net" >/dev/null
created_net=yes
"${desktop[@]}" volume create --label io.hassfleet.phase0 "$volume" >/dev/null
created_volume=yes
for node in "$manager" "$worker"; do
    "${desktop[@]}" run --detach --privileged --label io.hassfleet.phase0 \
        --name "$node" --hostname "$node" --network "$outer_net" \
        --mount "type=volume,source=$volume,target=/lab" \
        --entrypoint dockerd "$engine" --host=unix:///var/run/docker.sock --storage-driver=vfs >/dev/null
    if [[ "$node" == "$manager" ]]; then created_manager=yes; else created_worker=yes; fi
    wait_for nested "$node" info >/dev/null 2>&1
done
manager_ip=$("${desktop[@]}" inspect --format "{{(index .NetworkSettings.Networks \"$outer_net\").IPAddress}}" "$manager")
worker_ip=$("${desktop[@]}" inspect --format "{{(index .NetworkSettings.Networks \"$outer_net\").IPAddress}}" "$worker")
nested "$manager" swarm init --advertise-addr "$manager_ip" >/dev/null
join_token=$(nested "$manager" swarm join-token --quiet worker)
nested "$worker" swarm join --token "$join_token" --advertise-addr "$worker_ip" "$manager_ip:2377" >/dev/null
unset join_token
nested "$manager" node ls --format '{{.Hostname}} {{.Status}} {{.Availability}}'
nested "$manager" network create --driver overlay --attachable "$overlay" >/dev/null

# The stock app manifest supplies the slug, image version, defaults, mappings and MQTT port.
manifest=https://raw.githubusercontent.com/home-assistant/apps/936fa57334ea784dc2aa75a0c02ac5a3e2136915/mosquitto/config.yaml
curl --fail --silent --show-error --location "$manifest" --output "$tmp/config.yaml"
actual_hash=$(shasum -a 256 "$tmp/config.yaml" | cut -d' ' -f1)
[[ "$actual_hash" == "$(cat "$here/manifest.sha256")" ]]
image=$(ruby -r yaml -e 'm=YAML.safe_load(File.read(ARGV.fetch(0))); puts "#{m.fetch("image")}:#{m.fetch("version")}"' "$tmp/config.yaml")
[[ "$image" == ghcr.io/home-assistant/app-mosquitto:7.1.3 ]]
image="$image@sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1"
ruby -r yaml -r json -e '
  m = YAML.safe_load(File.read(ARGV.fetch(0)))
  abort "App fixture changed" unless m.fetch("slug") == "mosquitto" &&
    m.fetch("map") == ["ssl", "share"] && m.fetch("ports").fetch("1883/tcp") == 1883
  options = m.fetch("options")
  options["logins"] = [{"username" => "lab", "password" => "disposable-lab-mqtt"}]
  options["log_dest"] = ["stdout"]
  options["log_type"] = ["all"]
  puts JSON.pretty_generate(options)
' "$tmp/config.yaml" > "$tmp/options.json"
"${desktop[@]}" exec "$manager" mkdir -p /lab/data /lab/ssl /lab/share
"${desktop[@]}" cp "$tmp/options.json" "$manager:/lab/data/options.json"
for node in "$manager" "$worker"; do nested "$node" pull "$image" >/dev/null; done

# Stand-in only for the app-facing routes exercised by this stock binary.
api_image=docker.io/library/python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
app_token=$(openssl rand -hex 24)
sibling_token=$(openssl rand -hex 24)
"${desktop[@]}" cp "$here/api_fixture.py" "$manager:/lab/api_fixture.py"
nested "$manager" service create --detach --name supervisor --network "$overlay" \
    --constraint "node.hostname==$manager" \
    --env "LAB_APP_TOKEN=$app_token" --env "LAB_SIBLING_TOKEN=$sibling_token" \
    --mount type=bind,source=/lab/api_fixture.py,target=/probe.py,readonly \
    --mount type=bind,source=/lab/data/options.json,target=/options.json,readonly \
    "$api_image" python /probe.py /options.json 0.0.0.0 80 >/dev/null

api_status() {
    local expected=$1
    shift
    local code
    code=$(nested "$worker" run --rm --network "$overlay" --entrypoint curl "$image" \
        --silent --max-time 4 --output /dev/null --write-out '%{http_code}' "$@") &&
        [[ "$code" == "$expected" ]]
}
wait_for api_status 401 http://supervisor/addons/self/options/config
api_status 200 --header "Authorization: Bearer $app_token" http://supervisor/addons/self/options/config
api_status 403 --header "Authorization: Bearer $sibling_token" http://supervisor/addons/core-mosquitto/options
api_status 403 --header "Authorization: Bearer $app_token" http://supervisor/supervisor/info
printf '%s\n' 'PASS: app fixture denies absent credentials, cross-app options and manager access over overlay'

nested "$manager" service create --detach --no-resolve-image --replicas 0 --name "$app" \
    --network "$overlay" --hostname "$app" --env "SUPERVISOR_TOKEN=$app_token" \
    --constraint "node.hostname==$manager" \
    --stop-grace-period 30s --update-order stop-first --log-driver json-file \
    --mount type=bind,source=/lab/data,target=/data \
    --mount type=bind,source=/lab/ssl,target=/ssl,readonly \
    --mount type=bind,source=/lab/share,target=/share,readonly "$image" >/dev/null
printf '%s\n' 'PASS: stock manifest mapped to an installed, stopped Swarm service'

app_task_on() {
    nested "$1" ps --quiet --filter "label=com.docker.swarm.service.name=$app" | grep -q .
}
broker() {
    local client=$1
    shift
    nested "$manager" run --rm --network "$overlay" --entrypoint timeout "$image" \
        8 "$client" -h "$app" -p 1883 -u lab -P disposable-lab-mqtt "$@"
}
write_marker() {
    broker mosquitto_pub -q 1 -r -t hassfleet/phase0 -m "$prefix" >/dev/null 2>&1
}
read_marker() {
    local result
    result=$(broker mosquitto_sub -q 1 -C 1 -W 4 -t hassfleet/phase0 2>/dev/null) && [[ "$result" == "$prefix" ]]
}
no_source_task() {
    ! app_task_on "$manager"
}

nested "$manager" service scale --detach "$app=1" >/dev/null
wait_for app_task_on "$manager"
wait_for write_marker
wait_for read_marker
nested "$manager" service logs "$app" 2>&1 | grep -F 'Starting mosquitto MQTT broker' >/dev/null
printf '%s\n' 'PASS: configured local MQTT account, started broker, read retained message over overlay, retrieved logs'

nested "$manager" service scale --detach "$app=0" >/dev/null
wait_for no_source_task
[[ "$(nested "$manager" node inspect "$manager" --format '{{.Status.State}}')" == ready ]]
printf '%s\n' 'PASS: source task stopped and its daemon remained reachable'

nested "$manager" service update --detach --constraint-rm "node.hostname==$manager" \
    --constraint-add "node.hostname==$worker" --replicas 1 "$app" >/dev/null
wait_for app_task_on "$worker"
wait_for read_marker
nested "$manager" service ps "$app" --format '{{.Node}} {{.DesiredState}} {{.CurrentState}}'
printf '%s\n' 'PASS: retained message survived clean migration to worker over shared lab volume'

# Isolate the worker's Swarm traffic while leaving its daemon reachable via
# the lab's outer authority. Observe the old task while the manager marks it lost.
"${desktop[@]}" network disconnect "$outer_net" "$worker"
worker_is_lost() {
    [[ "$(nested "$manager" node inspect "$worker" --format '{{.Status.State}}')" == down ]]
}
wait_for worker_is_lost
app_task_on "$worker"
no_source_task
[[ "$(nested "$manager" service inspect --format '{{join .Spec.TaskTemplate.Placement.Constraints ","}}' "$app")" == "node.hostname==$worker" ]]
printf '%s\n' 'PASS: lost worker was still running its task; fixed placement held the successor'

# Verified shutdown of this disposable outer workload is the lab fence.
"${desktop[@]}" stop --timeout 20 "$worker" >/dev/null
[[ "$("${desktop[@]}" inspect --format '{{.State.Running}}' "$worker")" == false ]]
nested "$manager" service update --detach --constraint-rm "node.hostname==$worker" \
    --constraint-add "node.hostname==$manager" "$app" >/dev/null
wait_for app_task_on "$manager"
wait_for read_marker
printf '%s\n' 'PASS: operator confirmed old node shutdown before starting replacement'

nested "$manager" service rm "$app" >/dev/null
if nested "$manager" service inspect "$app" >/dev/null 2>&1; then
    printf 'App service still exists\n' >&2
    exit 1
fi
printf '%s\n' 'PASS: removed the Swarm service'
