# SRP运行合同

> v2.1是已签收且不可变的合同。F-05的v2.2交付已签收为DONE，接口及消费者边界见[F-05 v2.2接口对齐基线](F-05_v2.2接口对齐基线.md)和[F-05消费者迁移指南](F-05_v2.2消费者迁移指南.md)；签收范围以F-05记录为准。

本目录是F-01交付的机器可读合同。`runtime-contract-v2.1.schema.json`是线格式、必填字段、枚举和无状态跨字段约束的机器权威；`runtime_contract.py`是标准库参考实现。两者必须对同一fixture和差分负例产生相同的接受或拒绝结果。`ControlEventLedger`单独负责无法由JSON Schema表达的跨消息幂等与序号状态。

`runtime-contract-v2.2.schema.json`和`runtime_contract_v22.py`是F-05已签收的独立版本化合同。它们保留v2.1全部规则，并新增呼吸配置身份和目标/实际的周期步骤实例字段。调用方只能经`srp_session_core.contract_adapter.validate_message()`进入版本分派，不得把v2.2字段作为v2.1未知字段使用。

## 权威边界

2026-11-05新增[条件教学暴露回执开发候选](condition-training-exposure-candidate.md)，只扩展Python本地调用及P-02会话事件，不改变已签收v2.1/v2.2线格式或研究准入。

2026-11-06新增[Williams v2与运行2.3开发合同](williams-v2-development.md)：新分配整序列记录，P-01/P-02已接入本地开发路径；2.3明确拒绝正式模式，Unity/TD实际消费者及新I/G/X运行仍待完成。原签收合同文件不改。

- Python是会话、顺序、单调时钟、交互状态估计、降级和记录的唯一权威。
- Unity只消费可靠控制和UDP 5006遥测，并产生ACK与渲染回执。
- TouchDesigner只消费UDP 5005遥测，不得直接控制Unity或覆盖权威记录。
- TCP 5010保留给可靠控制、ACK、回执及TD请求；具体服务器与重连由P-01、U-01和T-02实现。
- 正式模式禁止Mock、未知Unity构建、缺失manifest和退休字段`calm_index`。
- Unity、TouchDesigner或其他消费者不得只复制字段名；必须用Schema生成/校验无状态消息，并实现合同测试fixture。Python特有错误码不能改变Schema的接受/拒绝边界。

## v2.1兼容规则

1. `schema_version`不等于`2.1`时失败关闭。
2. 缺失必需字段、非法枚举、非有限数值和正式Mock失败关闭。
3. 已知退休或危险字段按显式规则拒绝。
4. 其他未知字段完成基础校验后由`validate_and_filter`丢弃，不能进入状态推进或渲染接口。
5. 重复`event_id`和非递增`control_seq`由`ControlEventLedger`拒绝，调用方不得推进状态；拒绝前分别追加`duplicate_ignored`或`rejected`审计记录。
6. JSON Schema的`integer`按数学整数解释；Python接受原生任意精度整数和有限的整数值浮点数，不把超大整数转换为浮点数。
7. `dev_mock`、`dev_replay`和`formal_*`分别绑定`mock`、`replay`和`real`来源策略；仅`dev_mock`可使用Mock设备源。
8. 阶段一策略决策的行为概率严格等于剩余候选动作数的倒数；降级标记和原因必须双向一致。

## 验证

```powershell
py -3.14 -m pip install -r "agent/modules/communication/tests/contract/requirements.txt"
py -3.14 -m pytest "agent/modules/communication/tests/contract" -q
pwsh -NoProfile -File "agent/modules/communication/contracts/verify_non_python_consumer.ps1"
```

fixture哈希采用`canonical-lf-v1`：只将CRLF规范化为LF后计算SHA-256，因此Windows工作区与Git归档得到相同证据，但任何其他字节变化仍会失败。由项目根目录执行以下命令重建：

```powershell
py -3.14 "agent/modules/communication/contracts/generate_fixture_hashes.py"
py -3.14 "agent/modules/communication/contracts/generate_runtime_contract_v22_schema.py"
py -3.14 "agent/modules/communication/contracts/generate_v22_fixtures.py"
py -3.14 "agent/modules/communication/contracts/generate_v22_fixture_hashes.py"
```

开发增量[2.4教学流程](condition-training-v24-development.md)消费分配2.1前测引用，新增training控制及独立training_receipt；固定text_plan_preview范围。Python主机/P-02与合成TCP回执已验证，Unity显示组件和实际教学尚未交付；旧2.3记录、正式模式和原签收边界保持。
# TD操作请求开发增量（2026-11-06）

[独立v1候选合同](td-operator-v1-development.md)定义2.4开发会话的人工标记/中止请求及独立结果。默认拒绝，显式内存能力、同一P-02代理和耐久结果才可启用；不修改旧运行合同或授予正式资格。TD原生Python互通与TOE界面验收分别记录。

UI13–16原生候选已消费能力配对、请求/结果和本机告警，合成原生回调及保存后未配对冷启动通过。实际桌面鼠标操作、首帧/小窗布局和真实角色仍待，见[T-02分层证据](../../../tasks/T-02/evidence/operator-ui-20261106.json)。

## 2.5逐周期控制开发候选（2026-11-06）

[有界控制交接](../../../tasks/F-05/outputs/bounded-control-candidate.md)与[runtime_contract_v25.py](../runtime_contract_v25.py)定义显式候选配置、breath_control计划及breath_receipt步骤/撤下报告。核心/P-02保存与A-01分表消费已接，Unity解析/镜像/回调经过隔离2022验证；候选起止、ACK、软件报告和实际呈现分别成立。现有启动入口不会自动切换，实际绘制、时钟映射、TD只读消费及有效G/X对应仍待完成，正式模式拒绝。
