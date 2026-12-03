#!/usr/bin/env bash
# This file is sourced only by the guarded disposable Phase 1 runner.
# shellcheck disable=SC2154

emqx_image=ghcr.io/hassio-addons/emqx@sha256:de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d
emqx_store_manifest=https://raw.githubusercontent.com/hassio-addons/repository/8f6edd7051eeec606c0ae1f909a5bf3ccf1af9d1/emqx/config.yaml

emqx_ready() {
    local name
    name=$(nested service inspect --format '{{.Spec.Name}}' "$service")
    nested run --rm --label "$label" --network "$overlay" --cap-drop ALL --read-only \
        --user 65534:65534 --security-opt no-new-privileges \
        "$python_image" python -B -c 'import sys
from http.client import HTTPConnection
connection = HTTPConnection(sys.argv[1], 18083, timeout=3)
connection.request("GET", "/api/v5/status")
assert connection.getresponse().status == 200
' "$name"
}

emqx_volumes() {
    local path name
    for path in /data /config; do
        name="hf-$prefix-emqx-${path#/}"
        nested volume create --label org.hassfleet.runtime=swarm-v1 \
            --label "org.hassfleet.cluster=$cluster_id" --label "org.hassfleet.node=$node_id" \
            --label "org.hassfleet.namespace=$prefix" --label org.hassfleet.app=a0d7b954_emqx \
            --label "org.hassfleet.volume=$path" "$name" >/dev/null
    done
    nested run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
        --mount "type=volume,source=hf-$prefix-emqx-data,target=/data" "$python_image" \
        python -B -c 'from pathlib import Path
Path("/data/emqx").mkdir()
Path("/data/emqx/node.name").write_text("emqx@127.0.0.1\n")
'
}

emqx_stage_file() {
    local volume=$1 filename=$2
    # The inner shell expands its own positional parameter.
    # shellcheck disable=SC2016
    outer exec -i "$manager" docker --host "$nested_endpoint" run --rm --interactive \
        --network none --cap-drop ALL --security-opt no-new-privileges \
        --mount "type=volume,source=$volume,target=/stage" "$python_image" \
        sh -eu -c 'umask 077; cat > "$1"' sh "/stage/$filename"
}

emqx_mqtt() {
    local probe_volume=$1 phase=$2 broker=$3
    nested run --rm --label "$label" --network "$overlay" --cap-drop ALL --read-only \
        --security-opt no-new-privileges \
        --mount "type=volume,source=$probe_volume,target=/probe-secret,readonly" \
        "$python_image" python -B /probe-secret/probe.py "$phase" "$broker" "$prefix"
}

run_emqx() {
    local path=/addons/a0d7b954_emqx name emqx_token
    emqx_token=$(openssl rand -hex 32)
    local api_volume="$prefix-options" probe_volume="$prefix-probe"
    nested volume create --label "$label" "$api_volume" >/dev/null
    emqx_stage_file "$api_volume" app_api.py < "$here/../emqx/app_api.py"
    emqx_stage_file "$api_volume" emqx-token <<< "$emqx_token"
    python3 "$here/../emqx/emqx_profile.py" <<'OPTIONS' | emqx_stage_file "$api_volume" options.json
{"env_vars":[
    {"name":"EMQX_RETAINER__BACKEND__STORAGE_TYPE","value":"disc"},
    {"name":"EMQX_LISTENERS__TCP__DEFAULT__BIND","value":"0.0.0.0:1883"},
    {"name":"EMQX_DASHBOARD__PASSWORD_LOGIN","value":"both"}
]}
OPTIONS
    if [[ "$mode" == --emqx ]]; then
        nested volume create --label "$label" "$probe_volume" >/dev/null
        emqx_stage_file "$probe_volume" probe.py < "$here/../emqx/probe.py"
        python3 -c 'import json, secrets; print(json.dumps({name: secrets.token_hex(24) for name in ("dashboard", "mqtt")}))' |
            emqx_stage_file "$probe_volume" credentials.json
    fi
    nested run --detach --name "$prefix-options" --label "$label" --network "$overlay" \
        --network-alias supervisor --cap-drop ALL --read-only --security-opt no-new-privileges \
        --env LAB_OPTIONS_FILE=/run/options.json \
        --mount "type=volume,source=$api_volume,target=/run,readonly" \
        "$python_image" python -B /run/app_api.py >/dev/null
    curl --fail --silent --show-error --max-time 15 "$emqx_store_manifest" |
        HASSFLEET_EMQX_TOKEN="$emqx_token" outer run --rm --interactive --label "$label" --name "$setup" --network none \
            --env HASSFLEET_EMQX_TOKEN \
            --mount "type=volume,source=$state_volume,target=/lab" \
            --mount "type=bind,source=$here,target=/probe,readonly" \
            "$python_image" python -B /probe/emqx_fixture.py /lab "$architecture" \
            "$cluster_id" "$node_id" "$overlay" "$prefix" "$emqx_image"
    emqx_volumes
    if [[ "$mode" == --emqx-ingress ]]; then
        stage_controller_ingress
    fi
    launch_controller
    wait_for api GET /store --contains a0d7b954_emqx
    api POST "$path/install" --credentials wrong
    empty_swarm
    api POST "$path/install"
    service=$(nested service inspect --format '{{.ID}}' "$(nested service ls --quiet)")
    [[ "$(nested service inspect --format '{{.Spec.Mode.Replicated.Replicas}}' "$service")" == 0 ]]
    name=$(nested service inspect --format '{{.Spec.Name}}' "$service")
    [[ "$(nested service inspect --format '{{len .Endpoint.Ports}}' "$service")" == 0 ]]
    api POST "$path/start"
    if ! wait_for emqx_ready; then
        nested service ps --no-trunc --format '{{.CurrentState}} {{.Error}}' "$service" >&2 || true
        nested service logs --tail 8 "$service" 2>&1 |
            tail -30 | sed "s/$emqx_token/[redacted]/g" >&2 || true
        return 1
    fi
    if [[ "$mode" == --emqx-ingress ]]; then
        verify_controller_ingress "$name"
    else
        verify_emqx_options "$path" "$probe_volume" "$name"
    fi
}

finish_emqx() {
    local path=/addons/a0d7b954_emqx
    api POST "$path/stop"
    wait_for test_stopped_emqx
    wait_for api POST "$path/uninstall"
    wait_for empty_swarm
    [[ "$(engine_identity)" == "$identity" ]]
    if [[ "$mode" == --emqx-ingress ]]; then
        printf 'PASS pinned EMQX Swarm app stopped and removed after native dashboard checks\n'
    else
        printf 'PASS HassFleet installed, configured, restarted, recovered, stopped and removed the pinned EMQX app\n'
    fi
}

verify_emqx_options() {
    local path=$1 probe_volume=$2 name=$3 original options
    emqx_mqtt "$probe_volume" setup "$name"
    original=$(running_container)
    options='{"options":{"env_vars":[{"name":"EMQX_LOG__CONSOLE__LEVEL","value":"warning"}]}}'
    api POST "$path/options/validate" --json '{"env_vars":[{"name":"EMQX_NODE__NAME","value":"unsafe"}]}' \
        --contains '"valid": false'
    [[ "$(running_container)" == "$original" ]]
    api POST "$path/options" --json "$options"
    wait_for replaced "$original"
    wait_for emqx_ready
    api GET "$path/info" --contains warning --version 0.10.1
    emqx_mqtt "$probe_volume" verify "$name"
    nested service inspect --format '{{json .Spec.TaskTemplate.ContainerSpec.Env}}' "$service" |
        python3 -c 'import json, sys; assert "EMQX_LOG__CONSOLE__LEVEL=warning" in json.load(sys.stdin)'
    original=$(running_container)
    remove_owned container "$controller"
    launch_controller
    wait_for api GET "$path/info" --contains warning --version 0.10.1
    [[ "$(running_container)" == "$original" ]]
    [[ "$(nested service inspect --format '{{.Spec.Name}}' "$service")" == "$name" ]]
}

test_stopped_emqx() {
    [[ "$(nested service inspect --format '{{.Spec.Mode.Replicated.Replicas}}' "$service")" == 0 ]] &&
        [[ -z "$(running_container)" ]]
}
