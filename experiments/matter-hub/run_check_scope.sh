#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 || "$1" != desktop-linux || ! "$2" =~ ^[0-9a-f]{8}$ ]]; then
    printf 'Usage: bash run_check_scope.sh desktop-linux RUN_ID\n' >&2
    exit 2
fi
unset DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS_VERIFY DOCKER_CERT_PATH
endpoint="unix://$HOME/.docker/run/docker.sock"
[[ "$(docker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}')" == "$endpoint" ]]
outer() { docker --host "$endpoint" "$@"; }
[[ "$(outer info --format '{{.OperatingSystem}}/{{.Swarm.LocalNodeState}}')" == Docker\ Desktop/inactive ]]
prefix="hassfleet-matter-$2"
manager="$prefix-manager"
worker="$prefix-worker"
for guest in "$manager" "$worker"; do
    [[ "$(outer inspect --format '{{index .Config.Labels "org.hassfleet.matter-hub"}}' "$guest")" == "$2" ]]
    [[ "$(outer inspect --format '{{len .NetworkSettings.Networks}}' "$guest")" == 1 ]]
done
lan="$prefix-lan"
[[ "$(outer network inspect --format '{{.Internal}}/{{.EnableIPv6}}' "$lan")" == true/true ]]
hub_ipv6=$(outer inspect --format "{{(index .NetworkSettings.Networks \"$lan\").GlobalIPv6Address}}" "$manager")
[[ "$hub_ipv6" =~ ^fd4d:[0-9a-f:]+$ ]]
node=docker.io/library/node:22.22.0-bookworm-slim@sha256:dd9d21971ec4395903fa6143c2b9267d048ae01ca6d3ea96f16cb30df6187d94

outer exec -i "$manager" sh -eu <<'MANAGER'
hub=$(docker ps -q --filter label=com.docker.swarm.service.name=matter-hub)
[ -n "$hub" ]
docker exec -i "$hub" sh -eu <<'HUB'
status() { curl --silent --max-time 3 --output /dev/null --write-out '%{http_code}' "$@"; }
base=http://127.0.0.1:19124
[ "$(status "$base/addons/self/options/config")" = 401 ]
[ "$(status -H "Authorization: Bearer $SUPERVISOR_TOKEN" "$base/addons/self/options/config")" = 200 ]
[ "$(status -H "Authorization: Bearer $SUPERVISOR_TOKEN" "$base/supervisor/info")" = 403 ]
printf '%s\n' 'PASS Hub bearer reads its startup options and is denied Supervisor management'
HUB
MANAGER

outer exec -i "$worker" docker run --rm -i --pull=never --label "org.hassfleet.matter-hub=$2" \
    --network host --cap-drop ALL --read-only --security-opt no-new-privileges "$node" \
    node --input-type=module - "$hub_ipv6" <<'NODE'
import { createConnection } from 'node:net';

const host = process.argv[2];
const blocked = (port) => new Promise((resolve, reject) => {
  const socket = createConnection({ host, port });
  socket.setTimeout(2500, () => { socket.destroy(); resolve(); });
  socket.once('error', resolve);
  socket.once('connect', () => {
    socket.destroy();
    reject(new Error('Unexpected Core or Supervisor listener on the LAN'));
  });
});
await Promise.all([80, 19124].map(blocked));
console.log('PASS worker IPv6 cannot reach Core or Supervisor loopback listeners');
NODE
