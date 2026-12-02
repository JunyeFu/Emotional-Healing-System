# 数据分析入口

当前按2.2实收版本准备数据。A为预设目标外环，B为天气原生目标及ACC近景粒子，两组共用固定步骤、ACC白圈和目标气流声。目标A、B各15人，每人一组、四天气逐人洗牌，每天气200秒。 [现行实验设计](../project/current-design-20261115.md)

## 当前可用材料

截至2026-11-22，实验有30人的设备记录和30对前后测，A、B各15人。前期190份筛选问卷单独汇总。

01号使用已归档的逐题问卷，02–30号使用收到的前后测表。先按编号和前后测标记配对，再按题项数据计算分数。日期、提交时间、场次完成或重开状态、设备覆盖均不参与问卷统计。同一编号的同阶段答卷内容冲突时，使用已确认的版本。

原件和逐人得分保存在仓库外。A/B比较按同一编号关联参与者组别。

## 11月22日实收分析结果

已复算30对问卷。NA平均下降6.60分，95% CI [−9.46, −3.74]。前测校正后B−A为+0.77分，95% CI [−3.42, 4.96]。 [实收分析报告](D:/Agent/srp-local-data/analysis/observed-effects-20261122/report.md)

前期筛选共190份可计分问卷，原始页和排序计分页按同一编号对应。筛选NA、PA、EWB的均值分别为24.94、31.24、6.30分，实验前测分别为25.27、26.07、0.80分。两批资料的比较使用描述性统计。 [汇总数据](D:/Agent/srp-local-data/analysis/observed-effects-20261122/screening-summary.json)

11 月 23 日补做胸带节律的事后比较。对四种天气都有有效中段窗的 29 人，按实际目标计算的加权平均绝对误差为 1.22 次/分，在计算中对调 5、6 次/分后为 1.76 次/分。配对平均差为 +0.54 次/分，95% CI [0.37, 0.71]。 [两档目标的比较方法与结果](D:/Agent/srp-local-data/analysis/observed-effects-20261122/report.md#相邻目标的胸带主频比较)

## 实验结束后的论文复分析

190 份筛选原表的 NA、PA 样本内 Cronbach α 为 0.874、0.815，四分位区间分别为 20–30、28–35 分。30 名实验参与者中 22 人前测 PA 低于 28 分。25 名 NA 下降者的 PA 下降、持平、上升人数分别为 13、5、7。

在 29 人的四个有效中段窗中，炙热、暴雪和褪色分别有 16、23 和 23 人在共同目标 6 ± 1 次/分内。按人累计，0／1／2／3 种天气在范围内的人数为 1／4／14／10。用原目标加权平均绝对误差预测同一人的后测 NA，校正前测 NA 和组别，HC3 斜率 +0.39 分/(次/分)，95% t 区间 [−0.44, 1.22]，自由度 25。逐人留一斜率范围为 +0.28 至 +0.61。加权误差的组均值为 A 组 1.83（15 人）、B 组 0.58（14 人），B−A 为 −1.25 次/分 [−2.75, 0.25]。这些节律分析均为事后探索。 [复分析脚本](../../agent/tools/analyze_srp_session_evidence.py) · [汇总结果](D:/Agent/srp-local-data/analysis/observed-effects-20261122/session-evidence.json) · [现稿图 5](../paper/figures/affect/fig-05-rhythm-comparison.pdf)

使用项目分析环境运行脚本，参数 `--analysis-dir` 指向含 `participant-scores.csv` 和 `windows.csv` 的本批分析目录，`--screening` 指向筛选原表，`--xlsx-deps` 可指定已安装 openpyxl 的 site-packages。只向本批目录写入 `session-evidence.json` 汇总。

## 本批后续分析顺序

1. 按参与者编号及表单前后测标记整理答卷，每人纳入一对。筛选问卷单独汇总。
2. PA、NA各10题求和，EWB＝PA−NA，三项变化均为后测减前测。NA主要，PA及EWB补充，缺题按分量及差值依赖留空。 [计分规则](../../agent/design/questionnaire-scoring-20261115.md)
3. A/B比较按参与者组别以前测NA校正后测NA，报告B−A、HC3双侧95%区间和有效人数。 [统计候选](../../agent/tasks/U12-04/outputs/sap.md)

## 11月17日旧接收批次复算

旧接收批次位于 `D:/Agent/srp-local-data/analysis/received-study-20261117/`。以下命令用于复现当时依照30人表生成的接收、问卷和得分文件，既有研究流水线的正式随机及四顺序字段属于对应历史设计。

```powershell
& agent/local/venvs/analysis/Scripts/python.exe -B agent/tools/prepare_received_study.py `
  --allocation agent/local/artifacts/allocation-30-20261115/allocation.json `
  --records D:/Agent/srp-local-data/experiment-records `
  --scores D:/Agent/srp-local-data/questionnaire-scores `
  --out D:/Agent/srp-local-data/analysis/received-study-<新批次>
```

程序只读取接收目录中的记录ZIP元数据及已经核对的规范化逐题CSV。原DOCX未标记而经用户补充的答案继续消费既有逐题CSV；不要直接重新导入未标记DOCX覆盖补充答案。多个同编号记录或计分版本须先核定采用版本，不自动挑最新或合并。

[既有分析软件与输入契约](../../agent/modules/srp_analysis/README.md) · [论文初稿](../paper/manuscript.md)
