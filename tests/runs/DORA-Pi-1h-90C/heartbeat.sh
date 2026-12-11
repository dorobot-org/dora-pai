#!/bin/sh
set -eu
cd "$1"
unit=$2
boot=$(cat /proc/sys/kernel/random/boot_id)
board_utc=$(date -u +%FT%TZ)
uptime=$(cut -d ' ' -f 1 /proc/uptime)
unit_state=$(systemctl is-active "$unit" || :)
run_status=running
if [ -f soak/complete.txt ]; then run_status=$(sed -n 's/^status=//p' soak/complete.txt); fi
if [ -f board-exit.txt ]; then exit_code=$(cat board-exit.txt); else exit_code=NA; fi
sample='NA|NA|NA'
if [ -f soak/samples.tsv ]; then
  sample=$(awk -F '\t' 'NR>1 {line=$1 "|" $2 "|" $3} END {print line ? line : "NA|NA|NA"}' soak/samples.tsv)
fi
printf 'PAI_HEARTBEAT|%s|%s|%s|%s|%s|%s|%s\n' "$boot" "$board_utc" "$uptime" "$unit_state" "$run_status" "$exit_code" "$sample"
