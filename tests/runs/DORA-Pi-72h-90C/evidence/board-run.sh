#!/bin/sh
set -eu
umask 077
cd "$1"
exec >> board-console.log 2>&1
python3 -u cpu-sampler.py > cpu-detail.tsv &
sampler=$!
cleanup() { kill "$sampler" 2>/dev/null || :; wait "$sampler" 2>/dev/null || :; }
trap cleanup EXIT
set +e
python3 -u main.py soak --output soak --workers 8 --memory-mib 192 \
  --duration 259200 --interval 30 --stop-temp 90 \
  --thermal-zone thermal_zone0:soc-thermal --thermal-zone thermal_zone1:bigcore-thermal \
  --thermal-zone thermal_zone2:little-core-thermal --thermal-zone thermal_zone3:ddr-thermal \
  --thermal-zone thermal_zone4:npu-thermal --thermal-zone thermal_zone5:gpu-thermal
status=$?
printf '%s\n' "$status" > .board-exit.tmp
mv .board-exit.tmp board-exit.txt
exit "$status"
