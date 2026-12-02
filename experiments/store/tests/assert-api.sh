#!/usr/bin/env bash
set -euo pipefail
docker --context desktop-linux exec hassfleet-store-core sh -eu -c '
  endpoint=http://hassfleet-store-supervisor:8080
  status() {
    curl -sS -o /dev/null -w "%{http_code}" "$@"
  }
  check() {
    label=$1
    expected=$2
    shift 2
    actual=$(status "$@")
    printf "%s %s\n" "$label" "$actual"
    test "$actual" = "$expected"
  }
  check "GET /store bearer missing" 401 "$endpoint/store"
  check "GET /store bearer invalid" 401 -H "Authorization: Bearer incorrect" "$endpoint/store"
  check "GET /store bearer valid" 200 -H "Authorization: Bearer $SUPERVISOR_TOKEN" "$endpoint/store"
  check "POST Mosquitto install bearer valid" 501 -H "Authorization: Bearer $SUPERVISOR_TOKEN" \
    -X POST "$endpoint/store/addons/core_mosquitto/install"
'
