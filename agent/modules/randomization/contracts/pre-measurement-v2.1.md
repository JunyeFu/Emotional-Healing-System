# 分配2.1：前测回执先于条件揭示

此合同为开发增量。原1.0/2.0、原签收及已封存2.3开发记录保留原语义；不将原三门记录补写成已经检查前测。2.1沿用8/16块Williams数学规则，使用独立种子域和独立[清单Schema](randomization-list-v2.1.schema.json)、[回执Schema](allocation-receipt-v2.1.schema.json)。不生成正式清单、不迁移真实库。

## 揭示入口

`generate_williams_list(..., block_sizes=(8,16), randomization_version='2.1')`显式选择此版本；旧调用默认2.0不变。`allocate_and_reveal`在分配行被消耗、条件被返回之前，要求资格、设备准备、去重预约、`pre_measurement`四门；每门须passed=true、属于同一预约且引用非空。当前核验器在同一揭示事务内重新核验四门，缺少核验器或任一核验失败均拒绝。Snapshot核验器仍仅用于合成开发，不能提供正式能力。

前测负责人/真实测量服务负责证明对应版本前测已完成且尚未揭示条件，向核验器提供不透明的回执引用。X-01不接收问卷题文、分数或个体情绪值，不据结局选分配；这里的字符串检查不能替代该真实来源。目前没有接入真实前测服务或实际研究角色。

## 持久化和绑定

复用已有ASSIGNMENT_REVEALED事件的evidence_refs_json保存pre_measurement引用，无新增数据库列。PreparedWilliamsReceipt新增必需的pre_measurement_receipt_id，并传给PreparedWilliamsAssignmentBundle；完整清单哈希不包含参与者前测引用。同请求重试取回原回执，换成另一前测引用则报REQUEST_ID_CONFLICT，不消耗下一行。重开库后从原揭示事件读取同一引用。

X01AssignmentGate同时核对manifest与bundle中的前测引用、组/样式、顺序和概率见证。后续已实现[2.4 Python文字预览流程](../../communication/contracts/condition-training-v24-development.md)，2.1回执不能进入旧2.3。该开发流程的合成显示回执不代表参与者入口或真实教学可运行；Unity显示消费者及实际前测来源仍待接入。2.3保留原开发互通语义，不能作为正式入口绕行。

## 已验证与真实待办

临时SQLite及合成身份验证缺项/否决/错预约/空引用不产生分配或揭示事件；当前核验发生在未分配状态；拒绝不消耗第一行；重开与幂等不换引用；新回执Schema强制该字段；旧已分配行、旧审计事件和旧receipt/bundle字节结构不变。前测接线定向10项、新旧Williams联合19项通过，核心/存储/合同/治理/TD联合432项通过。

下一进入门：真实前测回执来源及权限、2.4 Unity显示/帧回执、当前配对教学材料实际播放与同预算验证；正式入口另需对应活动批准和研究冻结。理解题在情绪后测之后，不充当前测或教学通过门。
