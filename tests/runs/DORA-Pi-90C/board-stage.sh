#!/bin/sh
set -eu
umask 077
cd "$1"
phase=$2 workers=$3 duration=$4
python3 -u details.py sample > "$phase-cpu.tsv" &
sampler=$!
cleanup() { kill "$sampler" 2>/dev/null || :; wait "$sampler" 2>/dev/null || :; }
trap cleanup EXIT
set +e
python3 -u main.py soak --output "$phase" --workers "$workers" --memory-mib 192 \
  --duration "$duration" --interval 5 --stop-temp 90 \
  --thermal-zone thermal_zone0:soc-thermal --thermal-zone thermal_zone1:bigcore-thermal \
  --thermal-zone thermal_zone2:little-core-thermal --thermal-zone thermal_zone3:ddr-thermal \
  --thermal-zone thermal_zone4:npu-thermal --thermal-zone thermal_zone5:gpu-thermal
status=$?
printf '%s\n' "$status" > "$phase-exit.txt"
printf 'PAI_STAGE_EXIT=%s\n' "$status"
exit "$status"
