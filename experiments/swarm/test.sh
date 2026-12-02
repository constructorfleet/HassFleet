#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# An existing but unauthorized engine context must be rejected before Docker is called.
cat > "$tmp/docker" <<'MOCK'
#!/usr/bin/env bash
touch "$HASSFLEET_DOCKER_CALLED"
exit 71
MOCK
chmod +x "$tmp/docker"
export PATH="$tmp:$PATH"
export HASSFLEET_DOCKER_CALLED="$tmp/called"
set +e
error=$(bash run.sh production 2>&1)
status=$?
set -e
if [[ "$status" != 2 || "$error" != *desktop-linux* || -e "$tmp/called" ]]; then
    printf 'Expected the lab context guard to reject the input before Docker; got %s: %s\n' "$status" "$error" >&2
    exit 1
fi
printf '%s\n' 'PASS: explicit local Docker Desktop context required'
