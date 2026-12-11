# DORA-Pi 温控与性能曲线

DORA-Pi（`rp-rk3576`）以 USB ADB 接入。每 worker 使用 192 MiB，采样间隔 5 秒，每档最多 600 秒。**90°C 是本轮自动停测线，85°C 是温控观察线**。内核的原有温控配置保持开启。本轮使用独立的诊断脚本，调整了 `soak` 参数允许的上限。 [执行参数](board-stage.sh) · [诊断脚本改动](thermal-diagnostic.patch)

| 档位 | 实测结果 | 85°C 附近的现象 | 数据 |
| --- | --- | --- | --- |
| 4 worker | 完成 600.01 秒，通过短压验收。最高读数 84.999°C，完成 9,370 批。末段 5 分钟温差 4.6°C，热稳态未确认。 | 约第 540 秒首次采到 CPU 温控状态介入。大核频率最低约 2.02 GHz，介入前后吞吐中位数为 15.79 和 15.19 批／秒。 | [曲线](four-workers-curve.png) · [验收报告](four-workers-report.txt) · [温度](four-workers-samples.tsv) · [各核频率与温控状态](four-workers-cpu.tsv) |
| 6 worker | 完成 600.01 秒，通过短压验收。最高读数 82.23°C，完成 11,601 批。末段 5 分钟温差 2.77°C，热稳态未确认。 | 约第 145 秒首次采到 CPU 温控状态介入。峰值低于 85°C，介入前后吞吐中位数为 20.79 和 18.99 批／秒，下降约 8.7%。 | [曲线](six-workers-curve.png) · [验收报告](six-workers-report.txt) · [温度](six-workers-samples.tsv) · [各核频率与温控状态](six-workers-cpu.tsv) |
| 8 worker | 完成 600.01 秒，通过短压验收。最高读数 81.31°C，完成 13,557 批。末段 5 分钟最高热区温差 0.92°C。 | 约第 65 秒首次采到 CPU 温控状态介入。小核最低 1.42 GHz，大核最低 1.80 GHz。介入前后吞吐中位数为 25.79 和 21.99 批／秒，下降约 14.7%。 | [曲线](eight-workers-curve.png) · [验收报告](eight-workers-report.txt) · [温度](eight-workers-samples.tsv) · [各核频率与温控状态](eight-workers-cpu.tsv) |

曲线的虚线标出 90°C 停测线，点线标出 85°C 观察线，浅色阴影表示采样时 CPU 温控状态已介入。热区读数和温控状态独立采样，时间可相差一个采样周期。

三档均跑满并通过短压验收。8 worker 在本次 10 分钟窗口内，靠温控降频使末段温度趋稳。该结论适用于本次散热配置和测试时长。
