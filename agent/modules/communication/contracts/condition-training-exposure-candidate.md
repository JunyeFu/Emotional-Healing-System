# 条件教学暴露回执：本地开发合同候选

2026-11-05；修复导师问题4。此增量不改F-01/F-05已签收线格式、原签收和研究冻结，不赋予正式运行能力。

## 调用顺序

1. 完成相应活动资格、设备、G-02预约、隐藏分配及PANAS前测；本地API不代替这些实际流程。
2. 使用与运行主机相同的`RecordingSessionCore`实例完成`prepare`。装配`G02ExposureGate(registry, actor_id)`时，核心自动要求条件教学暴露；原开发装配保持原行为。
3. 在展示任何条件专属教学之前调用`record_condition_training_exposure(material_version, now_ns)`。仅在该方法正常返回、含`condition_training_exposed`事件和`exposure`回执后，调用方才可展示所关联材料。纯`SessionCore`返回不构成写盘成功。
4. 第一次核心`start`复用该回执，同时重新核对G-02角色权限、预约归属、阶段、暴露事件和当前EXPOSED状态；不再次执行RESERVED→EXPOSED。缺回执、已撤回或检查失败均拒绝启动。

2026-11-06：异步运行入口可调用`await SessionRuntimeHost.record_condition_training_exposure(material_version, now_ns)`，经同一操作锁委派到同一RecordingSessionCore并返回耐久回执。已用真实本机TCP和隔离Editor中的C#客户端核对接线；该方法没有生成教学显示消息，参与者展示/完成接口仍待接入。

`material_version`是非空材料版本标识，不传题文、身份或自由备注。材料版本实际选择、资格、教学完成/理解检查及参与者端显示尚未接入，不能从这张回执推断已经展示或教学完成。登记采用展示前保守暴露语义：登记成功后即使显示失败，也不自动恢复为未暴露。

## 字段与存储

G-02在原SQLite事务内返回既有MARK_EXPOSED审计事件ID，不增加表、迁移数据库或重复创建暴露事实。旧`mark_exposed`仍返回None并保持非幂等转换。

P-01新增的会话事件保持PREPARED→PREPARED，携带`material_version`、不透明`reservation_id`、`allocation_index`、`randomization_list_hash`及`exposure_event_id`；事件外层继承会话身份、时钟与配置。`GateReceipt('exposure', event_id, formal_capable)`沿用原类型。启用该门的`session_prepared`事件注明`condition_training_exposure_required=true`；旧记录不添加此字段。

P-02按既有operation_begin→组件记录→operation_commit耐久提交。教学调用的begin或commit失败均终止核心、抛出`TRAINING_EXPOSURE_NOT_COMMITTED`，不能返回展示许可；G-02已提交的暴露不回滚。存在未完成操作的档案仍按既有INCOMPLETE_OPERATION处理，不伪造成功封存。暴露前写入失败的预约释放仍须由原流程按实际未暴露事实处理。

离线重放只消费已记录回执和该次启动的拒绝原因，不连接G-02、不重新批准当前活动。旧记录及旧开发核心启动路径继续使用原合同。进程中断只读恢复不等于允许恢复原参与者流程。

## 当前证据与剩余入口

- 本地SQLite与合成身份测试：一次登记及启动复用、缺失回执、重复调用、退出后重入阻断、错阶段/事件/预约、未授权角色、撤回后拒绝、教学写盘失败，以及成功/撤回路径离线重放。
- `G02ExposureGate.formal_capable`默认false；真实研究批准、专机能力及正式接线未由本增量取得。原六入口准入、参与者教学UI与完整A/B同轮验证仍待完成。
- 小块Williams分配仍是独立开发候选；本增量不迁移原48块清单或改变正式概率合同。

实现入口：[P-01](../../srp_session_core/core.py)、[G-02](../../data-governance/srp_governance/registry.py)、[P-02](../../srp_session_store/adapters.py)。回归入口：[核心用例](../../tests/session_core/test_training_exposure_handoff.py)、[记录/重放用例](../../tests/session_store/test_training_exposure.py)。

离线消费者[A-01](../../srp_analysis/README.md)分别导出登记暴露/流程完成原事件与逐块显示回执。首块显示前退出也保留原分配和暴露登记，不凭显示数判断是否暴露，不离线重查G-02或重新分配。字段与真实批准范围保持开发候选；原签收不因分析表增加而改变。
