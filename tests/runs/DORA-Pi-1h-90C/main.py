"""DORA-PAI Linux bring-up checks and CPU/memory soak test."""

import argparse
import csv
from datetime import datetime, timezone
import fcntl
import hashlib
import multiprocessing as mp
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import subprocess
import threading
import time


THERMAL = Path("/sys/class/thermal")
CPU = Path("/sys/devices/system/cpu")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
MIB = 1024 * 1024


def read(path, default="NA"):
    try:
        return path.read_bytes().decode(errors="replace").rstrip("\x00\n")
    except OSError:
        return default


def number(path):
    try:
        return int(read(path))
    except ValueError:
        return None


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def temperatures():
    sensors = {}
    for zone in sorted(THERMAL.glob("thermal_zone*")):
        value = number(zone / "temp")
        if value is not None and -40000 <= value <= 200000:
            sensors[f"{zone.name}:{read(zone / 'type')}"] = value
    return sensors


def memory_available():
    for line in read(Path("/proc/meminfo"), "").splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1])
    raise RuntimeError("无法读取 MemAvailable")


def inventory():
    return {
        "utc": utc(),
        "host": socket.gethostname(),
        "model": read(Path("/proc/device-tree/model")),
        "os_release": read(Path("/etc/os-release")),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "boot_id": read(BOOT_ID),
        "uptime_s": read(Path("/proc/uptime")).split()[0],
        "available_cpus": len(os.sched_getaffinity(0)),
        "memory_available_kib": memory_available(),
        "thermal_zones_mC": temperatures(),
    }


def workload(index, memory_mib, counter, stop):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    parent = mp.parent_process()
    if not parent.is_alive():
        return

    def stop_on_parent_exit():
        # The multiprocessing sentinel also becomes ready after SIGKILL.
        parent.join()
        os._exit(1)

    threading.Thread(target=stop_on_parent_exit, daemon=True).start()
    pattern = hashlib.sha256(str(index).encode()).digest()
    block = pattern * (memory_mib * MIB // len(pattern))
    expected = hashlib.sha256()
    chunk = pattern * (MIB // len(pattern))
    for _ in range(memory_mib):
        expected.update(chunk)
    expected = expected.digest()
    payload = b"dora-pai-soak"
    salt = index.to_bytes(4, "little")
    iterations = 100_000
    reference = hashlib.pbkdf2_hmac("sha256", payload, salt, iterations)
    completed = 0
    while not stop.value:
        if hashlib.pbkdf2_hmac("sha256", payload, salt, iterations) != reference:
            raise RuntimeError(f"worker {index}: CPU workload mismatch")
        if hashlib.sha256(block).digest() != expected:
            raise RuntimeError(f"worker {index}: memory workload mismatch")
        completed += 1
        counter.value = completed


def cpu_frequency():
    values = [number(path) for path in CPU.glob("cpufreq/policy*/scaling_cur_freq")]
    valid = [value for value in values if value is not None and value > 0]
    return round(sum(valid) / len(valid)) if valid else "NA"


def record(path, fields):
    with path.open("a", encoding="utf-8", newline="") as stream:
        csv.writer(stream, delimiter="\t", lineterminator="\n").writerow(fields)


def write_fields(path, fields):
    path.write_text("".join(f"{key}={value}\n" for key, value in fields.items()),
                    encoding="utf-8")


def signal_group(process, signum):
    try:
        os.killpg(process.pid, signum)
        return True
    except ProcessLookupError:
        return False


def await_group_exit(process, seconds):
    deadline = time.monotonic() + seconds
    while True:
        process.poll()
        if not signal_group(process, 0):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def guard(args):
    output = args.output.resolve()
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    events = output / "events.tsv"
    samples = output / "thermal.tsv"
    record(events, ("utc", "level", "message"))
    record(samples, ("utc", "temp_mC", "thermal_zones"))
    zones = set(args.thermal_zone)
    boot_id = read(BOOT_ID)
    write_fields(output / "meta.txt", {
        "start_utc": utc(), "boot_id": boot_id, "stop_temp_c": args.stop_temp,
        "thermal_zones": ",".join(sorted(zones)),
    })

    def log(level, message, stamp=None):
        stamp = stamp or utc()
        record(events, (stamp, level, message))
        print(f"{stamp} {level} {message}", flush=True)

    stop_requested = False

    def request_stop(_signum, _frame):
        nonlocal stop_requested
        stop_requested = True

    previous = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    process = None
    status = "fail"
    missing_since = None
    cleanup = "not_started"
    terminal_sample = None
    terminal_events = []
    try:
        while True:
            if stop_requested or (missing_since is None and (output / "STOP").exists()):
                status = "stopped"
                terminal_events.append(("WARN", "收到停测请求"))
                break
            sensors = temperatures()
            missing = zones.difference(sensors)
            hottest = max(zones.intersection(sensors), key=sensors.__getitem__, default=None)
            measured = sensors[hottest] if hottest is not None else None
            sample = (utc(), measured if not missing else "NA",
                      ",".join(f"{key}={value}" for key, value in sensors.items()))
            if measured is not None and measured >= args.stop_temp * 1000:
                terminal_sample = sample
                raise RuntimeError(f"{hottest} 温度 {measured / 1000:.1f} °C 达到停测阈值")
            if missing:
                now = time.monotonic()
                if process is None or (missing_since is not None and now - missing_since >= 6):
                    terminal_sample = sample
                    raise RuntimeError(f"温控热区不可用 {', '.join(sorted(missing))}")
                if missing_since is None:
                    missing_since = now
                    terminal_events.append((
                        "WARN", f"温控热区暂时不可用 {', '.join(sorted(missing))}", sample[0],
                    ))
            else:
                missing_since = None
                record(samples, sample)
            if process is None:
                with (output / "driver.log").open("w", encoding="utf-8") as stream:
                    process = subprocess.Popen(args.driver, stdin=subprocess.DEVNULL,
                                               stdout=stream, stderr=subprocess.STDOUT,
                                               start_new_session=True)
                log("INFO", f"启动业务驱动，进程组 {process.pid}")
            elif process.poll() is not None:
                if process.returncode != 0 or missing:
                    if missing:
                        terminal_sample = sample
                    raise RuntimeError(f"业务驱动异常结束或结束时缺少热区，退出码 {process.returncode}")
                # A STOP file may have arrived during thermal loss or final sampling.
                if stop_requested or (output / "STOP").exists():
                    status = "stopped"
                    terminal_events.append(("WARN", "收到停测请求"))
                    break
                status = "pass"
                break
            time.sleep(2)
    except (OSError, RuntimeError) as error:
        terminal_events.append(("ERROR", str(error)))
    finally:
        if process is not None:
            if signal_group(process, signal.SIGTERM) and status == "pass":
                status = "fail"
                terminal_events.append(("ERROR", "业务驱动已退出但进程组中仍有进程"))
            cleanup = "terminated"
            if not await_group_exit(process, 5):
                signal_group(process, signal.SIGKILL)
                cleanup = "killed" if await_group_exit(process, 2) else "group_present"
                status = "fail"
                terminal_events.append(("ERROR", f"进程组未在宽限内退出，清理结果 {cleanup}"))
        if terminal_sample is not None:
            record(samples, terminal_sample)
        for event in terminal_events:
            log(*event)
        log("INFO", f"温控监护结束，状态 {status}，清理结果 {cleanup}")
        completion = output / ".complete.tmp"
        write_fields(completion, {
            "status": status, "end_utc": utc(), "start_boot_id": boot_id, "end_boot_id": read(BOOT_ID),
            "driver_exit_code": process.returncode if process is not None else "NA",
            "process_group": process.pid if process is not None else "NA",
            "cleanup": cleanup,
        })
        completion.replace(output / "complete.txt")
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return {"pass": 0, "fail": 1, "stopped": 2}[status]


def run(args, info):
    output = args.output.resolve()
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    write_fields(output / "inventory.txt", info)
    start = time.monotonic()
    start_utc = utc()
    expected_sensors = set(args.thermal_zone or info["thermal_zones_mC"])
    write_fields(output / "meta.txt", {
        "start_utc": start_utc, "host": info["host"], "boot_id": info["boot_id"],
        "duration_s": args.duration, "interval_s": args.interval, "workers": args.workers,
        "memory_mib_per_worker": args.memory_mib, "stop_temp_c": args.stop_temp,
        "thermal_zones": ",".join(sorted(expected_sensors)),
    })
    record(output / "events.tsv", ("utc", "elapsed_s", "level", "message"))
    record(output / "samples.tsv", (
        "utc", "elapsed_s", "temp_mC", "load1", "mem_available_kib", "cpu_khz",
        "disk_free_kib", "trial_workers", "work_total", "work_per_s", "temp_zones",
        "full_interval",
    ))
    record(output / "work.log", ("utc", "elapsed_s", "batches_per_worker"))

    def log(level, message, stamp=None, elapsed=None):
        stamp = stamp or utc()
        if elapsed is None:
            elapsed = round(time.monotonic() - start, 2)
        record(output / "events.tsv", (stamp, elapsed, level, message))
        print(f"{stamp} {level} {message}", flush=True)

    ctx = mp.get_context("spawn")
    # The parent owns the stop flag and each worker owns its counter.
    # Lock-free values let cleanup proceed even if a worker is killed.
    stop = ctx.RawValue("b", False)
    counters = [ctx.RawValue("Q", 0) for _ in range(args.workers)]
    processes = []
    received_signal = None

    def request_stop(signum, _frame):
        nonlocal received_signal
        received_signal = signum

    previous_handlers = {sig: signal.signal(sig, request_stop)
                         for sig in (signal.SIGINT, signal.SIGTERM)}
    status = "fail"
    last_sample = start
    previous = None
    lost_since = None
    start_load = None
    terminal_sample = terminal_work = None
    terminal_events = []
    try:
        sensors = temperatures()
        missing = expected_sensors.difference(sensors)
        if missing or not expected_sensors:
            raise RuntimeError(f"启动前缺少温控热区 {', '.join(sorted(missing)) or '无可用热区'}")
        hottest = max(expected_sensors, key=sensors.__getitem__)
        if sensors[hottest] >= args.stop_temp * 1000:
            raise RuntimeError(f"启动前 {hottest} 温度 {sensors[hottest] / 1000:.1f} °C 达到停测阈值")
        if args.workers * args.memory_mib * 1024 > memory_available() // 4:
            raise RuntimeError("工作进程缓冲区超过当前可用内存的 25%")
        if shutil.disk_usage(output).free < 64 * MIB:
            raise RuntimeError("日志分区剩余空间低于 64 MiB")
        log("INFO", f"启动 {args.workers} 个工作进程，计划运行 {args.duration} 秒")
        for index, counter in enumerate(counters):
            process = ctx.Process(target=workload, args=(index, args.memory_mib, counter, stop))
            process.start()
            processes.append(process)
        start_load = time.monotonic()
        deadline = start_load + args.duration
        while True:
            now = time.monotonic()
            done = now >= deadline
            if received_signal is not None or (lost_since is None and (output / "STOP").exists()):
                status = "stopped"
                terminal_events.append(("WARN", "收到停止请求"))
                break

            sensors = temperatures()
            hottest = max(expected_sensors.intersection(sensors), key=sensors.__getitem__, default=None)
            highest = sensors[hottest] if hottest is not None else None
            missing = expected_sensors.difference(sensors)
            loss_started = bool(missing) and lost_since is None
            if loss_started:
                lost_since = now
            elif not missing:
                lost_since = None

            elapsed = round(now - start, 2)
            full_interval = previous is not None and now - last_sample >= args.interval
            hot = highest is not None and highest >= args.stop_temp * 1000
            loss_requires_stop = lost_since is not None and (done or now - lost_since >= 6)
            if hot or loss_requires_stop:
                stop.value = True
                # Keep the stop evidence without querying or writing to disk.
                stamp = utc()
                counts = [counter.value for counter in counters]
                terminal_sample = (
                    stamp, elapsed, highest if not missing else "NA",
                    "NA", "NA", "NA", "NA", "NA", sum(counts), "NA",
                    ",".join(f"{key}={value}" for key, value in sensors.items()) or "NA",
                    int(full_interval),
                )
                terminal_work = (stamp, elapsed, ",".join(map(str, counts)))
                if hot:
                    raise RuntimeError(f"{hottest} 温度 {highest / 1000:.1f} °C 达到停测阈值")
                raise RuntimeError(f"温度读数持续不可用 {', '.join(sorted(missing))}")
            if loss_started:
                terminal_events.append((
                    "WARN", f"温度读数暂时不可用 {', '.join(sorted(missing))}", utc(), elapsed,
                ))

            # A stalled log or disk query must not interrupt the loss countdown.
            if not missing and (previous is None or done or full_interval):
                counts = [counter.value for counter in counters]
                rate = "NA"
                if full_interval:
                    rate = round((sum(counts) - sum(previous)) / (now - last_sample), 2)
                free = shutil.disk_usage(output).free
                stamp = utc()
                record(output / "samples.tsv", (
                    stamp, elapsed, highest if highest is not None and not missing else "NA",
                    os.getloadavg()[0], memory_available(), cpu_frequency(), free // 1024,
                    sum(process.is_alive() for process in processes), sum(counts), rate,
                    ",".join(f"{key}={value}" for key, value in sensors.items()) or "NA",
                    int(full_interval),
                ))
                record(output / "work.log", (stamp, elapsed, ",".join(map(str, counts))))
                if free < 64 * MIB:
                    raise RuntimeError("日志分区剩余空间低于 64 MiB")
                if full_interval:
                    stalled = [i for i, (old, new) in enumerate(zip(previous, counts)) if new <= old]
                    if stalled:
                        raise RuntimeError(f"采样区间内工作进程 {stalled} 的批次数未增加")
                last_sample, previous = now, counts
            for index, process in enumerate(processes):
                if process.exitcode is not None:
                    raise RuntimeError(f"工作进程 {index} 提前退出，退出码 {process.exitcode}")
            if done:
                # A STOP file may have arrived during thermal loss or final sampling.
                if received_signal is not None or (output / "STOP").exists():
                    status = "stopped"
                    terminal_events.append(("WARN", "收到停止请求"))
                    break
                if any(counter.value == 0 for counter in counters):
                    raise RuntimeError("至少一个工作进程未完成任务")
                status = "pass"
                break
            next_check = lost_since + 6 if lost_since is not None else last_sample + args.interval
            time.sleep(max(0, min(2, next_check - now, deadline - now)))
    except (OSError, RuntimeError) as error:
        terminal_events.append(("ERROR", str(error)))
    finally:
        ended = time.monotonic()
        stop.value = True
        join_deadline = time.monotonic() + 5
        for process in processes:
            process.join(timeout=max(0, join_deadline - time.monotonic()))
        for process in processes:
            if process.is_alive():
                process.terminate()
                status = "fail"
        for index, process in enumerate(processes):
            process.join(timeout=1)
            if process.is_alive():
                process.kill()
                process.join(timeout=1)
            if process.exitcode != 0:
                status = "fail"
                terminal_events.append(("ERROR", f"工作进程 {index} 退出码 {process.exitcode}"))
        if terminal_sample is not None:
            record(output / "samples.tsv", terminal_sample)
            record(output / "work.log", terminal_work)
        for event in terminal_events:
            log(*event)
        log("INFO", f"测试结束，状态 {status}")
        completion = output / ".complete.tmp"
        write_fields(completion, {
            "status": status, "elapsed_s": round(ended - start, 2),
            "load_elapsed_s": round(ended - start_load, 2) if start_load is not None else 0,
            "end_utc": utc(), "end_boot_id": read(BOOT_ID),
        })
        completion.replace(output / "complete.txt")
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
    return {"pass": 0, "fail": 1, "stopped": 2}[status]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe", help="检查板卡系统和温度传感器")
    soak = commands.add_parser("soak", help="持续施加 CPU 和内存负载")
    soak.add_argument("--output", type=Path, required=True)
    soak.add_argument("--duration", type=int, default=172800, help="运行时长，秒")
    soak.add_argument("--interval", type=int, default=30, help="记录间隔，秒，最少 2 秒")
    soak.add_argument("--workers", type=int, help="工作进程数，默认约占可用 CPU 的 75%%")
    soak.add_argument("--memory-mib", type=int, default=16, help="每个进程的缓冲区，MiB")
    soak.add_argument("--stop-temp", type=float, default=85, help="停测温度，摄氏度，本轮诊断最高 90")
    soak.add_argument("--thermal-zone", action="append", help="温控热区，使用 probe 的编号:类型，可重复")
    monitor = commands.add_parser("guard", help="监控温度并在停测时结束 DORA 业务驱动的进程组")
    monitor.add_argument("--output", type=Path, required=True)
    monitor.add_argument("--stop-temp", type=float, required=True)
    monitor.add_argument("--thermal-zone", action="append", required=True)
    monitor.add_argument("driver", nargs=argparse.REMAINDER, help="-- 后提供业务驱动命令与参数")
    args = parser.parse_args()
    max_stop_temp = 90 if args.command == "soak" else 85
    if args.command != "probe" and not 0 < args.stop_temp <= max_stop_temp:
        parser.error(f"停测温度必须大于 0 °C 且不超过 {max_stop_temp} °C")
    if platform.system() != "Linux":
        parser.error("请在 DORA-PAI 的 Linux 系统上运行")
    try:
        if args.command == "guard":
            if args.driver[:1] == ["--"]:
                args.driver = args.driver[1:]
            if not args.driver:
                parser.error("请在 -- 后提供业务驱动命令")
            return guard(args)
        info = inventory()
        if args.command == "probe":
            for key, value in info.items():
                print(f"{key}={value}")
            return 0 if info["thermal_zones_mC"] else 1

        cpus = info["available_cpus"]
        if args.workers is None:
            args.workers = max(1, cpus * 3 // 4)
        if not (2 <= args.interval <= args.duration and 1 <= args.workers <= cpus
                and args.memory_mib >= 1):
            parser.error("请检查时长、采样间隔、进程数和缓冲区大小")
        with (Path.home() / ".dora-pai-soak.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                parser.error("当前账号下已有压测运行")
            return run(args, info)
    except (OSError, RuntimeError) as error:
        parser.exit(1, f"ERROR {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
