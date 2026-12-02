#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
output=$(bash run.sh desktop-linux)
printf '%s\n' "$output"
for evidence in \
  'PASS stock local backend returns HTTP 200' \
  'PASS stock backend rejects relay with HTTP 420' \
  'PASS profiled backend serves File editor through the admitted relay with HTTP 200' \
  'PASS profiled backend rejects a separate peer with HTTP 420'
do
    grep -qxF "$evidence" <<< "$output"
done
