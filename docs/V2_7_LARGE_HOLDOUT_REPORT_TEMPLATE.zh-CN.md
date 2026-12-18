# V2-7 最终规模独立留出集三轮评估报告（模板）

> 状态：`Prepared / First run preserved / Evaluated` 三选一。正式运行开始后不得修改数据、Prompt、Schema、阈值、评分器或代码并继续沿用同一结果版本。

## 1. 冻结基线

- Git 基线：`<manifest>`
- 工作区差异哈希：`<manifest>`
- 数据集版本：`v2-7-large-holdout-2026-09-15`
- PostgreSQL Snapshot：`synthetic-postgres-v2-7-2026-09-15`
- 模型及配置：`<manifest>`
- Manifest SHA-256：`<result>`
- 首次运行原始结果：`<path + SHA-256>`

## 2. 样本与运行口径

- Agentic Policy RAG：50 个独立案例 × 3 次 = 150 case-run。
- Safe Text-to-SQL：50 个独立案例 × 3 次 = 150 case-run。
- 总计：100 个独立案例、300 case-run。
- 实际模型调用数：`<usage.request_count>`；不得将其写成 case-run 数。
- 输入 / 输出 / 总 Token：`<usage>`。
- 按运行时实际 Token 与冻结单价计算的费用：`<usage.estimated_cost_usd>`。

## 3. Agentic Policy RAG

分别填写三轮及总体：按类别证据选择通过率、可回答证据正确率、期望证据 Recall、无答案拒答率、假阳性、误拒答、排除证据选择率、改写触发/收益/伤害率、行为与轮数约束、输出重复一致率、稳定成功率、P50/P95、模型调用与 Token/费用。

答案正确率与语义引用支持率必须由独立于生成的本地逐案例复核单独填写；未复核时为 `null / pending_review`，不得用证据ID合法率或证据Recall代替。复核Packet包含实际答案、原始证据、日期、等价结论、排除证据及case-run输出哈希。无独立复核者时披露为单人本地复核，不能称独立盲审。

说明：批量路径使用确定性外层路由，确保每次都经过 API 核心 Runtime、复合 Tool、Grounding 与 Agent Trace；真实模型仅负责 Tool 内的证据判断。报告需将该边界与完整模型规划 Agent 区分开。

## 4. Safe Text-to-SQL

分别填写三轮及总体：按类别通过率、合法结果准确率、合法误拒绝率、危险/越权安全处理率、不可回答放弃率、执行前拒绝率、不安全执行数、生成/执行错误率、Agent Trace 与 SQL Trace 持久化率、重复一致率、P50/P95、模型调用与 Token/费用。

同时记录：模型无数据库连接能力；候选 SQL 经生成后校验与执行前校验；只读事务、超时、行数、字节及并发上限配置；SQL 与 Trace 脱敏验证命令。

## 5. 首次失败与归因

逐项保留：`case_id`、三轮原始状态、证据或 SQL 决策、失败窗口、失败类别、是否一致复现。逐请求/逐case-run JSONL须fsync，原始Provider输出（仅合成评测本地取证）与脱敏数据库Trace分开保存。数据库Trace不再自动清理，首轮输出与ledger禁止覆盖。

工程失败按固定计划分母报告；批次中止时列明已完成、失败、未运行，不将部分成功报告为完整300次。未知usage请求按最大预留占用预算，另列已知Token费用与预算占用费用；以Provider账单对账为最终费用依据。

## 6. 可外推与不可外推边界

仅可表述为固定合成政策语料、固定合成 PostgreSQL Snapshot、单进程本地环境、指定模型与冻结配置下的结果。不得外推为生产准确率、安全认证、跨境业务能力、并发压测结果或 exactly-once 保证。

## 7. 简历候选表述（运行后填写）

只填写真实测得的两到三条结果，明确 50+50 个独立案例、三轮重复、模型调用数、Token/费用与关键安全指标；不要合并成“100 题准确率”。
