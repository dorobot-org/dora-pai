import csv
import sys
import time
from pathlib import Path

cpus = sorted(path.name for path in Path("/sys/devices/system/cpu").glob("cpu[0-9]*"))
freqs = sorted(Path("/sys/devices/system/cpu/cpufreq").glob("policy*/scaling_cur_freq"))
coolers = sorted(Path("/sys/class/thermal").glob("cooling_device*/cur_state"))
writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
writer.writerow(["monotonic_s", *[name + "_busy_pct" for name in cpus],
                 *[item.parent.name + "_khz" for item in freqs],
                 *[item.parent.name + "_state" for item in coolers]])
previous = {}
while True:
    current = {}
    for line in Path("/proc/stat").read_text().splitlines():
        fields = line.split()
        if fields[0] in cpus:
            ticks = [int(value) for value in fields[1:9]]
            current[fields[0]] = (sum(ticks), ticks[3] + ticks[4])
    levels = []
    for name in cpus:
        if name not in previous or name not in current or current[name][0] == previous[name][0]:
            levels.append("NA")
        else:
            total = current[name][0] - previous[name][0]
            idle = current[name][1] - previous[name][1]
            levels.append(round(100 * (total - idle) / total, 1))
    writer.writerow([round(time.monotonic(), 3), *levels,
                     *[item.read_text().strip() for item in (*freqs, *coolers)]])
    sys.stdout.flush()
    previous = current
    time.sleep(10)
