# TD操作请求v1：2.4开发候选

2026-11-06。独立[Schema](td-operator-v1.schema.json)与[标准库验证器](../td_operator_contract.py)定义`operator_pair/operator_pair_result`和`operator_request/operator_result`，不修改2.1/2.2/2.3/2.4运行消息合同。继续使用现有127.0.0.1可靠TCP和transport 1.0握手；握手中的td角色不是操作授权。

## 准入与配对

新工作台在welcome之后发送operator_pair；主机在同一操作锁内核验会话、客户端和内存令牌，回复authorized、当前core_status及allowed_actions。配对不写人工标记或改变会话；未授权不返回核心状态。只有核验成功且存在可用动作才启用按钮，终态无可用动作。能力撤回后的请求仍逐次拒绝，不沿用旧配对结果授权。

## 原生工作台候选

[私有构建器](../../../tasks/T-02/execution/build_operator_workbench.py)复用原T-01 A主题源，不改原TOE或已签收构建器。UI13本机告警确认不发控制；UI14等待Python耐久结果才报告标记完成；UI15需显式确认，中止执行与Unity交付分开；UI16显示当前连接的请求/告警历史并支持筛选。历史仅在当前进程内显示，P-02原件仍是耐久事实来源。

[原生探针](../../../tasks/T-02/execution/probe_operator_workbench.py)只在agent/local下构建候选。开发能力通过子进程环境传入内存，消费后移除；不写TOE、公开节点参数/存储、命令行或P-02。保存先于配对，重开不会取得先前能力。正式入口没有自动接入。

原生Panel Execute合成回调和实际后台验证见[T-02证据](../../../tasks/T-02/evidence/operator-ui-20261106.json)；这些不是鼠标操作视频或真人签收。后续640/1280限定软件布局与预热后首次捕获已核对，见[布局证据](../../../tasks/T-02/evidence/operator-layout-20261106.json)；物理首帧、快速切换及无遮挡桌面仍待。候选直接指定已安装字体文件，参数依据[Text COMP官方说明](https://docs.derivative.ca/Text_COMP)。

软件捕获先渲染、跨原生帧刷新再保存；目标尺寸取请求参数，避免沿用旧视口宽度。字体尺寸由[TextCOMP.evalTextSize](https://docs.derivative.ca/TextCOMP_Class)核对；[ui.refresh](https://docs.derivative.ca/UI_Class)刷新界面队列，节点cook并不代替当前像素检查。预热后可读不能证明物理第零帧或所有快速切换无闪帧，失败捕获保留。

默认TD消息仍返回TD_STATE_CHANGE_NOT_AVAILABLE。只有已prepare的2.4 dev_mock/dev_replay会话、同一个RecordingSessionCore代理和ControlServer，才可显式调用SessionRuntimeHost.enable_td_operator_requests。能力由TDOperatorCapability.development生成，绑定会话和client_instance_id，令牌仅在内存传给指定本机消费者；原件、配置、命令行和请求日志不保存令牌。撤回gateway.revoked后不再接受该能力，也不重放缓存成功。此能力不代表真人身份、机构批准或正式研究许可，旧版本及正式入口不自动接入。

请求固定携带schema_version=1.0、message_type=operator_request、runtime_schema_version=2.4、candidate_only=true、session_id、request_id、action和capability_token。只允许manual_mark和abort；start、pause、resume、调阈值、改天气及任意脚本均不在TD权限内。请求标识须为不含个人信息的不透明标识；未知字段或非法帧拒绝，不将未核验文本写入原件。

## 执行与耐久记录

同一主机操作锁内先记录去令牌的请求和授权决定，再调用原P-01/P-02代理，交付必要Unity控制，最后耐久记录operator_result才回复。P-02新增td_operator_request/td_operator_result事实，核心操作和原控制/ACK仍沿原记录路径；离线重放只消费原核心操作，不重新查询能力或执行外部请求。

manual_mark只在2.4开发的PREPARED/RUNNING/PAUSED增加带request_id的时间标记和审计，不产生Unity控制，不改变质量、阈值、适应策略或参与者反馈。它不自动等同求助、失败、独立X或告警确认。abort沿原核心中止流程发出abort控制，不直接连接Unity。

相同会话/客户端能力下，同一request_id与内容重发返回同一已记录结果，不再执行；同ID换action拒绝。断开后以原能力重连可重取结果。缓存只在当前进程中存在；重启后须重新配对，不自动重放操作。写请求、提交核心或写结果失败，核心停止、能力撤回，回复failed/durably_recorded=false，不生成成功回执；已有事实和失败原件保留。

## 结果含义

operator_result回显会话、request_id和action，另含status、reason_code、durably_recorded、control_delivery和control_event_ids。status=applied表示Python已执行且其结果已耐久记录；它不是Unity控制ACK或实际呈现回执。manual_mark的control_delivery为not_required；abort分别报告unity_applied或failed。Python已中止但Unity交付失败时仍明确给出applied加failed，操作台必须同时显示这两个事实，不能只显示发送成功。

rejected表示授权、同ID冲突或核心状态不允许，不能改变会话。failed表示未取得完整耐久闭环；不得把durably_recorded=false写成已保存。TD端[候选消费者](../../touchdesigner/t01_telemetry_panel/t02_operator_client.py)按请求相关字段核对结果，串行收发，不自动重试或更换请求ID。

## 已验证与待交付

本机TCP覆盖两组身份、去重/重连、授权拒绝、版本/字段/动作拒绝、三处写入失败，以及核心中止和Unity ACK分离。TD自带Python3.11.10在同一P-02代理上实际发送标记和中止，两组各有两对请求/结果原件，封存/重放通过；Unity ACK和研究输入为合成，没有TOE界面、设备或真人操作视频。

UI13告警历史/确认、UI14/15实际按钮/确认、UI16审计查看与实际主题布局仍需接入并验证；告警确认不能改质量或会话。UI17–20导出扩展保持原范围。原READY/未领取身份、签收和正式参数不变，真实研究准入仍须原对应凭证。
