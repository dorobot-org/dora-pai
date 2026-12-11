#!/usr/bin/env python3
"""Summarize a DORA-PAI test run from its exported logs."""

import argparse
import csv
import math
from collections import Counter
from datetime import datetime
from pathlib import Path


def read_metadata(path):
    try:
        contents = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return {}
    return dict(line.split("=", 1) for line in contents.splitlines() if "=" in line)


def read_rows(path):
    try:
        with path.open(encoding="utf-8", errors="replace", newline="") as log:
            reader = csv.DictReader(log, delimiter="\t")
            return [row for row in reader if None not in row and None not in row.values()]
    except FileNotFoundError:
        return []


def number(value):
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def readings(rows, field):
    return [value for row in rows if (value := number(row.get(field))) is not None]


def counter(value):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def work_issue(work, samples, metadata):
    workers = counter(metadata.get("workers"))
    interval = number(metadata.get("interval_s"))
    if not work or len(work) != len(samples) or not workers or not interval or interval < 2:
        return "工作日志缺失或采样配置无效"
    first = previous = None
    previous_time = None
    for index, (row, sample) in enumerate(zip(work, samples)):
        elapsed = number(sample.get("elapsed_s"))
        stamp = sample.get("utc")
        counts = [counter(value) for value in row.get("batches_per_worker", "").split(",")]
        if (elapsed is None or not stamp or stamp != row.get("utc")
                or elapsed != number(row.get("elapsed_s")) or len(counts) != workers
                or None in counts or sum(counts) != counter(sample.get("work_total"))):
            return f"第 {index + 1} 条工作日志与采样不一致"
        flag = sample.get("full_interval")
        if flag is not None and (flag not in {"0", "1"} or (index == 0 and flag != "0")
                                 or (0 < index < len(work) - 1 and flag != "1")):
            return f"第 {index + 1} 条采样的完整间隔标记无效"
        if previous is not None:
            if flag is None:
                # Older exports have no interval marker.
                full = (index < len(work) - 1 or round(elapsed - previous_time, 2) >= interval
                        or number(sample.get("work_per_s")) is not None)
            else:
                full = flag == "1"
            if any(new < old or (full and new == old) for old, new in zip(previous, counts)):
                return f"第 {index + 1} 条工作日志出现 worker 停滞或计数回退"
        if first is None:
            first = counts
        previous, previous_time = counts, elapsed
    if any(new <= old for old, new in zip(first, previous)):
        return "至少一个 worker 在整个采样范围内没有推进"
    return None


def duration(seconds):
    hours, remainder = divmod(int(seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours} 小时 {minutes:02d} 分 {seconds:02d} 秒"


def print_range(samples, field, label, unit="", divisor=1):
    values = readings(samples, field)
    if values:
        suffix = f" {unit}" if unit else ""
        current = number(samples[-1].get(field))
        latest = f"{current / divisor:.1f}{suffix}" if current is not None else "缺失"
        print(f"{label} {min(values) / divisor:.1f}–{max(values) / divisor:.1f}{suffix}"
              f"（最新 {latest}，有效 {len(values)}/{len(samples)}）")
    else:
        print(f"{label} 暂无有效读数")


def evidence_issues(run, metadata, completion, samples, events, minimum, gap_limit):
    issues = []
    inventory = read_metadata(run / "inventory.txt")
    boot_id = metadata.get("boot_id")
    if not boot_id or boot_id == "NA" or boot_id != inventory.get("boot_id"):
        issues.append("缺少一致的起始 boot ID")
    end_boot_id = completion.get("end_boot_id")
    if not end_boot_id or end_boot_id == "NA":
        issues.append("缺少结束 boot ID")
    elif end_boot_id != boot_id:
        issues.append("结束 boot ID 与起始 boot ID 不一致")
    end_utc = completion.get("end_utc", "")
    try:
        ended = datetime.strptime(end_utc, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        ended = None
    if ended is None or ended.isoformat(timespec="seconds") + "Z" != end_utc:
        issues.append("结束 UTC 缺失或格式无效")
    planned = number(metadata.get("duration_s"))
    loaded = number(completion.get("load_elapsed_s"))
    finished = number(completion.get("elapsed_s"))
    if planned is None or loaded is None or loaded < max(planned, minimum):
        issues.append("负载持续时间缺失或未达到目标")
    if not events or events[-1].get("level") != "INFO" or events[-1].get("message") != "测试结束，状态 pass":
        issues.append("缺少正常结束事件")

    if not samples or number(samples[-1].get("temp_mC")) is None:
        issues.append("末条采样缺少有效温度")
    times = [number(row.get("elapsed_s")) for row in samples]
    if (not times or any(value is None for value in times) or times[0] < 0
            or any(left > right for left, right in zip(times, times[1:]))
            or finished is None or times[-1] > finished or times[-1] < max(planned or 0, minimum)):
        issues.append("采样时间范围未覆盖目标或时间序列无效")
    else:
        valid = [value for row, value in zip(samples, times)
                 if row.get("utc") and number(row.get("temp_mC")) is not None
                 and number(row.get("work_total")) is not None]
        bounds = [0, *valid, finished]
        interval = number(metadata.get("interval_s"))
        allowed = gap_limit if gap_limit is not None else (interval or 0) * 3
        gap = max(right - left for left, right in zip(bounds, bounds[1:]))
        if not valid or allowed <= 0 or gap > allowed:
            issues.append(f"有效采样最大间隔 {gap:.2f} 秒，允许 {allowed:g} 秒")

    issue = work_issue(read_rows(run / "work.log"), samples, metadata)
    if issue:
        issues.append(issue)
    return issues


def summarize(run, minimum=None, gap_limit=None):
    metadata = read_metadata(run / "meta.txt")
    completion = read_metadata(run / "complete.txt")
    samples = read_rows(run / "samples.tsv")
    events = read_rows(run / "events.tsv")
    levels = Counter(event.get("level", "").strip().upper() for event in events)
    error_levels = {"ERROR", "FAIL", "FATAL", "CRITICAL"}
    warning_levels = {"WARN", "WARNING"}
    failures = sum(levels[level] for level in error_levels)
    warnings = sum(levels[level] for level in warning_levels)

    print(f"DORA-PAI 压测汇总  {run}")
    host = metadata.get("hostname") or metadata.get("host")
    if host:
        print(f"设备 {host}")
    if metadata.get("start_utc"):
        print(f"开始时间 {metadata['start_utc']}")
    if metadata.get("workers"):
        print(f"计划并发 {metadata['workers']} 个工作进程")
    elapsed = number(completion.get("elapsed_s"))
    if elapsed is None:
        elapsed = max(readings(samples + events, "elapsed_s"), default=None)
    target = number(metadata.get("duration_s"))
    elapsed_text = duration(elapsed) if elapsed is not None else "暂无记录"
    if target is not None:
        elapsed_text += f" / 计划 {duration(target)}"
    print(f"已运行 {elapsed_text}，采样 {len(samples)} 条")
    if samples:
        print(f"最新采样 {samples[-1].get('utc') or '时间缺失'}")
    print_range(samples, "temp_mC", "温度", "°C", 1000)
    print_range(samples, "cpu_khz", "CPU 频率", "MHz", 1000)
    print_range(samples, "load1", "1 分钟平均负载")
    print_range(samples, "mem_available_kib", "可用内存", "MiB", 1024)
    print_range(samples, "disk_free_kib", "可用磁盘", "MiB", 1024)
    print_range(samples, "work_per_s", "压测吞吐量", "工作单元/秒")
    total_work = readings(samples, "work_total")
    if total_work:
        print(f"累计工作量 {total_work[-1]:.0f} 工作单元")
    print(f"事件记录 {failures} 条错误，{warnings} 条警告")
    issues = [event for event in events
              if event.get("level", "").strip().upper() in error_levels | warning_levels]
    for event in issues[-10:]:
        print(f"  {event.get('utc', '')} {event['level']} {event.get('message', '')}")

    status = completion.get("status", "").strip().lower()
    if status == "fail" or failures:
        print("结论 压测出现错误" + ("，无结束记录" if not status else ""))
        return 1
    if minimum is not None:
        if status != "pass":
            print("结论 自动验收未通过，缺少正常完成状态")
            return 2
        problems = evidence_issues(run, metadata, completion, samples, events, minimum, gap_limit)
        if problems:
            for problem in problems:
                print(f"  {problem}")
            print("结论 自动验收未通过，时长或证据不足")
            return 2
        print("结论 CPU/内存压测完成，板端证据检查通过")
        return 0
    if status == "pass":
        print("结论 压测完成，脚本判定通过" + ("，有警告记录" if warnings else ""))
    elif status == "stopped":
        print("结论 压测提前停止")
    elif (run / "STOP").exists():
        print("结论 已请求提前停止，等待结束记录")
    elif status:
        print(f"结论 本次测试结束，状态为 {status}")
    else:
        print("结论 尚无结束记录")
    return 0


def main():
    parser = argparse.ArgumentParser(description="汇总 DORA-PAI 压测日志")
    parser.add_argument("run_dir", type=Path, help="包含压测日志的目录")
    parser.add_argument("--require-pass", type=int, metavar="SECONDS", help="验收板端压测，指定最短负载时长")
    parser.add_argument("--max-gap", type=int, metavar="SECONDS", help="允许的最大有效采样间隔，默认 3 倍采样周期")
    args = parser.parse_args()
    if not args.run_dir.is_dir():
        parser.error(f"日志目录不存在 {args.run_dir}")
    if args.require_pass is not None and args.require_pass <= 0:
        parser.error("--require-pass 必须为正秒数")
    if args.max_gap is not None and (args.max_gap <= 0 or args.require_pass is None):
        parser.error("--max-gap 必须为正秒数，并与 --require-pass 一起使用")
    return summarize(args.run_dir, args.require_pass, args.max_gap)


if __name__ == "__main__":
    raise SystemExit(main())
