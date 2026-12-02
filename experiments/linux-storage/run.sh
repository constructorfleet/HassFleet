#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 1 || ! -f "$1" ]]; then
    printf 'Usage: bash run.sh SSH_CONFIG\n' >&2
    exit 2
fi

here=$(cd -- "$(dirname -- "$0")" && pwd)
ssh_config=$1
core=hassfleet-phase0-core
worker=hassfleet-phase0-worker
core_id=x8b4ovkg9aqsji0dxhz64tdmn
worker_id=xtet5syxgbxmhwhmmxyghner5
core_ip=10.0.14.50
worker_ip=10.0.14.199
broker_image=ghcr.io/home-assistant/app-mosquitto:7.1.3@sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1
api_image=docker.io/library/python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
nonce=$(openssl rand -hex 6)
prefix="hf-storage-$nonce"
staged="/var/tmp/hassfleet-storage-$nonce"
network="$prefix-net"
broker="$prefix-mqtt"
api="$prefix-api"
marker="retained-$nonce"
topic="hassfleet/phase0/$nonce"
mqtt_password=$(openssl rand -hex 24)
app_token=$(openssl rand -hex 24)
sibling_token=$(openssl rand -hex 24)
nobody=65534
local_scratch=$(mktemp -d /tmp/hf-storage-ssh.XXXXXX)
ssh_options=(-F "$ssh_config" -o BatchMode=yes -o ConnectTimeout=15
    -o ControlMaster=auto -o ControlPersist=90 -o "ControlPath=$local_scratch/%n")
app_created=
api_created=
network_created=
worker_staged=
core_staged=
exported=
mounted=
nfs_started=

guest() {
    local name=$1
    shift
    local command
    printf -v command '%q ' "$@"
    # The local encoder quotes every argument for the remote Bash shell.
    # shellcheck disable=SC2029
    ssh "${ssh_options[@]}" "$name" "$command"
}

engine() {
    local name=$1
    shift
    guest "$name" sudo -n docker --host unix:///var/run/docker.sock "$@"
}

verify_guest() {
    local name=$1 id=$2 address=$3 role=$4
    # The body expands on the verified guest.
    # shellcheck disable=SC2016
    guest "$name" bash -euc '
        [[ "$(hostname)" == "$1" ]]
        state=$(sudo -n docker --host unix:///var/run/docker.sock info \
            --format "{{.Swarm.NodeID}} {{.Swarm.LocalNodeState}} {{.Swarm.ControlAvailable}}")
        [[ "$state" == "$2 active $4" ]]
        ip -4 addr show to "$3/32" | grep -Fq "inet $3/"
    ' storage-preflight "$name" "$id" "$address" "$role"
}

wait_for() {
    local attempt
    for ((attempt=0; attempt<25; attempt++)); do
        if "$@"; then return 0; fi
        sleep 1
    done
    printf 'Timed out waiting for %s\n' "$1" >&2
    return 1
}

broker_containers() {
    engine "$1" ps --quiet --filter "label=com.docker.swarm.service.name=$broker"
}

broker_stopped() {
    local running
    running=$(broker_containers "$1") && [[ -z "$running" ]]
}

one_broker_running() {
    local running
    running=$(broker_containers "$1") && [[ "$running" =~ ^[[:xdigit:]]{12}$ ]]
}

get_task_id() {
    local container
    container=$(broker_containers "$1")
    engine "$1" inspect --format '{{index .Config.Labels "com.docker.swarm.task.id"}}' "$container"
}


cleanup() {
    local status=$? cleanup_failed=
    if [[ $status != 0 && -n "$app_created" ]]; then
        engine "$core" service ps --format '{{.Node}} {{.CurrentState}} {{.Error}}' "$broker" >&2 || true
    fi
    if [[ -n "$app_created" ]]; then
        engine "$core" service rm "$broker" >/dev/null || cleanup_failed=yes
        wait_for broker_stopped "$worker" || cleanup_failed=yes
        wait_for broker_stopped "$core" || cleanup_failed=yes
    fi
    if [[ -n "$api_created" ]]; then
        engine "$core" service rm "$api" >/dev/null || cleanup_failed=yes
    fi
    if [[ -n "$network_created" ]]; then
        wait_for engine "$core" network rm "$network" >/dev/null 2>&1 ||
            cleanup_failed=yes
    fi
    if [[ -z "$cleanup_failed" && -n "$mounted" ]]; then
        guest "$worker" sudo -n umount "$staged/data" || cleanup_failed=yes
    fi
    if [[ -z "$cleanup_failed" && -n "$exported" ]]; then
        guest "$core" sudo -n exportfs -u "$worker_ip:$staged/data" || cleanup_failed=yes
    fi
    if [[ -z "$cleanup_failed" && -n "$nfs_started" ]]; then
        guest "$core" sudo -n systemctl stop nfs-server.service rpcbind.service rpcbind.socket || cleanup_failed=yes
        guest "$worker" sudo -n systemctl stop rpcbind.service rpcbind.socket || cleanup_failed=yes
    fi
    if [[ -z "$cleanup_failed" && -n "$worker_staged" ]]; then
        guest "$worker" sudo -n rm -rf -- "$staged" || cleanup_failed=yes
    fi
    if [[ -z "$cleanup_failed" && -n "$core_staged" ]]; then
        guest "$core" sudo -n rm -rf -- "$staged" || cleanup_failed=yes
    fi
    ssh "${ssh_options[@]}" -O exit "$worker" >/dev/null 2>&1 || true
    ssh "${ssh_options[@]}" -O exit "$core" >/dev/null 2>&1 || true
    rm -rf -- "$local_scratch"
    if [[ -n "$cleanup_failed" ]]; then
        printf 'CLEANUP INCOMPLETE %s. Check tasks, export and mounts before fencing.\n' "$prefix" >&2
        return 1
    fi
    printf 'CLEANUP PASS workload, API, overlay, export, mount and scratch directories removed\n'
    return "$status"
}
trap cleanup EXIT
trap 'printf "Storage experiment failed near line %s\n" "$LINENO" >&2' ERR
trap 'exit 130' INT
trap 'exit 143' TERM

verify_guest "$core" "$core_id" "$core_ip" true &
core_check=$!
verify_guest "$worker" "$worker_id" "$worker_ip" false &
worker_check=$!
guest_check_failed=0
wait "$core_check" || guest_check_failed=1
wait "$worker_check" || guest_check_failed=1
(( guest_check_failed == 0 ))
[[ "$(engine "$core" node ls --format '{{.ID}} {{.Status}} {{.Availability}}' | wc -l | tr -d ' ')" == 2 ]]
engine "$core" node inspect --format '{{.Status.State}}/{{.Spec.Availability}}' "$core_id" "$worker_id" |
    awk '$0 != "ready/active" {exit 1} END {if (NR != 2) exit 1}'
[[ -z "$(guest "$core" sudo -n exportfs -s)" ]]
guest "$worker" sudo -n test -x /usr/sbin/mount.nfs
manifest="$here/../store/fixtures/mosquitto.yaml"
[[ "$(shasum -a 256 "$manifest" | cut -d' ' -f1)" == "$(cat "$here/../swarm/manifest.sha256")" ]]
printf 'LAB %s stock Mosquitto image and official manifest verified\n' "$prefix"
for node in "$core" "$worker"; do
    engine "$node" image inspect --format '{{.Os}}/{{.Architecture}}' "$broker_image" |
        grep -qxF linux/amd64
done
engine "$core" image inspect --format '{{.Os}}/{{.Architecture}}' "$api_image" |
    grep -qxF linux/amd64

cp "$here/../swarm/api_fixture.py" "$local_scratch/api_fixture.py"
ruby -r yaml -r json -e '
    manifest = YAML.safe_load(File.read(ARGV.fetch(0)))
    abort "unexpected app or port" unless manifest.fetch("slug") == "mosquitto" &&
        manifest.fetch("ports").fetch("1883/tcp") == 1883
    options = manifest.fetch("options")
    options["logins"] = [{"username" => "lab", "password" => STDIN.read.strip}]
    options["log_dest"] = ["stdout"]
    puts JSON.generate(options)
' "$manifest" <<< "$mqtt_password" > "$local_scratch/options.json"

# Stage commands expand on the guest. The tar stream contains only synthetic data.
# shellcheck disable=SC2016
tar -C "$local_scratch" -cf - api_fixture.py options.json |
    guest "$core" sudo -n bash -euc '
        stage=$1
        mkdir --mode=0755 -- "$stage"
        cleanup_stage() {
            if [[ $? != 0 ]]; then rm -rf -- "$stage"; fi
        }
        trap cleanup_stage EXIT
        install -d -m 0755 "$stage/data" "$stage/ssl" "$stage/share"
        install -d -m 0700 "$stage/options"
        tar --no-same-owner -xf - -C "$stage"
        mv "$stage/options.json" "$stage/options/options.json"
        chmod 0600 "$stage/options/options.json"
        cp "$stage/options/options.json" "$stage/data/options.json"
    ' storage-stage "$staged"
core_staged=yes

# shellcheck disable=SC2016
guest "$worker" sudo -n bash -euc '
    stage=$1
    mkdir --mode=0755 -- "$stage"
    cleanup_stage() {
        if [[ $? != 0 ]]; then rm -rf -- "$stage"; fi
    }
    trap cleanup_stage EXIT
    install -d -m 0755 "$stage/data" "$stage/ssl" "$stage/share"
' storage-stage "$staged"
worker_staged=yes

nfs_started=yes
guest "$core" sudo -n systemctl start nfs-server.service
guest "$core" sudo -n exportfs -i \
    -o "fsid=0,rw,sync,all_squash,anonuid=$nobody,anongid=$nobody,secure,no_subtree_check" \
    "$worker_ip:$staged/data"
exported=yes
export_line=$(guest "$core" sudo -n exportfs -s)
if [[ "$export_line" == *$'\n'* ]]; then
    printf 'Unexpected additional NFS exports\n' >&2
    exit 1
fi
read -r exported_path exported_client remainder <<< "$export_line"
if [[ "$exported_path" != "$staged/data" || -n "$remainder" ||
    "$exported_client" != "$worker_ip("*all_squash*")" ]]; then
    printf 'Unexpected NFS export path, client or squash policy: %s\n' "$export_line" >&2
    exit 1
fi
guest "$worker" sudo -n timeout --foreground 20 mount \
    -t nfs4 -o vers=4.2,proto=tcp,sec=sys,resvport,hard,nosuid,nodev,noexec \
    "$core_ip:/" "$staged/data"
mounted=yes
guest "$worker" findmnt -n --target "$staged/data" --output FSTYPE | grep -qxF nfs4
printf 'NFS PASS NFSv4.2 mount with one authorized worker and squashed credentials\n'

engine "$core" network create --driver overlay --attachable --label "org.hassfleet.phase0=$prefix" \
    "$network" >/dev/null
network_created=yes
engine "$core" service create --detach --no-resolve-image \
    --name "$api" --label "org.hassfleet.phase0=$prefix" --constraint "node.id==$core_id" \
    --network "name=$network,alias=supervisor" \
    --env "LAB_APP_TOKEN=$app_token" --env "LAB_SIBLING_TOKEN=$sibling_token" \
    --mount "type=bind,source=$staged/api_fixture.py,target=/probe.py,readonly" \
    --mount "type=bind,source=$staged/options,target=/broker-options,readonly" \
    "$api_image" python -B /probe.py /broker-options/options.json 0.0.0.0 80 >/dev/null
api_created=yes

engine "$core" service create --detach --no-resolve-image \
    --name "$broker" --label "org.hassfleet.phase0=$prefix" --hostname "$broker" \
    --replicas 1 --constraint "node.id==$core_id" --network "$network" \
    --update-order stop-first --stop-grace-period 30s \
    --env "SUPERVISOR_TOKEN=$app_token" \
    --mount "type=bind,source=$staged/data,target=/data" \
    --mount "type=bind,source=$staged/ssl,target=/ssl,readonly" \
    --mount "type=bind,source=$staged/share,target=/share,readonly" \
    "$broker_image" >/dev/null
app_created=yes
engine "$core" service inspect --format '{{len .Endpoint.Spec.Ports}}' "$broker" |
    grep -qxF 0

mqtt() {
    local client_node=$1 tool=$2
    shift 2
    engine "$client_node" run --rm --pull never --network "$network" --entrypoint timeout \
            "$broker_image" 7 "$tool" -h "$broker" -p 1883 -u lab -P "$mqtt_password" "$@"
}

publish_once() {
    mqtt "$worker" mosquitto_pub -q 1 -r -t "$topic" -m "$marker" >/dev/null 2>&1
}

wait_for one_broker_running "$core"
wait_for publish_once
first_task=$(get_task_id "$core")
first_value=$(mqtt "$worker" mosquitto_sub -q 1 -C 1 -W 4 -t "$topic")
[[ "$first_value" == "$marker" ]]
printf 'MQTT PASS retained message published and read with broker on %s, task %.12s\n' "$core" "$first_task"

engine "$core" service scale --detach "$broker=0" >/dev/null
wait_for broker_stopped "$core"
wait_for broker_stopped "$worker"
old_count=$(broker_containers "$core" | awk 'END { print NR }')
engine "$core" service inspect --format '{{.Spec.Mode.Replicated.Replicas}}' "$broker" |
    grep -qxF 0
printf 'SWARM PASS both reachable Engines report no running broker task before handoff\n'

# The first task wrote to local storage as root. Align the scratch files with
# the NFS anonymous UID while both nodes have zero broker tasks.
# shellcheck disable=SC2016
guest "$core" sudo -n bash -euc '
    test -s "$1/mosquitto.db"
    chown -Rh "$2:$2" "$1"
' storage-handoff "$staged/data" "$nobody"
guest "$worker" sudo -n test -s "$staged/data/mosquitto.db"

engine "$core" service update --detach --constraint-rm "node.id==$core_id" \
    --constraint-add "node.id==$worker_id" --replicas 1 "$broker" >/dev/null
wait_for one_broker_running "$worker"
read_retained() {
    second_value=$(mqtt "$core" mosquitto_sub -q 1 -C 1 -W 4 -t "$topic" 2>/dev/null) &&
        [[ "$second_value" == "$marker" ]]
}
wait_for read_retained
second_task=$(get_task_id "$worker")
[[ -z "$(broker_containers "$core")" ]]
PYTHONDONTWRITEBYTECODE=1 python3 "$here/verify.py" \
    --before "$core_id" "$first_task" "$first_value" \
    --stopped-task "$first_task" --old-count "$old_count" \
    --after "$worker_id" "$second_task" "$second_value" --expected "$marker"
printf 'MQTT PASS original retained message read without republishing on %s, task %.12s\n' "$worker" "$second_task"
