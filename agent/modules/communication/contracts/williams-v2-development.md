# Williams v2清单、存储与核心开发合同

2026-11-06；导师问题4的新分配迁移。原48块v1清单/回执Schema、生成器配置及历史签收保留。本增量可用合成种子和临时库重跑，不是正式清单或研究冻结。

## 组与顺序

分配版本`2.0`只覆盖阶段一：`fixed_open_loop`对应A固定开环，`native_bounded_adaptive`对应B原生受限适应。运行合同候选`2.3`中，两者分别关联既有呈现样式标识`abstract_pacer`和`scene_native`。这是分配身份与样式的接线，不证明实际A数据隔离、B控制、I/G/X测量或Unity呈现已实现。

四条顺序沿用协议5.3：storm–heat–fade–snow；heat–snow–storm–fade；snow–fade–heat–storm；fade–storm–snow–heat。一个8块包含两组×四顺序各一次，16块各两次。每层独立生成；达到调用方给定数量后保留原前缀，不依结果/完成者补齐或重抽。不完整块可以保存和揭示，不能宣称其已均衡。

## 清单与概率

[清单v2 Schema](../../randomization/contracts/randomization-list-v2.schema.json)和[回执v2 Schema](../../randomization/contracts/allocation-receipt-v2.schema.json)独立于v1。清单提供允许的block_sizes；每行保存实际块大小、四顺序编号、抽取前剩余格数及概率。加载时，数学整数JSON值如8.0规范为整数8，v2清单哈希使用规范后的整数表示。

设实际剩余格数m，所选组剩余a格、所选组/顺序剩余c格，则组概率a/m、联合概率c/m、组内顺序概率c/a。完整块首抽为1/2、1/8、1/4，后续按实际剩余池变化；这些是给定内部剩余池的条件概率，不是隐藏清单的公开边际概率。完整清单验证器从8/16格池独立逐行复算，修改哈希不能掩盖错误概率、顺序或跨块重排。

整条Williams顺序是一次预分配。P-01以`WilliamsAssignmentBundle.allocation_metadata`接收所选格见证，在session_prepared事件中记录一次，并绑定会话、allocation_index和清单hash。后续模块确定执行，不生成四条PolicyDecision；v2.3不接受该消息类型。首天气对应唯一顺序，条件路径概率可写为(c/a,1,1,1)，不表示体验中发生四次随机抽取。

## 存储迁移与消费者

RandomizationStore连接时以事务增加两个可空TEXT列：randomization_lists.list_metadata保存允许的块大小，allocation_records.allocation_metadata保存新增见证。旧行保持NULL，旧分配/结局及审计链不改，不重排已有清单。此轮只在临时库验证了原物理Schema到新Schema的迁移，没有打开或迁移真实研究数据库。运行新代码前，实际库仍须按原授权和备份流程处理。

版本1.0与2.0可在同一库并存，揭示按请求的确切版本选取；同一请求保持幂等，已用预约不能再次分配，角色及三项准入检查沿用原门。阶段有多份版本时audit_balance必须指定randomization_version，不能混算。完整8/16块按已分配而非完成者计均衡，部分块返回PARTIAL_BLOCK。

X01AssignmentGate核对真实已分配行、组/样式、预约、许可、顺序及完整见证；v2回执只能进入2.3开发合同。P-01消费整序列，并要求[条件教学回执](condition-training-exposure-candidate.md)后才可start；P-02耐久记录新bundle/事件，离线重放复原原见证，既不再分配也不再调用G-02。原结束ACK边界保持。

## 运行合同与未关闭范围

[运行Schema 2.3](runtime-contract-v2.3.schema.json)由[生成器](generate_runtime_contract_v23_schema.py)从未改动的2.2派生，保留运行字段与步骤检查；Manifest只允许stage_1、分配2.0与dev_mock/dev_replay，遥测policy_decision_id固定为空，避免引用不存在的逐模块决策。Python标准库参考实现见[验证器](../runtime_contract_v23.py)。正式模式明确拒绝；2.1/2.2接收规则不变。

本地证据覆盖两种新组身份的分配→教学登记→四模块→合成结束ACK→封存→确定性重放，及见证改动、缺教学适配器和版本混用的拒绝。合成ACK不是Unity输出，800秒是既有开发预算。Unity/TD实际2.3消费者、参与者教学UI/完成检查、A/B控制与可靠X、正式六入口和真实研究冻结仍未关闭；本增量没有改变其业务状态或补签。

复核命令：`agent/local/venvs/analysis/Scripts/python.exe -B -X utf8 -m pytest agent/modules/tests/randomization agent/modules/tests/session_core agent/modules/tests/session_store agent/modules/communication/tests/contract -q -p no:cacheprovider`。

## 2026-11-06 消费者接线证据

Unity的实际ProtocolCodec/SessionMirror/ReliableControlClient源码已加入2.3开发路径。修复原先2.3跳过步骤字段校验、误收正式模式和未知版本，以及JsonUtility默认对象使缺manifest准备消息未被正确识别的问题；新prepare核对内外版本、会话、阶段、分配版本、组/样式、来源策略和呼吸配置身份字段。原有效2.1/2.2路径保留。

- 隔离的已安装2022.3.62f3 Editor：20个新旧正负用例通过；2.3的19条控制和2.1/2.2各19条原控制轨迹通过。共享工程仍6000.4.9f1，未打开或降级；此证据不包含主工程场景、PlayMode或构建。
- 同一隔离Editor中的真实C#可靠客户端连接实际Python ControlServer/SessionRuntimeHost，同一P-02代理完成prepare、教学暴露回执、19条控制/真实TCP ACK、封存及离线重放。该轮为fixed_open_loop身份、合成时钟/输入；没有渲染回执或设备数据，不能称为LIVE_E2E或呈现验收。
- TD自带Python3.11.10执行实际T01TelemetryAdapter，9个遥测正负例通过；这是解释器/适配器证据，没有打开TOE界面。该适配器通过统一合同分派消费2.3，旧模拟/BigRun入口不改。
- SessionRuntimeHost新增同名异步教学登记API，沿用操作锁和同一RecordingSessionCore；真实本机TCP测试覆盖两种组身份，缺回执拒绝启动，登记后复用，封存重放通过。主机此方法不显示教学画面。

可复核源：[消费夹具](consumer-fixtures/v2.3/unity/cases.json)、[Unity隔离探针](../../../tasks/U-01/execution/probe_v23_consumers.py)、[TD解释器探针](../../../tasks/T-01/execution/probe_v23_adapter.py)。使用新run-name保留旧失败和成功记录；最小Unity项目复用同一路径，不复制主工程缓存。联合422项Python回归通过。

下一入口仍是参与者教学显示/完成检查、主工程桥组件与场景接线，以及A隔离/B控制/可靠X的同轮实际证据。以上软件互通不补真实批准、研究参数或新签收。
