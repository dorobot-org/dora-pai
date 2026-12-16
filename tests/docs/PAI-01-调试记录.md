# DORA-Pi 实板测试记录

DORA-Pi 实板压测。设备树型号为 `rp-rk3576`，板端主机名为 `ubuntu2404`。

## 连接方式

**左边接 ADB，右边接调试串口。** 左右按 PAI-01 实测时的摆放方向区分。用 USB 数据线将板卡接到 Linux 主机，在主机上运行 `lsusb` 核对接口。

| 板端接口 | 主机识别结果 | 连接命令 | 退出方式 |
| --- | --- | --- | --- |
| 左边 · USB ADB | Rockchip `2207:0006` | `adb -s 4b23e55b980fe0c0 shell` | 输入 `exit` |
| 右边 · CH340 调试串口 | CH340 `1a86:7523` | `busybox microcom -s 115200 /dev/ttyUSB0` | 按 `Ctrl+X` |

- **ADB** 接入后先运行 `adb devices -l`，确认序列号后的状态为 `device`。表中序列号属于 PAI-01，换板时使用实际序列号。
- **串口** 接入后运行 `ls /dev/ttyUSB*`，按实际设备名连接，波特率为 `115200`。连接后按回车显示提示符。只接串口时，`adb devices -l` 不会列出这块板子。

两种方式实测均可进入板端 `root` 终端（UID 0），未提示密码。

## 90°C 温控诊断

各档每 worker 使用 192 MiB，按 5 秒间隔采集温度、各核利用率、频率和吞吐。**90°C 为自动停测线，85°C 为观察线**。板载温控保持开启。曲线中的浅色阴影表示采样时 CPU 温控状态已介入。

### 4 worker

负载持续 600.01 秒，完成 9,370 批，最高读数 84.999°C。四个大核持续忙碌，约第 540 秒首次采到 CPU 温控状态介入。大核频率由 2.21 GHz 降到约 2.02 GHz，介入前后吞吐中位数分别为 15.79 和 15.19 批／秒。

这档跑满 10 分钟并通过短压验收。最后 5 分钟最高热区温差为 4.6°C，尚未确认热稳态。 [验收报告](../runs/DORA-Pi-90C/four-workers-report.txt) · [温度采样](../runs/DORA-Pi-90C/four-workers-samples.tsv) · [各核频率及温控状态](../runs/DORA-Pi-90C/four-workers-cpu.tsv)

![4 worker 温度、频率与吞吐曲线](../runs/DORA-Pi-90C/four-workers-curve.png)

### 6 worker

负载持续 600.01 秒，完成 11,601 批，最高读数 82.23°C。约第 145 秒首次采到 CPU 温控状态介入，介入前后吞吐中位数分别为 20.79 和 18.99 批／秒，下降约 8.7%。

这档跑满 10 分钟并通过短压验收，温度低于 85°C，但已经观察到降频。最后 5 分钟最高热区温差为 2.77°C，尚未确认热稳态。 [验收报告](../runs/DORA-Pi-90C/six-workers-report.txt) · [温度采样](../runs/DORA-Pi-90C/six-workers-samples.tsv) · [各核频率及温控状态](../runs/DORA-Pi-90C/six-workers-cpu.tsv)

![6 worker 温度、频率与吞吐曲线](../runs/DORA-Pi-90C/six-workers-curve.png)

### 8 worker

负载持续 600.01 秒，完成 13,557 批，最高读数 81.31°C。八核持续接近满载，约第 65 秒首次采到 CPU 温控状态介入。小核和大核频率最低分别为 1.42 GHz 和 1.80 GHz。介入前后吞吐中位数分别为 25.79 和 21.99 批／秒，下降约 14.7%。

这档跑满 10 分钟并通过短压验收。最后 5 分钟最高热区温差为 0.92°C，温度已趋稳，持续吞吐伴随降频。 [验收报告](../runs/DORA-Pi-90C/eight-workers-report.txt) · [温度采样](../runs/DORA-Pi-90C/eight-workers-samples.tsv) · [各核频率及温控状态](../runs/DORA-Pi-90C/eight-workers-cpu.tsv)

![8 worker 温度、频率与吞吐曲线](../runs/DORA-Pi-90C/eight-workers-curve.png)

### 结论

三档均跑满并通过短压验收，均低于 90°C 自动停测线。三档都采到了 CPU 温控介入，其中 8 worker 的温度在末段最稳定，但性能受降频影响。这组数据验证了当前配置下 10 分钟的全核负载可以持续推进，持续满频和长时间热稳态仍需另行验证。

[完整测试报告](../runs/DORA-Pi-90C/DORA-Pi-90C-测试报告.md)

## 一小时预跑

8 worker，每 worker 192 MiB，自动停测线为 **90°C**。实际负载持续 3,600.01 秒，完成 76,181 批，严格验收通过。峰值 83.2°C，最后 15 分钟为 81.3–83.2°C。末段吞吐中位数为 20.92 批／秒，较第 10–25 分钟下降约 1.6%。板载温控在大部分采样中处于介入状态。

独立心跳 58 次全部成功，最大间隔 66 秒，起止 boot ID 一致。重启 ADB 后板端任务继续运行，最终正常退出。 [预跑报告](../runs/DORA-Pi-1h-90C/DORA-Pi-一小时预跑报告.md) · [温度采样](../runs/DORA-Pi-1h-90C/samples.tsv) · [各核频率](../runs/DORA-Pi-1h-90C/cpu-detail.tsv) · [心跳](../runs/DORA-Pi-1h-90C/heartbeat.tsv) · [结束记录](../runs/DORA-Pi-1h-90C/complete.txt)

![一小时预跑温度、频率与吞吐曲线](../runs/DORA-Pi-1h-90C/thermal-curve.png)

## 72 小时长稳测试

8 worker，每 worker 192 MiB，自动停测线为 90°C。CPU／内存合成负载持续 **259,200.01 秒**，严格验收通过。温度峰值 84.1°C，压测事件无错误或警告，4,096 次服务器心跳全部成功，起止 boot ID 一致。

板载温控介入后观察到降频。吞吐中位数从首个稳态小时的 20.93 批／秒降至末小时的 19.26 批／秒，降幅约 8.0%，低于测试计划的复测门槛。实际 DORA 业务未纳入本轮验收。 [完整报告](../runs/DORA-Pi-72h-90C/DORA-Pi-72小时长稳测试报告.md)
