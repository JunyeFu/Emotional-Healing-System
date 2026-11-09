# BigRun Team 桌面采集工作台

交付目标：Windows x64 单文件 GUI，操作者无需安装 Python。默认空闲，不连接附近设备，不启动实验，不显示模拟波形。

| 界面 | 功能和状态来源 |
|---|---|
| 设备与控制 | 合并 Windows 记录与新广播，区别配对、连接与实际收包。手选设备连接；可切换重连、TD 输出。 |
| 实时监测 | HR、RR、ECG、三轴 ACC 的分段包数与最近值；绘制 ECG、ACC Z。断开清空旧读数，呼吸保留未校准。 |
| 连接日志 | 连接、订阅、首包、等待释放、重试和错误；数据目录与本段记录可直接打开。 |

AI 生成的原生 Tk/ttk 前端通过队列接收后台 asyncio 的事件；绘图只消费现有采集器输出。封装复用 WinRT/Bleak、P-02 与本地 UDP，不引入浏览器服务、云端 AI 或第二路 BLE 连接。

**交付：**[EXE](../../../human/deliverables/bigrun-connector/BigRun-Connector.exe) · [真实窗口预览](../../../human/deliverables/bigrun-connector/workbench.png)。项目交付位置复用既有诊断目录；移出项目后数据在 `%LOCALAPPDATA%\SRP\BigRun`，不写入临时解包目录。

**重建：**在项目配置好的 Python 3.14 x64 BigRun 虚拟环境中安装构建依赖 `pyinstaller==6.22.3`、`pillow==13.0.0`，执行本目录的 `build.ps1`。构建器先在 scratch 打包，再从 EXE 运行离线自检，通过才复制到交付目录。自检使用临时 replay 归档，不扫描、不转发、不进入正式数据集。
