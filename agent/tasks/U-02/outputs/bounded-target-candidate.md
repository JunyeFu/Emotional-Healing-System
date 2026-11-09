# 2.5固定目标粒子层开发候选（2026-11-06，第21批）

本批完成A目标层源码及隔离2022相机离屏绘制，不改变U-02原DONE及历史签收范围。Storm开发计划/时间为合成输入，实际调用Unity粒子系统和相机；未运行2.5联合TCP或参与者窗口。B原生天气、Actual与累计输出仍待。

## 实现与验证

`Assets/U01/Runtime/BoundedTargetProjection.cs`只读当前2.5镜像的Python绝对步骤区间，不用收包时点起算，不本地补周期。吸气扩大、呼气缩小，停留保持半径；样式仅开发候选，不赋正式参数。`BoundedTargetParticles.cs`实际绘制目标，到期、非closed_loop、暂停或撤下时清空。A不读X、质量、累计、色彩/音轨/奖励；B不显示此抽象圈，空白帧不证明B原生天气完成。

桥接首次启用前显式调用`ConfigureBoundedDevelopmentConnection(port)`，仅回环TCP且此预览不启用UDP，然后粒子层`Bind(bridge,camera)`。目标相机完成渲染、当前控制匹配且相机包含粒子层时才调用旧步骤/撤下回执门，首次应用同帧仍被门拒绝。该联合回调尚未运行；本批离屏检查不生成回执、有效G、整周期或X证据。

原生61项检查通过；真实相机PNG核对开始/吸气中点/停留/到期清空及B排除，A不读X检查通过。初始缺投影类、隔离依赖缺粒子模块、Stopwatch起点不一致及粒子停止状态零像素等负记录保留。只给隔离工程与探针生成器补Unity内置粒子模块，共享工程6000版本/依赖不变。既有2.5回调、2.4原生消费者回归通过。见[限定证据](../evidence/target-render-20261106.json)。

## 同机时钟

Python实测单调时钟是Windows QPC。官方说明Windows实现的进程间共同来源，一般.NET Stopwatch也可使用性能计数器；Unity必须另测：[Python time](https://docs.python.org/3/library/time.html#time.monotonic)、[Microsoft Stopwatch](https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.stopwatch)、[Windows QPC](https://learn.microsoft.com/en-us/windows/win32/api/profileapi/nf-profileapi-queryperformancecounter)。

本机隔离Unity2022的Stopwatch约5.44秒，Python单调区间约84297–84311秒，起点不一致。新`WindowsQpcClock.cs`直接读取QPC并用整数换算ns，显式配置的2.5路径同时用于投影及回执；旧2.4路径保留。QPC读数84310047720500ns位于Python调用包围区间内；区间含启动耗时，只核来源/起点，不是延迟、同步误差或跨设备校准。配置仅适用于同一Windows主机/启动中的回环开发路径，异机/设备不继承。

## 继续执行与真实依赖

下一本地项：实际2.5TCP→目标相机→回执/P-02/A-01同次链路；Heat/Snow/Fade与补吸实际帧、暂停/恢复/重连；B原生天气与独立X/G绑定；TD只读消费者。最终场景/资产、双设备标注、CAL/保留核验、真人理解与可访问性、正式参数/许可及独立签收分别取真证据。既有系统提示须用户手动取消后才能取无遮挡屏幕证据，离屏PNG不关闭该项。

消费影响：U-01/F-05/P-01/P-02/A-01、V-03/V-05及U12-06按上述范围承接，不替换原领取输入或宣称已签收。可选X-03不作首版前置。
