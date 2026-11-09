# X-01随机化实现与当前交接

实现候选f59c182已由傅钧烨2026-09-06签收，注册DONE；范围为阶段一/三清单、SQLite分配与揭示、概率和完整性审计、P-01/G-02接口及合成验证。不是正式随机化清单或真实会话完成。

当前执行说明见[Agent交接](../../../agent/tasks/X-01/outputs/current-randomization.md)；[签署原件](../../validation/X-01_第二人审核报告_已签署.md)保持原文。共享srp_randomization、配置、Schema和合成原证据仍是本目录唯一实现。

从仓库根复核：`py -3.14 agent/tasks/X-01/execution/verify.py`。复现工具实际迁到Agent，运行generate_evidence.py时必须提供`--output-root <新目录>`，拒绝覆盖原报告；详细命令和新旧证据比较见当前交接。旧“仅建立入口”README已原文归档。

2026-11-06开发增量：[Williams v2合同与迁移](../communication/contracts/williams-v2-development.md)。`generate_williams_list(strata, count_per_stratum, seed, block_sizes=(8,16))`生成新两组的8/16块及末尾前缀，load_plan/write_plan按版本消费独立Schema；SQLite增量列保存实际剩余池概率，旧48块不改。v2回执进入2.3开发核心，以一次整序列分配记录并消费教学回执、P-02耐久重放。正式模式、真实控制/设备/呈现及研究冻结未由此完成，原签收范围不扩大。

同日新增[分配2.1前测门](contracts/pre-measurement-v2.1.md)：显式选择randomization_version='2.1'时，条件揭示前要求当前前测回执，沿原审计事件持久化并绑定新receipt/bundle。旧默认2.0与历史行不变。2.4运行合同是预留目标，尚未实现或接入；不能用旧2.3消费此回执。432项联合回归仅是开发验证，真实前测来源、教学显示/流程完成和研究资格仍缺。
