# P-01 Python Session Core

> 状态：`DONE_WITH_BOUNDED_SCOPE`。P-01已由傅钧烨完成真实第二人复核；该状态只覆盖本模块合同、编排和本机传输，不代表Unity、TouchDesigner、真实设备或`LIVE_E2E`已经完成。

F-05已签收，原公共方法保持；本轮另增条件教学暴露开发候选方法，尚不属于原签收范围。`contract_adapter.validate_message()`按消息版本分派合同，Manifest会话版本驱动控制、握手和遥测版本。正式会话要求v2.2与已加载的呼吸配置hash一致；接口对齐见[运行合同F-05文档](../communication/contracts/F-05_v2.2接口对齐基线.md)。

## 职责

`SessionCore`是核心体验的唯一会话、模块、段、单调时间和控制序号权威。Unity只维护由控制事件驱动的渲染镜像，TouchDesigner只读遥测。旧`main.py`和UDP v1.2继续作为`LEGACY_DEV_ONLY`保留。

```python
prepare(manifest, assignment, now_ns) -> CoreUpdate
apply_operator_request(request, now_ns) -> CoreUpdate
advance(now_ns) -> CoreUpdate
confirm_delivery(ack_or_receipt, now_ns) -> CoreUpdate
finish(reason_code, now_ns) -> SessionSummary
snapshot() -> SessionSnapshot
```

状态为`CREATED -> PREPARED -> RUNNING <-> PAUSED -> COMPLETED | ABORTED`。每个模块严格经过`demo -> closed_loop -> lock_transition`，默认25/150/25秒，四模块默认总长800秒。

## 顺序和研究接口

- v2.1只实现`FixedSequenceProvider`，不生成随机化清单；
- 阶段一和阶段三均衡随机要求4条与manifest逐位置一致的`PolicyDecision`；
- 阶段三冻结策略返回`ADAPTIVE_SEQUENCE_REQUIRES_V2_2`；这个历史原因码不表示F-05步骤v2.2已经支持自适应顺序，仍等待X-03升级顺序接口；
- PANAS后测不得进入会话编排；阶段一顺序不读取体验中数据改变；
- manifest先通过F-01合同和P-01语义检查，再经过G-02隐私、X-01分配、P-02追加存储和正式环境门；
- 默认依赖只允许开发回放。正式模式缺少任一真实适配器时返回`FORMAL_GATE_UNAVAILABLE`。

### 核心前教学交接

研究v1.2候选时序把分条件教学置于PANAS前测之后、核心之前。2026-11-05新增本地候选`record_condition_training_exposure(material_version, now_ns)`：显式装配`G02ExposureGate`后，必须先在PREPARED登记教学暴露，核心首次start重新核对并复用原回执，不重复转换；旧开发装配仍保持start时登记。

展示教学须等待同一`RecordingSessionCore`代理耐久提交该方法。登记或写盘失败不得展示；登记成功后的退出不释放暴露。字段、失败和重放语义见[候选合同](../communication/contracts/condition-training-exposure-candidate.md)。本地与合成测试已经覆盖一次登记、退出重入、撤回和记录失败；参与者教学UI、正式六入口、真实冻结与资格仍待接入，原签收不变。

异步主机新增`await host.record_condition_training_exposure(material_version, now_ns)`，与prepare/start共用操作锁并消费同一P-02代理；已通过真实TCP的两组身份测试，及隔离Unity Editor内真实C#客户端到主机的19条控制/ACK、封存和重放。此方法只登记暴露，没有教学显示控制或完成界面。

## 本机传输

2026-11-06：运行2.3开发候选消费分配v2整序列与概率见证，使用新组身份、强制教学回执，保留结束ACK；不产生逐天气PolicyDecision。合同、证据与仍未实现的真实A/B呈现/控制见[Williams交接](../communication/contracts/williams-v2-development.md)。原2.1/2.2与签收保持原范围，2.3不允许正式模式。

- TCP `127.0.0.1:5010`：UTF-8 JSON Lines、v1.0握手、控制ACK和渲染回执；
- UDP `127.0.0.1:5005/5006`：遥测版本由活动会话决定，同一完整帧最多20Hz镜像给TD和Unity；正式会话要求v2.2；
- 控制默认500毫秒ACK超时、最多3次同ID同序号发送、2000毫秒重连宽限；
- 传输只接受已经实际发送且当前等待确认的控制ACK；渲染回执必须关联已确认的`segment`控制，并严格匹配模块和分段；
- 正式模式下`end`未确认时不会保留完成结论，交付超时、拒绝或断连会转为`ABORTED`并尽力发送中止控制；
- TD连接不允许提交状态修改；T-02完成前只保留角色入口；
- 首次发送`start`前先登记暴露；登记成功后即采用保守不可回退语义，后续链路失败不释放暴露状态；
- 正式控制耗尽时生成并尽力发送`abort`后断开Unity，开发控制耗尽时暂停；
- UDP的20Hz上限由本机发布单调时钟约束，不信任帧内时间戳；不得填补缺失值或发送与核心快照不一致的帧。

配置见[protocol_config_v1.1.json](config/protocol_config_v1.1.json)，会话事件Schema见[session-event-v1.schema.json](contracts/session-event-v1.schema.json)，跨模块候选轨迹见[golden trace](fixtures/golden/four-module-trace-v1.json)。

## 验证

```powershell
Set-Location 'D:\Agent\srp'
py -3.14 'agent/tasks/P-01/execution/verify.py'
```

生成器已迁入[Agent执行层](../../../agent/tasks/P-01/execution/generate_golden_trace.py)，只写本轮`agent/tasks/P-01/evidence/runtime`，不覆盖上述历史golden。相同manifest、分配和时钟产生相同控制、会话事件和`trace_hash`。P-02已签收，其不可覆盖落盘与确定性重放仍在`../srp_session_store/`；该签收不代表正式运行装配或真实设备全链已完成。

本轮规范化入口见[任务工作单](../../../agent/tasks/P-01/TASK.md)，历史技术验收记录和真实第二人签署保留原字节及当时状态；当前证据从Agent执行层读取。

2026-11-06新增[2.4教学开发流程](../communication/contracts/condition-training-v24-development.md)：分配2.1前测引用绑定，begin_condition_training/advance_condition_training沿同一主机和P-02代理驱动单条件文字预览。ACK、已显示、流程完成分别处理；Python时钟推进，缺回执/跳时/撤回不完成，完成仅限text_plan_preview。Unity2.4显示与真实教学未验证，旧2.3语义保留。
# TD操作请求开发接线（2026-11-06）

2.4开发会话可在同一RecordingSessionCore/ControlServer上显式启用[TD请求候选](../communication/contracts/td-operator-v1-development.md)。角色握手不授操作权，默认仍拒绝；内存能力只允许人工时间标记和沿原流程中止。请求结果、Unity ACK、实际呈现与研究许可分别成立，原版本入口不自动切换。

## 2.5有界周期开发调度（2026-11-06）

显式2.5manifest携带候选控制配置，advance在闭环段管理完整周期、模块预算、暂停中断和共同恢复过渡；update_breath_observation接收当前模块的归一化观察。主机/P-02沿同一操作锁提交后发布候选计划，合成原件可离线重放。旧包不用于恢复或重复调节，迟到轮询不补造周期。breath_receipt独立报告步骤首帧或撤下，迟到事实和重发分开保存，不补全周期或映射时钟。A-01已分表消费；实际绘制、TD只读消费和可靠X/G对应仍待，现有启动入口不自动切换。详见[F-05交接](../../tasks/F-05/outputs/bounded-control-candidate.md)与[回执验证](../../tasks/U-01/evidence/breath-receipts-20261106.json)。
