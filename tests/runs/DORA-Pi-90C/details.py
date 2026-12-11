import csv
import sys
import time
from pathlib import Path

if sys.argv[1] == "cool":
    sensors = sorted(Path("/sys/class/thermal").glob("thermal_zone*/temp"))
    target = int(sys.argv[2])
    assert len(sensors) == 6, sensors
    stable = 0
    for _ in range(144):
        highest = max(int(path.read_text()) for path in sensors)
        print(f"cooling_highest_mC={highest} target_mC={target}", flush=True)
        stable = stable + 1 if highest <= target else 0
        if stable == 3:
            break
        time.sleep(5)
    else:
        raise SystemExit(1)
    print("PAI_COOL_READY", flush=True)
    raise SystemExit(0)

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
    levels = []
    for line in Path("/proc/stat").read_text().splitlines():
        fields = line.split()
        if fields[0] in cpus:
            times = [int(value) for value in fields[1:9]]
            current[fields[0]] = (sum(times), times[3] + times[4])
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
    time.sleep(5)
