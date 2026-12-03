#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 || "$1" != desktop-linux ||
      ( $# == 2 && "$2" != --bootstrap-only && "$2" != --browser &&
        "$2" != --emqx && "$2" != --emqx-ingress ) ]]; then
    printf 'Usage: bash run.sh desktop-linux [--bootstrap-only|--browser|--emqx|--emqx-ingress]\n' >&2
    exit 2
fi
emqx_browser=${HASSFLEET_LAB_BROWSER:-0}
if [[ "$emqx_browser" != 0 && ( "$emqx_browser" != 1 || "${2:-}" != --emqx-ingress ) ]]; then
    printf 'HASSFLEET_LAB_BROWSER=1 requires --emqx-ingress\n' >&2
    exit 2
fi

unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH
context_endpoint=$(docker --context desktop-linux context inspect desktop-linux \
    --format '{{.Endpoints.docker.Host}}')
local_endpoint="unix://$HOME/.docker/run/docker.sock"
if [[ "$context_endpoint" != "$local_endpoint" ]]; then
    printf 'Expected the local Docker Desktop Unix endpoint\n' >&2
    exit 1
fi

outer() { docker --host "$local_endpoint" "$@"; }
engine_identity() {
    outer info --format '{{.OperatingSystem}}|{{.Swarm.LocalNodeState}}|{{.ID}}'
}

identity=$(engine_identity)
if [[ "$identity" != 'Docker Desktop|inactive|'?* ]]; then
    printf 'Expected the local Docker Desktop engine outside Swarm mode\n' >&2
    exit 1
fi

if [[ "${2:-}" != --bootstrap-only ]]; then
    here=$(cd "$(dirname "$0")" && pwd)
    project=$(cd "$here/../.." && pwd)
    package="$project/hassfleet"
    if [[ ! -d "$package" ]]; then package="$project/src/hassfleet"; fi
    if [[ ! -f "$package/__main__.py" || ! -f "$project/uv.lock" ]]; then
        printf 'Run the smoke from a checkout with the integrated HassFleet CLI\n' >&2
        exit 2
    fi
    if [[ "$emqx_browser" == 1 ]]; then
        command -v npx >/dev/null
        [[ -f "$project/experiments/emqx/assert-dashboard-browser.js" ]]
    fi
fi

mode=${2:-}
prefix="hfp1-$(openssl rand -hex 6)"
label_key=org.hassfleet.phase-one
label="$label_key=$prefix"
manager="$prefix-manager"
controller="$prefix-controller"
setup="$prefix-setup"
anchor="$prefix-anchor"
core="$prefix-core"
core_net="$prefix-core-net"
core_volume="$prefix-core"
core_socket_volume="$prefix-core-socket"
browser_relay="$prefix-browser-relay"
browser_net="$prefix-browser-net"
controller_ip=
browser_dir=
browser_started=
browser_result=0
outer_net="$prefix-outer"
socket_volume="$prefix-socket"
state_volume="$prefix-state"
nested_endpoint=unix:///manager/docker.sock
dind=docker.io/library/docker:29.0.4-dind@sha256:c9699f4fc7365e8daad3eb48ce3b62dc118b2a5267f7be7bcd3c4e4b2f1cfb4c

remove_owned() {
    local kind=$1 name=$2 actual field
    if [[ "$kind" == container ]]; then
        field=.Config.Labels
    else
        if [[ "$emqx_browser" == 1 ]]; then
            remove_owned container "$browser_relay" || failed=1
            remove_owned network "$browser_net" || failed=1
        fi
        field=.Labels
    fi
    if ! actual=$(outer inspect --type "$kind" --format "{{index $field \"$label_key\"}}" \
        "$name" 2>/dev/null); then
        return
    fi
    if [[ "$actual" != "$prefix" ]]; then
        printf 'Cleanup left %s %s because its owner label differs\n' "$kind" "$name" >&2
        return 1
    fi
    if [[ "$kind" == container ]]; then
        outer rm --force --volumes "$name" >/dev/null
    else
        outer "$kind" rm "$name" >/dev/null
    fi
}

finish() {
    local status=$? failed=0
    trap - EXIT
    if [[ -n "$browser_dir" ]]; then
        if [[ -n "$browser_started" ]]; then
            (cd "$browser_dir" && "${browser[@]}" close >/dev/null 2>&1) || failed=1
        fi
        python3 -c 'import shutil, sys; shutil.rmtree(sys.argv[1])' "$browser_dir" || failed=1
    fi
    if [[ "$(engine_identity 2>/dev/null || true)" != "$identity" ]]; then
        printf 'Cleanup skipped because the Docker Desktop engine identity changed\n' >&2
        failed=1
    else
        if [[ "$mode" == --browser || "$mode" == --emqx-ingress ]]; then
            remove_owned container "$core" || failed=1
        fi
        remove_owned container "$controller" || failed=1
        remove_owned container "$setup" || failed=1
        if [[ "$mode" == --browser || "$mode" == --emqx-ingress ]]; then
            if [[ "$mode" == --browser ]]; then
                remove_owned container "$anchor" || failed=1
            fi
            remove_owned volume "$core_volume" || failed=1
            remove_owned network "$core_net" || failed=1
        fi
        if [[ "$mode" == --emqx-ingress ]]; then
            remove_owned volume "$core_socket_volume" || failed=1
        fi
        remove_owned container "$manager" || failed=1
        remove_owned volume "$state_volume" || failed=1
        remove_owned volume "$socket_volume" || failed=1
        remove_owned network "$outer_net" || failed=1
    fi
    if (( status == 0 && failed != 0 )); then status=1; fi
    exit "$status"
}

nested() {
    outer exec "$manager" docker --host "$nested_endpoint" "$@"
}

trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
outer network create --label "$label" "$outer_net" >/dev/null
outer volume create --label "$label" "$socket_volume" >/dev/null
outer run --detach --label "$label" --name "$manager" --privileged \
    --network "$outer_net" --mount "type=volume,source=$socket_volume,target=/manager" \
    "$dind" dockerd --host "$nested_endpoint" >/dev/null

for ((attempt=0; attempt<30; attempt++)); do
    if nested info --format '{{.Swarm.LocalNodeState}}' >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
[[ "$attempt" -lt 30 ]]
[[ "$(nested info --format '{{.Swarm.LocalNodeState}}')" == inactive ]]
nested swarm init --advertise-addr eth0 >/dev/null
[[ "$(nested info --format '{{.Swarm.ControlAvailable}}')" == true ]]
[[ "$(nested node ls --quiet | wc -l | tr -d ' ')" == 1 ]]
[[ "$(engine_identity)" == "$identity" ]]
printf 'PASS isolated single-node Docker Swarm over its private Unix socket\n'

if [[ "${2:-}" == --bootstrap-only ]]; then exit 0; fi

python_image=docker.io/library/python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
cluster_id=$(nested info --format '{{.Swarm.Cluster.ID}}')
node_id=$(nested info --format '{{.Swarm.NodeID}}')
case "$(nested info --format '{{.Architecture}}')" in
    aarch64|arm64) architecture=aarch64 ;;
    x86_64|amd64) architecture=amd64 ;;
    *) printf 'Unsupported test platform\n' >&2; exit 2 ;;
esac
overlay=$(nested network create --driver overlay --internal --attachable \
    --label "$label" "$prefix-apps")
[[ "$(nested network inspect --format '{{.Scope}}|{{.Driver}}|{{.Internal}}' "$overlay")" \
    == 'swarm|overlay|true' ]]
if [[ "$mode" == --emqx || "$mode" == --emqx-ingress ]]; then
    # shellcheck source=experiments/phase-one/emqx-lab.sh
    source "$here/emqx-lab.sh"
    images=$emqx_image
else
    images=$(python3 "$here/checks.py" images)
fi
while IFS= read -r image; do
    nested pull "$image" >/dev/null
done <<< "$images"
nested pull "$python_image" >/dev/null
outer volume create --label "$label" "$state_volume" >/dev/null
uv --directory "$project" export --frozen --no-dev --no-emit-project --quiet |
    outer run --rm --interactive --label "$label" --name "$setup" --network "$outer_net" \
        --mount "type=volume,source=$state_volume,target=/lab" \
        "$python_image" python -m pip install --disable-pip-version-check --no-cache-dir --root-user-action ignore \
        --require-hashes --only-binary=:all: --target /lab/deps -r /dev/stdin >/dev/null

stage() {
    outer run --rm --label "$label" --name "$setup" --network none \
        --mount "type=volume,source=$state_volume,target=/lab" \
        --mount "type=bind,source=$here,target=/probe,readonly" \
        "$python_image" python -B /probe/checks.py "$@"
}

launch_controller() {
    local network_args=(--network none)
    if [[ "$mode" == --browser ]]; then
        network_args=(--network "container:$anchor")
    elif [[ "$mode" == --emqx-ingress ]]; then
        network_args=(--network "$core_net" --ip "$controller_ip" --network-alias supervisor
            --mount "type=volume,source=$core_socket_volume,target=/run/core,readonly")
    fi
    outer run --detach --label "$label" --name "$controller" "${network_args[@]}" \
        --cap-drop ALL --read-only --security-opt no-new-privileges \
        --tmpfs /tmp:rw,noexec,nosuid,size=16m \
        --mount "type=bind,source=$package,target=/app/hassfleet,readonly" \
        --mount "type=bind,source=$here,target=/probe,readonly" \
        --mount "type=volume,source=$state_volume,target=/lab" \
        --mount "type=volume,source=$socket_volume,target=/manager,readonly" \
        --env PYTHONPATH=/app:/lab/deps "$python_image" \
        python -B -m hassfleet --config /lab/config.json >/dev/null
    if [[ "$mode" == --emqx-ingress ]]; then
        outer network connect "$outer_net" "$controller"
    fi
}

api() {
    outer exec "$controller" python -B /probe/checks.py request /lab \
        --host "${controller_ip:-127.0.0.1}" "$@"
}

wait_for() {
    local attempt
    for ((attempt=0; attempt<40; attempt++)); do
        if "$@" >/dev/null 2>&1; then return; fi
        sleep 1
    done
    "$@"
}

start_browser_network() {
    outer network create --label "$label" "$core_net" >/dev/null
    outer volume create --label "$label" "$core_volume" >/dev/null
    outer run --detach --label "$label" --name "$anchor" --network "$core_net" \
        --publish 127.0.0.1::80 --cap-drop ALL --read-only \
        --security-opt no-new-privileges "$python_image" sleep infinity >/dev/null
    local listener
    listener=$(outer port "$anchor")
    [[ "$listener" =~ ^80/tcp\ -\>\ 127[.]0[.]0[.]1:[0-9]+$ ]]
    listener=${listener#* -> }
    [[ "$(outer network inspect --format '{{.Scope}}|{{.Driver}}|{{len .Containers}}' "$core_net")" == 'local|bridge|1' ]]
    origin="http://$listener"
}

core_ready() {
    curl --noproxy '*' --silent --fail --max-time 2 --output /dev/null "$origin/"
}

start_browser() {
    local image=ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
    local core_token
    command -v npx >/dev/null
    outer image inspect "$image" >/dev/null 2>&1 || outer pull "$image" >/dev/null
    core_token=$(outer exec "$controller" cat /lab/core-token)
    SUPERVISOR_TOKEN="$core_token" outer run --detach --label "$label" --name "$core" --network "container:$anchor" \
        --mount "type=volume,source=$core_volume,target=/config" \
        --env SUPERVISOR=127.0.0.1:19181 --env SUPERVISOR_TOKEN "$image" >/dev/null
    wait_for core_ready
    browser_dir=$(mktemp -d)
    browser=(npx --yes --package @playwright/cli@0.1.25 playwright-cli "-s=$prefix")
    owner_password=$(openssl rand -hex 24)
    browser_started=yes
    (cd "$browser_dir" && "${browser[@]}" open "$origin" > playwright.txt 2>&1)
}

browser_phase() {
    local phase=$1
    (umask 077; sed -e "s|__ORIGIN__|$origin|g" -e "s/__PHASE__/$phase/g" \
        -e "s/__PASSWORD__/$owner_password/g" "$here/assert-browser.js" > "$browser_dir/phase.js")
    if ! (cd "$browser_dir" && "${browser[@]}" run-code --filename phase.js > playwright.txt 2>&1) ||
        ! grep -Fq "\"phase\":\"$phase\",\"passed\":true" "$browser_dir/playwright.txt"; then
        sed "s/$owner_password/[lab credential]/g" "$browser_dir/playwright.txt" >&2
        return 1
    fi
    printf 'BROWSER PASS %s\n' "$phase"
}

app_action() {
    if [[ "$mode" == --browser ]]; then browser_phase "$1"; else api POST "$2"; fi
}

app=/addons/local_whoami
service=
service_check() {
    nested service inspect "$service" | python3 "$here/checks.py" service "$overlay" "$@"
}
generation() {
    nested service inspect --format '{{.Spec.TaskTemplate.ForceUpdate}}' "$service"
}
running_container() {
    nested ps --quiet --no-trunc --filter "label=com.docker.swarm.service.id=$service"
}
running() {
    [[ "$(running_container)" =~ ^[0-9a-f]{64}$ ]]
}
replaced() {
    local candidate
    candidate=$(running_container) || return 1
    [[ "$candidate" =~ ^[0-9a-f]{64}$ && "$candidate" != "$1" ]]
}
stopped() {
    local candidate
    service_check "$1" 0 || return 1
    candidate=$(running_container) || return 1
    [[ -z "$candidate" ]]
}
empty_swarm() {
    local services
    services=$(nested service ls --quiet) || return 1
    [[ -z "$services" ]]
}
overlay_probe() {
    local name
    name=$(nested service inspect --format '{{.Spec.Name}}' "$service")
    nested run --rm --label "$label" --network "$overlay" --cap-drop ALL --read-only \
        --user 65534:65534 --security-opt no-new-privileges \
        "$python_image" python -B -c 'import sys
from http.client import HTTPConnection
session = HTTPConnection(sys.argv[1], 80, timeout=3)
session.request("GET", "/")
response = session.getresponse()
assert response.status == 200
assert b"Hostname:" in response.read(16384)
' "$name"
}

if [[ "$mode" == --emqx-ingress ]]; then
    # shellcheck source=experiments/phase-one/controller-ingress.sh
    source "$here/controller-ingress.sh"
fi
if [[ "$mode" == --emqx || "$mode" == --emqx-ingress ]]; then
    run_emqx
    if [[ "$emqx_browser" == 1 ]]; then
        run_ingress_browser
    fi
    finish_emqx
    exit "$browser_result"
fi
stage configure /lab "$architecture" "$cluster_id" "$node_id" "$overlay" "$prefix"
if [[ "$mode" == --browser ]]; then start_browser_network; fi
launch_controller
wait_for api GET /store --contains local_whoami
api POST "$app/install" --credentials none
api POST "$app/install" --credentials wrong
empty_swarm
printf 'PASS native-shaped store with denied unauthenticated and mismatched bearer writes\n'

if [[ "$mode" == --browser ]]; then
    start_browser
    browser_phase onboard
fi
app_action install "$app/install"
selected=$(nested service ls --quiet)
[[ "$selected" =~ ^[a-z0-9]{12,25}$ ]]
service=$(nested service inspect --format '{{.ID}}' "$selected")
[[ "$service" =~ ^[a-z0-9]{25}$ ]]
wait_for stopped 1.10.4
api GET "$app/info" --contains local_whoami --version 1.10.4
printf 'PASS stopped install, pinned digest and no published ports, mounts, or elevated capabilities\n'

app_action start "$app/start"
wait_for running
wait_for service_check 1.10.4 1
wait_for overlay_probe
wait_for api GET "$app/logs" --logs --contains 'Starting up on port 80'
if [[ "$mode" == --browser ]]; then browser_phase logs; fi
first=$(running_container)
initial_generation=$(generation)
printf 'PASS start, verified nested task, private-overlay HTTP and native-shaped logs\n'

app_action restart "$app/restart"
wait_for replaced "$first"
wait_for service_check 1.10.4 1
wait_for overlay_probe
restarted=$(running_container)
restart_generation=$(generation)
[[ "$restart_generation" -eq "$((initial_generation + 1))" ]]
printf 'PASS restart replaced the running task\n'

remove_owned container "$controller"
stage upgrade /lab
launch_controller
wait_for api GET /store --contains local_whoami --contains 1.11.0
api GET "$app/info" --contains local_whoami --version 1.10.4
[[ "$(running_container)" == "$restarted" && "$(generation)" == "$restart_generation" ]]
printf 'PASS cold controller replacement recovered the existing app task and persisted installed version\n'

if [[ "$mode" == --browser ]]; then
    outer restart "$core" >/dev/null
    wait_for core_ready
    browser_phase recovered
fi
app_action update "$app/update"
wait_for service_check 1.11.0 1
[[ "$(generation)" -eq "$((restart_generation + 1))" ]]
wait_for replaced "$restarted"
wait_for overlay_probe
api GET "$app/info" --contains local_whoami --version 1.11.0
printf 'PASS update moved the running service to the second admitted image digest\n'

app_action stop "$app/stop"
wait_for stopped 1.11.0
if [[ "$mode" == --browser ]]; then
    browser_phase remove
else
    wait_for api POST "$app/uninstall"
fi
wait_for empty_swarm
if [[ "$mode" == --browser ]]; then browser_phase catalog-reset; fi
api GET /store --contains local_whoami
[[ "$(engine_identity)" == "$identity" ]]
printf 'PASS stop and remove with the catalog entry retained and the outer engine unchanged\n'
