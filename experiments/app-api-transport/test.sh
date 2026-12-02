#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

result=$(bash run.sh desktop-linux)
printf '%s\n' "$result"
for image in Mosquitto 'File editor'; do
  grep -Fxq "PASS $image: stock curl retrieves the mounted Unix-socket response" <<<"$result"
  grep -Fxq "PASS $image: embedded Bashio requires TCP for app options" <<<"$result"
  grep -Fxq "PASS $image: embedded Bashio reads app options via authenticated TCP" <<<"$result"
done
