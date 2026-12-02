#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT
for command in uname hostname ip docker; do
    cat > "$temporary/$command" <<'SHIM'
#!/usr/bin/env bash
case "${0##*/}" in
    uname) printf 'Linux\n' ;;
    hostname) printf 'hf-test-manager\n' ;;
    ip) printf 'inet 10.0.14.70/24\n' ;;
    docker)
        [[ -z "${DOCKER_CONTEXT:-}" && -z "${DOCKER_HOST:-}" ]] || exit 9
        printf '%s\n' "$*" >> "$SHIM_CALLS"
        case "$*" in
            *Swarm.LocalNodeState*) printf 'active true linux\n' ;;
            *ManagerStatus.Addr*) printf '10.0.14.70:2377\n' ;;
            *Status.Addr*) printf '10.0.14.71\n' ;;
            *'node ls'*) printf 'hf-test-manager\nhf-test-worker\n' ;;
            *) exit 3 ;;
        esac
        ;;
esac
SHIM
    chmod +x "$temporary/$command"
done
export PATH="$temporary:$PATH" SHIM_CALLS="$temporary/calls"
export DOCKER_CONTEXT=foreign DOCKER_HOST=tcp://not-a-lab-engine.invalid:2375
touch "$SHIM_CALLS"
# A different host and wrong network identity must fail before consulting Engine.
if bash "$here/guest.sh" preflight manager 00000aaa hf-wrong 10.0.14.70 hf-test-worker 10.0.14.71; then
    exit 1
fi
if bash "$here/guest.sh" preflight manager 00000aaa hf-test-manager 10.0.14.72 hf-test-worker 10.0.14.71; then
    exit 1
fi
test ! -s "$SHIM_CALLS"
bash "$here/guest.sh" preflight manager 00000aaa hf-test-manager 10.0.14.70 hf-test-worker 10.0.14.71
grep -qF -- '--host unix:///var/run/docker.sock' "$SHIM_CALLS"
printf 'PASS exact guest guard and explicit local Engine verification\n'
