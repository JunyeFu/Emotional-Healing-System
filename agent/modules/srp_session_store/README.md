# P-02 Session Store

> 状态：`DONE_WITH_BOUNDED_SCOPE`。P-02已由傅钧烨完成真实第二人复核；本模块提供L0/L1不可覆盖追加、完整性校验和确定性重放，不推进会话状态，也不表示设备链或完整系统联调已经完成。

F-05候选不增加存储层协议推断：P-02只持久化`contract_adapter.validate_message()`返回的已校验v2.1或v2.2消息，并在重放时保留版本和步骤字段原值。接口对齐见[运行合同F-05文档](../communication/contracts/F-05_v2.2接口对齐基线.md)。

## 职责

- `SessionArchive`：排他创建会话归档，追加L0/L1，生成检查点和最终封存；
- `DurableManifestStore`：实现P-01 `ManifestStore`接口，manifest耐久落盘后返回门回执；
- `RecordingSessionCore`：代理纯`SessionCore`，先提交操作和输出，再把控制交给运行主机；
- `RecordingTelemetryPublisher`：先写L1同步帧，再调用P-01 UDP发布器；
- `ReplayReader`：验证manifest、记录链、检查点、段文件和封存哈希；
- `SessionReplayer`：只重放完整提交的核心调用，不连接外部进程或重复执行外部门动作。

旧`communication/csv_logger.py`继续作为`LEGACY_DEV_ONLY`保留，不是P-02正式记录入口。

## 公共接口

```python
DurableManifestStore.append_manifest(manifest, config_hash) -> GateReceipt

SessionArchive.append_raw_packet(packet) -> AppendReceipt
SessionArchive.append_l1(record_type, payload, now_ns) -> AppendReceipt
SessionArchive.checkpoint(now_ns) -> CheckpointReceipt
SessionArchive.seal(summary, now_ns) -> SessionSeal

RecordingSessionCore.prepare/apply_operator_request/advance/
    confirm_delivery/transport_failure/finish/snapshot

# 2026-11-05开发增量，原签收范围不变
RecordingSessionCore.record_condition_training_exposure(material_version, now_ns)

ReplayReader.verify(mode="strict|recover") -> IntegrityReport
ReplayReader.iter_l0(source_id=None)
ReplayReader.iter_l1(record_type=None)
SessionReplayer.replay_core(core_factory=None) -> ReplayReport
```

完整科研输入通过`validate_bundle`或`load_and_validate`校验`RawEvidenceBundle v1`。设备原始流、运行事实、问卷、分配记录、人工标注及配置/构建身份六类输入缺一即失败；二进制与原始流使用`byte_sha256`，源文本文档使用`normalized_text_sha256`。受限原件可只保存仓库外引用，但仍必须提供内容哈希；`explicit_none`必须给出原因码且不得伪造哈希。

`RecordingSessionCore`和P-01 `ControlServer`、`SessionRuntimeHost`使用同一个代理实例。代理内部仍调用纯`SessionCore`，所以流程、时钟、状态和控制序号权威没有迁移到存储层。普通调用遵循`operation_begin -> SessionCore调用 -> 组件记录 -> operation_commit`；`prepare`在P-01完成合同、语义、隐私和分配检查后，于存储门回调排他建档并耐久写入`operation_begin`，随后P-01才建立`PREPARED`状态和控制输出。

## 目录与耐久性

教学暴露候选沿用上述耐久操作：只有完整提交后才返回展示许可，写入失败即终止核心并报`TRAINING_EXPOSURE_NOT_COMMITTED`。重放消费原回执和记录的拒绝结果，不调用G-02。原档案兼容，真实教学及准入未由本地回归完成；详见[候选合同](../communication/contracts/condition-training-exposure-candidate.md)。

2026-11-06：2.3开发候选的WilliamsAssignmentBundle及session_prepared分配见证按原记录格式持久化、重放；旧AssignmentBundle不增加字段，旧档案输入与输出格式保留。新记录复原所分配整序列，不重跑随机化；见[分配v2交接](../communication/contracts/williams-v2-development.md)。

```text
<root>/sessions/<sha256-derived-session-key>/
  archive.json
  l0/segment-000001.jsonl
  l1/segment-000001.jsonl
  tails/l0.json
  tails/l1.json
  checkpoints/checkpoint-000001.json
  seal.json
  writer.lock
```

- 路径键由域分隔SHA-256派生，不直接使用`session_id`；
- manifest、检查点和封存文件采用排他创建；
- JSONL记录包含连续序号、前项哈希和当前记录哈希；
- 每次耐久同步原子更新独立尾锚；L1必须与尾锚完全一致，L0只允许最后一次同步后的批量尾部尚未锚定；
- `archive.json`对除`envelope_hash`外的完整归档头做域分隔哈希；未封存恢复也必须先在写锁内重新验证归档头、记录链和封存状态；
- L1每次提交执行`flush + fsync`；L0按100毫秒或64 KiB批量同步；
- 64 MiB自动换段，跨段保持同一序号和哈希链；
- 已封存会话拒绝任何追加；同一会话只允许一个写者；
- 中断恢复不截断旧段，只创建新段写入`PROCESS_INTERRUPTED`并封存，后续运行必须使用新`session_id`。

配置见[session_store_config_v1.json](config/session_store_config_v1.json)，机器格式见[contracts](contracts)。

## L0与L1

L0按设备通知包保存原始字节、来源策略、包序号、设备时间、主机接收单调时间、时钟域和样本数。缺失包必须使用`payload=None`、`sample_count=0`和大写原因码，不得补零。

L1保存manifest上下文、核心调用与提交、控制、会话事件、策略决策、审计、ACK、渲染回执、同步/SQI帧、时钟同步、存储事件和最终摘要。L0/L1只接受`research_id`、`reservation_id`等不透明引用；G-02禁入字段只在错误中暴露原因码和JSON路径。

## 正式环境

开发使用显式临时目录：

```python
store = DurableManifestStore.development(root)
```

正式候选只能通过环境工厂创建：

```powershell
$env:SRP_SESSION_DATA_ROOT = 'D:\SRP-Data'
$env:SRP_SESSION_WRITER_ACCOUNT = $env:USERNAME
$env:SRP_SESSION_WRITER_ROLE = 'primary_operator'
```

```python
store = DurableManifestStore.from_formal_environment(repo_root)
```

工厂要求数据根位于仓库外、当前账号匹配，并通过G-02加密、ACL和角色能力检查。直接构造`DurableManifestStore`只能得到开发能力。

## 下游交接

- D-01/D-02调用`append_raw_packet`，每个设备维护自己的递增`packet_seq`，不需要了解文件布局；
- S-02/I-01通过`append_l1`或`RecordingTelemetryPublisher`提交同步帧和质量字段；
- A-01先调用`verify()`，再使用`iter_l0/iter_l1`重建后续层；
- `strict`要求完整封存；`recover`只用于识别并封存中断数据，不能恢复原体验进度。

## 验证

```powershell
Set-Location 'D:\Agent\03-SRP'
py -3.14 -m pytest 'agent/modules/tests/session_store' -q
py -3.14 'agent/modules/srp_session_store/generate_golden_archive.py'
py -3.14 'agent/modules/srp_session_store/generate_stress_report.py'
```

golden归档消费P-01四模块轨迹并验证19个控制、19个ACK、12个渲染回执、54个会话事件和46次核心调用。压力证据模拟800秒、32万PLUX样本、10.4万Polar样本和1.6万L1同步帧；在归档对象仍存活时按100秒采样，并同时冻结1 MiB暖机后增长上限和每100秒128 KiB趋势上限。

开发2.4新增[文字教学生命周期耐久接线](../communication/contracts/condition-training-v24-development.md)：保存候选材料、原始显示/完成回执和操作结果，离线重放复原分配2.1前测绑定并消费原拒绝事实，不调用外部门。2.4原始回执追加/操作开始/提交失败均终止并返回错误，不发布新展示许可。合成测试不代替Unity画面或真人教学，原档案及签收不回改。
# TD操作事实开发增量（2026-11-06）

[TD请求候选](../communication/contracts/td-operator-v1-development.md)沿同一代理记录去令牌请求、授权决定及独立执行/交付结果。td_operator_request/result属于L1原事实，核心操作仍按原方式封存/重放；能力令牌不落盘，离线重放不重新授权。三处写入失败不回成功，正式存储/研究资格保持原边界。

## 2.5候选计划记录（2026-11-06）

同一代理已记录显式2.5候选配置、update_breath_observation输入及候选周期/中断/预算输出，离线重放使用保存输入。提交失败终止并报BOUNDED_CONTROL_NOT_COMMITTED，主机不发布未提交计划。另保存breath_receipt原始投递和核心分类，A-01分开导出原始投递及被接受的软件报告；记录不等于有效G、完整周期呈现或X。见[回执限定证据](../../tasks/U-01/evidence/breath-receipts-20261106.json)。
