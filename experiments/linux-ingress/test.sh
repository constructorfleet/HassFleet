#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export PATH="$tmp:$PATH" MOCK_ENGINE_LOG="$tmp/engine"
export DOCKER_HOST=tcp://unrelated.example:2375 DOCKER_CONTEXT=unrelated
export DOCKER_TLS_VERIFY=1 DOCKER_CERT_PATH=/unrelated
cat > "$tmp/uname" <<'MOCK'
#!/usr/bin/env bash
printf '%s\n' Linux
MOCK
cat > "$tmp/hostname" <<'MOCK'
#!/usr/bin/env bash
printf '%s\n' "${MOCK_HOST:-manager}"
MOCK
cat > "$tmp/ip" <<'MOCK'
#!/usr/bin/env bash
printf '%s\n' '2: ens18 inet 192.0.2.10/24 brd 192.0.2.255 scope global ens18'
MOCK
cat > "$tmp/docker" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "$MOCK_ENGINE_LOG"
[[ "$1 $2" == '--host unix:///var/run/docker.sock' ]]
[[ ! -v DOCKER_HOST && ! -v DOCKER_CONTEXT && ! -v DOCKER_TLS_VERIFY && ! -v DOCKER_CERT_PATH ]]
shift 2
case "$*" in
    "info --format {{.Swarm.LocalNodeState}} {{.Swarm.ControlAvailable}} {{.OSType}}") printf '%s\n' 'active true linux' ;;
    "version --format {{.Server.Version}}") printf '%s\n' "${MOCK_ENGINE_VERSION:-29.0.4}" ;;
    "node inspect manager --format {{.ManagerStatus.Addr}}") printf '%s\n' '192.0.2.10:2377' ;;
    "node inspect worker --format {{.Status.Addr}} {{.Status.State}}") printf '%s\n' '192.0.2.11 ready' ;;
    "node ls --format {{.Hostname}}") printf '%s\n' manager worker ${MOCK_EXTRA_NODE:-} ;;
    *) exit 63 ;;
esac
MOCK
chmod +x "$tmp"/{uname,hostname,ip,docker}

invoke() {
    bash guest.sh "$1" manager ab12cd34 manager "$2" worker 192.0.2.11
}
deny() {
    local expected=$1
    shift
    local result
    if result=$("$@" 2>&1); then
        printf 'Expected rejection containing %s\n' "$expected" >&2
        return 1
    fi
    grep -Fiq "$expected" <<< "$result"
}
deny 'lab guest name' env MOCK_HOST=unrelated bash guest.sh preflight manager ab12cd34 manager 192.0.2.10 worker 192.0.2.11
deny 'assigned IPv4 address' invoke preflight 192.0.2.20
[[ ! -e "$MOCK_ENGINE_LOG" ]]
printf '%s\n' 'PASS host and IP mismatches reject before contacting Docker'

deny 'Docker Engine 28' env MOCK_ENGINE_VERSION=27.5.1 bash guest.sh preflight manager ab12cd34 manager 192.0.2.10 worker 192.0.2.11
deny 'exactly the two assigned' env MOCK_EXTRA_NODE=extra bash guest.sh preflight manager ab12cd34 manager 192.0.2.10 worker 192.0.2.11
invoke preflight 192.0.2.10
grep -Eq '^--host unix:///var/run/docker.sock info ' "$MOCK_ENGINE_LOG"
printf '%s\n' 'PASS exact topology and recent local-only Engine are required'
