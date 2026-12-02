#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

set +e
result=$(bash run.sh /no-such-config 2>&1)
status=$?
set -e
[[ "$status" == 2 && "$result" == *'readable lab SSH config'* ]]
printf 'PASS unreadable lab configuration rejected\n'
