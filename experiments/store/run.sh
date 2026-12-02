#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
docker=(docker --context desktop-linux)
"${docker[@]}" context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' |
  grep -qxF "unix://$HOME/.docker/run/docker.sock"
"${docker[@]}" info --format '{{.OperatingSystem}}' | grep -qxF 'Docker Desktop'
prefix=hassfleet-store
image=ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
label=org.hassfleet.experiment=stock-store
read_token() {
  cat scratch/token
}
docker_label() {
  "${docker[@]}" inspect --format "{{index .Config.Labels \"org.hassfleet.experiment\"}}" "$1" 2>/dev/null
}
case "${1:-}" in
  core)
    for suffix in core supervisor web net config; do
      if "${docker[@]}" inspect "$prefix-$suffix" >/dev/null 2>&1; then
        printf 'A Docker object named %s already exists. Inspect it before retrying.\n' "$prefix-$suffix" >&2
        exit 1
      fi
    done
    umask 077
    mkdir -p scratch
    openssl rand -hex 32 > scratch/token
    "${docker[@]}" network create --internal --label "$label" "$prefix-net" >/dev/null
    "${docker[@]}" volume create --label "$label" "$prefix-config" >/dev/null
    # A second network permits the loopback-published frontend to be reached on Desktop.
    "${docker[@]}" network create --label "$label" "$prefix-web" >/dev/null
    "${docker[@]}" run -d --pull never --label "$label" --name "$prefix-core" \
      --network "$prefix-web" --publish 127.0.0.1:18123:80 \
      --mount "type=volume,source=$prefix-config,target=/config" \
      --env "SUPERVISOR=$prefix-supervisor:8080" --env "SUPERVISOR_TOKEN=$(read_token)" \
      "$image" >/dev/null
    "${docker[@]}" network connect "$prefix-net" "$prefix-core"
    ;;
  supervisor)
    "${docker[@]}" run -d --pull never --label "$label" --name "$prefix-supervisor" \
      --network "$prefix-net" --read-only --cap-drop ALL --security-opt no-new-privileges \
      --user 65534:65534 --env "SUPERVISOR_TOKEN=$(read_token)" \
      --mount "type=bind,source=$PWD/fixtures,target=/poc/fixtures,readonly" \
      --mount "type=bind,source=$PWD/supervisor.py,target=/poc/supervisor.py,readonly" \
      --entrypoint python "$image" -B /poc/supervisor.py >/dev/null
    ;;
  cleanup)
    for suffix in supervisor core; do
      name="$prefix-$suffix"
      if [[ "$(docker_label "$name")" == stock-store ]]; then
        "${docker[@]}" rm -f "$name" >/dev/null
      fi
    done
    for suffix in web net; do
      name="$prefix-$suffix"
      if [[ "$("${docker[@]}" network inspect --format '{{index .Labels "org.hassfleet.experiment"}}' "$name" 2>/dev/null)" == stock-store ]]; then
        "${docker[@]}" network rm "$name" >/dev/null
      fi
    done
    if [[ "$("${docker[@]}" volume inspect --format '{{index .Labels "org.hassfleet.experiment"}}' "$prefix-config" 2>/dev/null)" == stock-store ]]; then
      "${docker[@]}" volume rm "$prefix-config" >/dev/null
    fi
    rm -f scratch/token
    ;;
  *)
    printf 'Usage: %s {core|supervisor|cleanup}\n' "$0" >&2
    exit 2
    ;;
esac
