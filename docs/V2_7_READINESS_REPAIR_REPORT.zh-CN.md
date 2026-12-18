# V2-7 评测可信度最小修复

> 2026-09-18；仅项目一；没有付费调用、Git提交推送或业务功能扩展。
> 状态：Verified（确定性故障测试 + PostgreSQL安全/持久化集成 + 非付费预检）。
> 正式300次case-run及运行后语义复核尚未完成。

## 修复范围

1. **评分分层**：检索证据、无依据拒答、改写、行为/轮数约束，与SQL结果、安全拒绝、生成/执行
   错误分别报告。原 `answerable_correct_rate` 的语义在新入口明确为证据正确率。
   引用ID校验只证明本Run闭包，不证明语义支持。最终RAG回答仍是确定性原文抽取，不新增生成阶段。
2. **答案语义复核**：运行后生成包含实际答案、原始证据、日期及Golden等价结论的Evaluator-only
   Packet；每条评分绑定case-run哈希，须填写答案正确性、引用支持及理由，未填写时为null而非pass。
   引用支持只对实际回答适用，无答案输出为N/A。复核者不独立时必须披露，不能称独立盲审。
3. **失败取证**：逐请求、逐案例fsync JSONL，与数据库Trace独立。保存原始Provider文本，包括
   无效/空结构响应；保存原始Tool结果、终态Runtime、逐案例评分和失败类型。不保存Prompt、密钥
   或原始异常文本。只有合成数据允许进入此本地原始取证账本，SQL数据库Trace继续保持脱敏。
   首轮文件与全局正式尝试claim排他创建；不再自动删除评测Agent/SQL Trace。
4. **调用与预算**：SDK `max_retries=0`，仅原有生成层有界恢复；Provider请求timeout=25秒，
   Runtime等待=30秒。串行锁覆盖预留—派发—结算，未知usage保留最大预留，不视为免费；超时、
   超预算或账本故障停止新派发。分别报告真实派发、预留次数、已知Token/费用、未知用量及在途请求。
5. **固定分母与稳定性**：调度计划固定RAG150/SQL150；中止批次列明已启动、已记录、工程失败和
   未运行。输出一致性比较实际证据/答案或SQL列与行，忽略SQL每Run证据UUID；稳定失败不等于
   稳定成功，另报stable_success_rate。两个任务不能合并一个准确率。
6. **冻结与Snapshot**：冻结89项本地代码/评分器、语料、Schema、迁移、数据、历史资产及运行输入，
   另固定Docker Python/完整依赖环境、检索参数、模型/预算/timeout和Manifest lock。
   CLI不能静默改模型/价格/Token上限；费用cap只允许收紧，正式两任务必须共享同一guard。
   同行数数据漂移通过完整分析数据哈希发现；视图/字段/角色也计算实际哈希。独立Reader身份、默认
   只读、基础表/Trace不可读、Reader数据与Snapshot一致，均在付费Client前检查。

## 未改变与独立性边界

100个新case_id、问题、Golden、业务Prompt、政策语料、Schema语义与检索质量参数没有调优。
RAG仍50题，SQL仍50题，三轮仍300次case-run。新旧ID、规范化问题、结构指纹检查均零重叠，
期望Chunk存在且日期适用。自动指纹并不能证明所有语义同构已被排除，也不能证明作者从未看过
案例；创建期做过Golden reference SQL的AST合法性整理，不应声称“从未参与任何资产调试”。
本轮没有以新留出模型输出来调优代码/Prompt，也没有增加留出样本。

旧V2-6 Manifest、12+12数据/真值和两份首次结果按原哈希复核，保持只读，不合并成绩。
9月15日准备Manifest历史哈希记录在现行Manifest中；现行冻结是付费首轮之前的修复版本。

## 验证

- 本地全量：`conda run -n ecommerce-agent python -m pytest -q -p no:cacheprovider`：
  356 passed，9 skipped，1条既有第三方弃用警告；新增故障修复专项17 passed。
- PostgreSQL安全与持久化：Compose中清空API Key，启用两个数据库集成开关，执行
  `tests/integration/test_text_to_sql_database_boundary.py` 与
  `tests/integration/test_agent_run_persistence.py`：16 passed。
- 非付费完整预检：下面命令通过；含89项哈希、环境、历史保护、去重、日期、Snapshot、25条SQL
  AST/reference结果重建和Reader边界。`paid_model_called=false`。
- 本轮文件Ruff、编译与 `git diff --check`；仓库级Ruff仍有原存
  `tests/test_text_to_sql_service.py:1` 未使用Any导入，不为本轮评测修复改动无关测试。
- 初次专项冻结测试曾因尚未刷新Manifest失败，随后完成重新冻结；没有模型调用。

最终Manifest SHA-256：`b5d2b01d997ec2231ad804a138654dd69ff69ab389e783b64828a9af5d72a0a3`。
机器可读预检：`data/evaluation/reports/v2_7_readiness_preflight_2026-09-18.json`。
四份V2-7案例/Golden SHA-256与9月15日完全一致；原25题SQL真值重建hash也保持一致。

修改文件：Provider；V2-7契约及新audit模块；正式Runner、freeze检查入口、语义复核入口；
V2-7两份测试；Snapshot（补完整内容/Schema指纹）、Manifest、lock与新预检结果；
README、项目状态、准备报告更正、报告模板及本报告。已有无关工作区修改保留，项目二未操作。

```bash
docker compose run --rm -e OPENAI_API_KEY= \
  -v /Users/mun/Projects/cross-border-ecommerce-ai-agent:/app:ro \
  api python -m scripts.evaluate_v2_7_large_holdout
```

正式费用授权仍需单独确认。拟用参数保持300—900次有界模型派发；预算触发或初始化失败时实际
调用可能少于300。冻结历史单价输入0.20/输出1.20美元每百万Token，预估363次、471250 Token、
0.11735美元仅是旧12题外推，不是实测结果或当前账单承诺。建议本地cap仍3.25美元。

## 运行后复核命令（无模型调用）

```bash
python -m scripts.review_v2_7_semantics \
  --ledger <first-run.ledger.jsonl> --output <review-packet.json>
# 逐条填写答案/引用评分、reviewer和rationale，保留输出hash；不要修改首轮ledger。
python -m scripts.review_v2_7_semantics \
  --ledger <first-run.ledger.jsonl> --reviews <filled-review-packet.json> --output <semantic-summary.json>
```

复核Packet与Golden只能给Evaluator/复核者，不能作为模型输入。必须完整150次RAG输出，才生成
正式语义复核Packet；中止批次继续报告失败，不能伪装为全量评测。正式尝试后禁止重新冻结并以
新输出覆盖第一次结果。新正式运行命令沿用准备报告，但固定 `--task all`、同一预算和已冻结Docker环境。

## 剩余边界与面试口述

本地停止派发、HTTP timeout与Runtime停止等待不证明远端取消；未知usage需要账单对账。
UTF-8预留及冻结单价只是本地保守费用门禁，无法保证Provider账单绝对封顶。
依据OpenAI Docs核查SDK与应用重试分层：[官方速率限制说明](https://developers.openai.com/api/docs/guides/rate-limits)。
没有新增生产准确率、安全认证、负载或跨境业务证据。

可表述为：“为最终规模留出评测修复计数、预算和失败取证；将证据选择与答案语义、SQL正确性
与安全处理分层报告，并在付费Client创建前验证冻结环境、真实Snapshot与专用Reader边界。”
不能先填新留出准确率或稳定性成绩。

理解检查：

1. 为什么引用ID合法不能证明引用支持结论？
2. 为什么超时且usage未知仍要占用预留费用？
3. 三次失败输出一致，为什么不能称稳定成功？
4. 为什么同样行数的数据库仍需要内容哈希？
