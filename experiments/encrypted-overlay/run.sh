#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || ! -r "$1" ]]; then
    printf 'Usage: bash run.sh <readable lab SSH config>\n' >&2
    exit 2
fi

ssh_config=$1
core=hassfleet-phase0-core
worker=hassfleet-phase0-worker
core_id=x8b4ovkg9aqsji0dxhz64tdmn
worker_id=xtet5syxgbxmhwhmmxyghner5
image=docker.io/library/python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
prefix="hfe-$(openssl rand -hex 6)"
network="$prefix-net"
server="$prefix-server"
client="$prefix-client"
marker="probe-$prefix"
label="io.hassfleet.encryption=$prefix"
tmp=$(mktemp -d /tmp/hfe.XXXXXX)
ssh_opts=(-F "$ssh_config" -o BatchMode=yes -o ConnectTimeout=30 -o ControlMaster=auto -o ControlPersist=45 -S "$tmp/%C")
made_network=
made_server=
made_client=

guest() {
    local host=$1
    shift
    local remote
    printf -v remote '%q ' "$@"
    # Each argument is quoted locally for the guest shell.
    # shellcheck disable=SC2029
    ssh "${ssh_opts[@]}" "$host" "$remote"
}

engine() {
    local host=$1
    shift
    guest "$host" sudo -n docker --host unix:///var/run/docker.sock "$@"
}

cleanup() {
    if [[ -n "$made_client" ]]; then engine "$core" service rm "$client" >/dev/null || true; fi
    if [[ -n "$made_server" ]]; then engine "$core" service rm "$server" >/dev/null || true; fi
    if [[ -n "$made_network" ]]; then
        for ((attempt=0; attempt<12; attempt++)); do
            if engine "$core" network rm "$network" >/dev/null 2>&1; then break; fi
            sleep 2
        done
    fi
    ssh "${ssh_opts[@]}" -O exit "$core" >/dev/null 2>&1 || true
    ssh "${ssh_opts[@]}" -O exit "$worker" >/dev/null 2>&1 || true
    rm -rf "$tmp"
}
trap cleanup EXIT

[[ "$(guest "$core" hostname -s)" == "$core" ]]
[[ "$(guest "$worker" hostname -s)" == "$worker" ]]
[[ "$(engine "$core" info --format '{{.Swarm.NodeID}}')" == "$core_id" ]]
[[ "$(engine "$worker" info --format '{{.Swarm.NodeID}}')" == "$worker_id" ]]
[[ "$(engine "$core" node ls --quiet | wc -l | tr -d ' ')" == 2 ]]

esp_packets() {
    guest "$core" sudo -n ip -s xfrm state list nokeys |
        awk '
            /^src / {
                scoped = ($2 == "10.0.14.50" && $4 == "10.0.14.199") ||
                         ($2 == "10.0.14.199" && $4 == "10.0.14.50")
                esp = 0
            }
            /proto esp/ && scoped { esp = 1 }
            /\(bytes\).*\(packets\)/ && esp {
                split($2, value, "(")
                total += value[1]
            }
            END { print total + 0 }
        '
}

baseline=$(esp_packets)
engine "$core" network create --driver overlay --internal --opt encrypted --label "$label" "$network" >/dev/null
made_network=yes
engine "$core" network inspect --format '{{json .Options}}' "$network" | grep -qF '"encrypted":'

server_code='from http.server import BaseHTTPRequestHandler, HTTPServer
from sys import argv
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(argv[1].encode())
    def log_message(self, *_args):
        pass
HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()'
engine "$core" service create --quiet --detach --no-resolve-image --log-driver json-file \
    --name "$server" --label "$label" --network "$network" \
    --constraint "node.id==$core_id" --cap-drop ALL --user 65534:65534 --read-only \
    "$image" python -B -c "$server_code" "$marker" >/dev/null
made_server=yes

client_code='from sys import argv
from time import sleep
from urllib.request import urlopen

for _ in range(25):
    try:
        with urlopen(argv[1], timeout=3) as response:
            assert response.read().decode() == argv[2]
        print("MATCH", flush=True)
        sleep(120)
        break
    except OSError:
        sleep(2)
else:
    raise SystemExit("TCP data did not reach the probe")'
engine "$core" service create --quiet --detach --no-resolve-image --log-driver json-file \
    --mode replicated-job --replicas 1 --restart-condition none \
    --name "$client" --label "$label" --network "$network" \
    --constraint "node.id==$worker_id" --cap-drop ALL --user 65534:65534 --read-only \
    "$image" python -B -c "$client_code" "http://$server:8080/" "$marker" >/dev/null
made_client=yes

for ((attempt=0; attempt<35; attempt++)); do
    if engine "$core" service logs --raw "$client" 2>/dev/null | grep -qxF MATCH; then break; fi
    sleep 2
done
[[ "$attempt" -lt 35 ]]
engine "$core" service ps --format '{{.Node}}' "$client" | grep -qxF "$worker"
engine "$core" service ps --format '{{.Node}}' "$server" | grep -qxF "$core"
printf 'PASS marker reached a worker task from the manager over the encrypted overlay\n'

after=$(esp_packets)
[[ "$after" -gt "$baseline" ]]
printf 'PASS Linux ESP packet counters on the configured lab peer pair increased from %s to %s\n' "$baseline" "$after"
