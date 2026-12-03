#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 || "$1" != desktop-linux || ! "$2" =~ ^[0-9a-f]{8}$ ||
      ( $# == 3 && "$3" != --commission ) ]]; then
    printf 'Usage: bash run.sh desktop-linux RUN_ID [--commission]\n' >&2
    exit 2
fi

unset DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS_VERIFY DOCKER_CERT_PATH
endpoint="unix://$HOME/.docker/run/docker.sock"
[[ "$(docker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}')" == "$endpoint" ]]
outer() { docker --host "$endpoint" "$@"; }
engine_identity() { outer info --format '{{.OperatingSystem}}|{{.Swarm.LocalNodeState}}|{{.ID}}'; }
identity=$(engine_identity)
[[ "$identity" == 'Docker Desktop|inactive|'?* ]]
[[ "$(outer info --format '{{.OSType}}/{{.Architecture}}')" == 'linux/aarch64' ]]
here=$(cd "$(dirname "$0")" && pwd)
run_id=$2
mode=${3:-}
prefix="hassfleet-matter-$run_id"
manager="$prefix-manager"
worker="$prefix-worker"
lan="$prefix-lan"
pull_net="$prefix-pull"
state="$prefix-state"
commission="$prefix-commission"
label_key=org.hassfleet.matter-hub
label="$label_key=$run_id"
engine=docker.io/library/docker:29.0.4-dind@sha256:c9699f4fc7365e8daad3eb48ce3b62dc118b2a5267f7be7bcd3c4e4b2f1cfb4c
ha=ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
app=ghcr.io/riddix/home-assistant-matter-hub-addon@sha256:b274b3258cc9ba84def87751fce405830b94c1025e7c3b1672d011785a81ffca
node=docker.io/library/node:22.22.0-bookworm-slim@sha256:dd9d21971ec4395903fa6143c2b9267d048ae01ca6d3ea96f16cb30df6187d94

fail() { printf '%s\n' "$1" >&2; exit 1; }
nested() {
    local target=$1
    shift
    outer exec "$target" docker --host unix:///var/run/docker.sock "$@"
}

owned() {
    local kind=$1 object=$2 field=.Labels
    if [[ "$kind" == container ]]; then field=.Config.Labels; fi
    [[ "$(outer inspect --type "$kind" --format "{{index $field \"$label_key\"}}" "$object")" == "$run_id" ]]
}

remove_owned() {
    local kind=$1 object=$2
    if ! outer inspect --type "$kind" "$object" >/dev/null 2>&1; then return 0; fi
    owned "$kind" "$object" || return 1
    if [[ "$kind" == container ]]; then
        outer rm --force --volumes "$object" >/dev/null
    else
        outer "$kind" rm "$object" >/dev/null
    fi
}

cleanup() {
    local code=$? failed=0
    trap - EXIT
    [[ "$(engine_identity 2>/dev/null || true)" == "$identity" ]] ||
        fail 'Cleanup refused because the outer Engine identity changed'
    remove_owned container "$worker" || failed=1
    remove_owned container "$manager" || failed=1
    remove_owned volume "$commission" || failed=1
    remove_owned volume "$state" || failed=1
    remove_owned network "$pull_net" || failed=1
    remove_owned network "$lan" || failed=1
    if ((failed)); then fail 'At least one lab object was not removed'; fi
    printf '%s\n' 'PASS removed only run-owned engines, networks and scratch volumes'
    exit "$code"
}

for object in "$manager" "$worker"; do
    if outer container inspect "$object" >/dev/null 2>&1; then fail 'Lab container name already exists'; fi
done
for object in "$lan" "$pull_net"; do
    if outer network inspect "$object" >/dev/null 2>&1; then fail 'Lab network name already exists'; fi
done
for object in "$state" "$commission"; do
    if outer volume inspect "$object" >/dev/null 2>&1; then fail 'Lab volume name already exists'; fi
done
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_for() {
    local label=$1 attempts=$2 attempt
    shift 2
    for ((attempt=0; attempt<attempts; attempt++)); do
        if "$@"; then return 0; fi
        sleep 2
    done
    fail "Timed out at $label"
}

address() {
    local address_field=$2
    outer inspect --format "{{(index .NetworkSettings.Networks \"$lan\").$address_field}}" "$1"
}

task() {
    nested "$manager" ps --quiet --filter "label=com.docker.swarm.service.name=$1"
}

has_task() {
    [[ "$(task "$1")" =~ ^[a-f0-9]{12}$ ]]
}

fixture() {
    nested "$manager" exec "$(task core)" python -Bu /fixtures/run_fixture.py "$@"
}

outer network create --internal --ipv6 --subnet "fd4d:${run_id:0:4}:${run_id:4:4}::/64" \
    --label "$label" "$lan" >/dev/null
[[ "$(outer network inspect --format '{{.Internal}}/{{.EnableIPv6}}' "$lan")" == true/true ]]
outer network create --label "$label" "$pull_net" >/dev/null
for volume in "$state" "$commission"; do outer volume create --label "$label" "$volume" >/dev/null; done
for guest in "$manager" "$worker"; do
    mounts=(--mount "type=volume,source=$commission,target=/commission")
    if [[ "$guest" == "$manager" ]]; then
        mounts+=(--mount "type=volume,source=$state,target=/lab")
    fi
    outer run --detach --privileged --label "$label" --name "$guest" --hostname "$guest" \
        --network "$lan" "${mounts[@]}" --entrypoint dockerd "$engine" \
        --host=unix:///var/run/docker.sock --storage-driver=overlay2 --no-new-privileges=true >/dev/null
    outer network connect "$pull_net" "$guest"
    wait_for engine 30 nested "$guest" info >/dev/null 2>&1
done
manager_v4=$(address "$manager" IPAddress)
worker_v4=$(address "$worker" IPAddress)
manager_v6=$(address "$manager" GlobalIPv6Address)
worker_v6=$(address "$worker" GlobalIPv6Address)
[[ -n "$manager_v4" && -n "$worker_v4" && -n "$manager_v6" && -n "$worker_v6" && "$manager_v6" != "$worker_v6" ]]
printf 'LAB manager=%s worker=%s manager_ipv6=%s worker_ipv6=%s\n' "$manager" "$worker" "$manager_v6" "$worker_v6"
nested "$manager" swarm init --advertise-addr "$manager_v4" >/dev/null
join_token=$(nested "$manager" swarm join-token --quiet worker)
nested "$worker" swarm join --token "$join_token" --advertise-addr "$worker_v4" "$manager_v4:2377" >/dev/null
unset join_token
manager_id=$(nested "$manager" info --format '{{.Swarm.NodeID}}')
worker_id=$(nested "$worker" info --format '{{.Swarm.NodeID}}')
[[ -n "$manager_id" && -n "$worker_id" && "$manager_id" != "$worker_id" ]]
[[ "$(nested "$manager" node ls --format '{{.Hostname}}' | sort)" == "$(printf '%s\n' "$manager" "$worker" | sort)" ]]

nested "$manager" pull --platform linux/arm64 "$ha" >/dev/null &
ha_pull=$!
nested "$manager" pull --platform linux/arm64 "$app" >/dev/null &
app_pull=$!
if [[ "$mode" == --commission ]]; then nested "$worker" pull --platform linux/arm64 "$node" >/dev/null; fi
wait "$ha_pull"
wait "$app_pull"
for guest in "$manager" "$worker"; do
    outer network disconnect "$pull_net" "$guest"
    [[ "$(outer inspect --format '{{len .NetworkSettings.Networks}}' "$guest")" == 1 ]]
done
remove_owned network "$pull_net"
[[ "$(outer exec "$manager" ip -6 addr show dev eth0)" == *"$manager_v6"* ]]
[[ "$(outer exec "$worker" ip -6 addr show dev eth0)" == *"$worker_v6"* ]]
printf '%s\n' 'PASS both Linux Engine namespaces use only their private IPv6-capable LAN'

[[ "$(nested "$manager" image inspect --format '{{json .Config.Entrypoint}}/{{json .Config.Cmd}}' "$app")" == '["/init"]/["/docker-entrypoint.sh"]' ]]
wrapper_hash=$(nested "$manager" run --rm --network none --cap-drop ALL --entrypoint sha256sum "$app" /docker-entrypoint.sh)
[[ "$wrapper_hash" == '88f5bafb1a63d600a4b61948f82d6836eccb334a30d377203d90cd7df1c3c47a  /docker-entrypoint.sh' ]]
outer exec "$manager" sh -eu -c 'umask 077; mkdir /lab/core /lab/hub /lab/control /lab/fixtures'
outer cp "$here/run_core.yaml" "$manager:/lab/core/configuration.yaml"
for file in run_fixture.py run_supervisor.py; do outer cp "$here/$file" "$manager:/lab/fixtures/$file"; done
outer cp "$here/../ingress-swarm/assert_ingress.py" "$manager:/lab/fixtures/assert_ingress.py"
app_token=$(openssl rand -hex 32)
printf '%s\n' "$app_token" | outer exec -i "$manager" sh -eu -c 'umask 077; cat > /lab/control/app-token'

create() {
    local name=$1
    shift
    nested "$manager" service create --detach --no-resolve-image --label "$label" --name "$name" \
        --constraint "node.id==$manager_id" --network host --replicas 1 "$@" >/dev/null
}

create core --mount type=bind,source=/lab/core,target=/config \
    --mount type=bind,source=/lab/control,target=/lab/control \
    --mount type=bind,source=/lab/fixtures,target=/fixtures,readonly \
    --mount type=bind,source=/commission,target=/commission "$ha"
wait_for core-task 30 has_task core
fixture prepare eth0

create supervisor-fixture --cap-drop ALL --read-only --entrypoint python \
    --mount type=bind,source=/lab/control,target=/lab/control,readonly \
    --mount type=bind,source=/lab/fixtures/run_supervisor.py,target=/run_supervisor.py,readonly \
    "$ha" -B /run_supervisor.py
supervisor_ready() {
    nested "$manager" exec "$(task core)" curl -s --max-time 2 -o /dev/null -w '%{http_code}' \
        http://127.0.0.1:19124/addons/self/info | grep -qx 401
}
wait_for supervisor 30 supervisor_ready

create matter-hub --cap-drop ALL --stop-grace-period 30s \
    --mount type=bind,source=/lab/hub,target=/config \
    --env "SUPERVISOR_TOKEN=$app_token" --env SUPERVISOR_API=http://127.0.0.1:19124 "$app"
unset app_token
wait_for hub-task 30 has_task matter-hub

assert_hub() {
    local current=$1 limits mount name node_id
    limits=$(nested "$manager" inspect --format '{{.HostConfig.Privileged}} {{.HostConfig.NetworkMode}} {{json .HostConfig.CapAdd}} {{json .HostConfig.CapDrop}}' "$current")
    [[ "$limits" == 'false host null ["ALL"]' || "$limits" == 'false host null ["CAP_ALL"]' ]]
    mount=$(nested "$manager" inspect --format '{{range .Mounts}}{{println .Type .Source .Destination .RW}}{{end}}' "$current")
    [[ "$mount" == 'bind /lab/hub /config true' ]]
    [[ -z "$(nested "$manager" service inspect --format '{{range .Endpoint.Spec.Ports}}{{println .PublishedPort}}{{end}}' matter-hub)" ]]
    [[ "$(nested "$manager" service inspect --format '{{json .Spec.TaskTemplate.Placement.Constraints}}' matter-hub)" == "[\"node.id==$manager_id\"]" ]]
    nested "$manager" exec "$current" grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/1/status
    name=$(nested "$manager" inspect --format '{{index .Config.Labels "com.docker.swarm.service.name"}}' "$current")
    node_id=$(nested "$manager" inspect --format '{{index .Config.Labels "com.docker.swarm.node.id"}}' "$current")
    [[ "$name" == matter-hub && "$node_id" == "$manager_id" ]]
}

prior=$(task matter-hub)
assert_hub "$prior"
printf '%s\n' 'PASS stock Hub task uses the pinned node, host networking, sole /config bind, zero caps and no published ports'
fixture bridge
printf 'READY manager=%s worker=%s iface=eth0 hub_ipv6=%s worker_ipv6=%s\n' "$manager" "$worker" "$manager_v6" "$worker_v6"

if [[ "$mode" == --commission ]]; then
    restart_done=no
    for ((attempt=0; attempt<600; attempt++)); do
        if [[ "$restart_done" == no ]] &&
           [[ "$(outer exec "$worker" cat /commission/restart-request 2>/dev/null || true)" == "$run_id" ]]; then
            [[ "$(task matter-hub)" == "$prior" ]] || fail 'Original Matter task identity changed'
            nested "$manager" service scale --detach matter-hub=0 >/dev/null
            stopped() {
                [[ -z "$(task matter-hub)" && "$(nested "$manager" inspect --format '{{.State.Running}}' "$prior")" == false ]]
            }
            wait_for old-task-stopped 25 stopped
            printf '%s\n' 'PASS old Hub task confirmed stopped on reachable source before replacement'
            nested "$manager" service scale --detach matter-hub=1 >/dev/null
            wait_for replacement-task 30 has_task matter-hub
            replacement=$(task matter-hub)
            [[ "$replacement" != "$prior" ]]
            assert_hub "$replacement"
            restart_done=yes
            printf '%s\n' "$run_id" | outer exec -i "$worker" sh -c 'umask 077; cat >/commission/restart-done'
            printf '%s\n' 'PASS replacement task uses the same pinned node and existing /config'
        fi
        if [[ "$(outer exec "$worker" cat /commission/done 2>/dev/null || true)" == "$run_id" ]]; then
            [[ "$restart_done" == yes ]] || fail 'Commissioning never requested its replacement checkpoint'
            break
        fi
        sleep 2
    done
    [[ $attempt != 600 ]] || fail 'Timed out waiting for the commissioner'
fi
nested "$manager" service rm matter-hub >/dev/null
removed() {
    [[ -z "$(task matter-hub)" ]] &&
        ! nested "$manager" service inspect matter-hub >/dev/null 2>&1
}
wait_for hub-removal 25 removed
printf '%s\n' 'PASS removed Matter Hub service and waited for its task to exit'
