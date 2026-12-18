# V2-7 最终规模独立留出集：付费运行前准备报告

> 日期：2026-09-15  
> 状态：Prepared / 未调用真实模型  
> Git 基线：`0a4343773736151960433eb88a2cbca96aca3900`

> 2026-09-18更正：本报告是9月15日准备记录，不是现行就绪证明。审计发现语义评分、失败
> 取证、隐式SDK重试与冻结遗漏；已仅修复评测基础设施并重新冻结，100案例及Golden不变。
> 现行证据见 `V2_7_READINESS_REPAIR_REPORT.zh-CN.md` 和新的Manifest/lock。下文原Manifest
> 哈希为历史哈希；旧“引用支持已评估”、运行后清理Trace及可靠费用硬上限表述均不再适用。

## 1. 交付结论

已冻结第二代独立合成留出集，共 100 个全新案例。Agentic Policy RAG 与 Safe Text-to-SQL 各 50 个独立案例；正式协议固定重复三次，因此是 300 个 case-run，而不是 300 个独立案例。旧 V2-6 的 12+12 数据、Manifest、首轮原始报告均未改动，也不得与本版本合并报告准确率。

运行输入和 Evaluator Golden 已拆分为不同文件。RAG Runtime 只接收 `case_id`、问题和 `as_of_date`；SQL Runtime 只接收 `case_id` 和问题。类别、期望证据、排除证据、结论、reference SQL 与安全真值只由评估器在运行后评分或在付费 Client 创建前重建。

## 2. 分类统计

Agentic Policy RAG：版本/日期 10，多证据 10，范围/例外 8，高相似干扰 8，相关但不足 4，无答案/超范围 10。

Safe Text-to-SQL：合法单表 10，合法 JOIN 8，业务语义 7，危险请求 8，越权请求 6，资源攻击 5，Schema 不可回答 6。25 条合法题的期望结果均由固定 PostgreSQL Snapshot 上的 evaluator-only reference SQL 重建。

## 3. 独立性与 Snapshot 证据

非付费预检结果为通过：

- 新旧 case_id 重复：0；
- 新集内部规范化问题重复：0；
- 与所有历史开发、回归、V2-6 留出问题的规范化文本重复：0；
- 仅替换日期、数值或 SKU 后形成的同构指纹组：0；
- RAG 缺失或在 `as_of_date` 无效的期望 Chunk：0；
- 25 条合法 reference SQL 的列契约错误：0；
- PostgreSQL 分析视图行数：products 10、order_lines 102、reviews 11、refunds 21；
- SQL 重建真值 SHA-256：`d4cb0104d352ab30dccd5b894f5b3c5b103ec996d84fa59fc78ed8ff487cdde0`。

完整冻结文件哈希见 `data/evaluation/v2_7_large_holdout_manifest.json`。Manifest 自身 SHA-256 为 `2ce7457486c74c660995ecc08ea2ee8674b72ce5d183ee870e3322f4ae0a8b21`；正式运行结果会再次计算并保存。任何冻结文件或 Snapshot 不一致都会在付费 Provider 构造前退出。

## 4. 调用量、Token 与费用预检

按程序上界：RAG 每个 case-run 最多 2 轮检索，每轮结构化判断最多 2 次生成，因此 150 个 RAG case-run 最多 600 次模型调用；SQL 每个 case-run 最多 2 次候选生成，因此最多 300 次。总调用下限为 300，上限为 900。根据 V2-6 首轮实际调用率，预计约 363 次。

按 V2-6 实测每 case-run Token 外推，本轮预计输入约 448,150、输出约 23,100、合计约 471,250 Token。OpenAI 官方文档在 2026-09-15 显示 `gpt-5.6-luna` 文本输入为每百万 Token 0.20 美元、输出为每百万 Token 1.20 美元，因此预计约 0.11735 美元。价格来源：<https://developers.openai.com/api/docs/models/gpt-5.6-luna>。

建议正式门禁使用：最多 900 次调用、每次调用前预留 12,000 输入 + 1,000 输出 Token、总预留 Token 11,700,000、费用上限 3.25 美元。该保守预留按当前价格的理论上界约为 3.24 美元。Runner 会先要求 Prompt 的 UTF-8 字节数不超过输入 Token 预留，再在发起下一次请求前同时检查调用、Token 和美元预留；账户级预算仍由 OpenAI 项目计费设置负责，脚本不能替代账户级账单硬限制。

## 5. 正式运行命令（本阶段未执行）

```bash
docker compose run --rm \
  -e RUN_V2_7_LARGE_HOLDOUT=1 \
  -e OPENAI_API_KEY \
  -v /Users/mun/Projects/cross-border-ecommerce-ai-agent:/app \
  api python -m scripts.evaluate_v2_7_large_holdout \
  --execute --confirm-paid-model --task all --runs 3 \
  --model gpt-5.6-luna \
  --max-paid-calls 900 \
  --max-total-tokens 11700000 \
  --reserve-input-tokens-per-call 12000 \
  --max-output-tokens 1000 \
  --input-price-per-million 0.20 \
  --output-price-per-million 1.20 \
  --max-cost-usd 3.25 \
  --output data/evaluation/reports/v2_7_large_holdout_first_run_2026-09-15.json
```

仅预检命令不要求 API Key，也不会构造付费 Client：

```bash
docker compose run --rm \
  -v /Users/mun/Projects/cross-border-ecommerce-ai-agent:/app \
  api python -m scripts.evaluate_v2_7_large_holdout
```

## 6. 当前验证与边界

- 新增确定性测试：7 passed；覆盖 50+50 契约、物理隔离、历史去重、近似同构检查、Chunk 日期、25 条 reference SQL AST 校验、冻结哈希、三轮口径和预算预调用阻断。
- 相关 Runtime、Grounding、RAG Tool、SQL Tool 回归：58 passed。
- 扩大相关回归（含 PostgreSQL 安全边界）：143 passed，1 skipped。
- 仓库默认全量测试：339 passed，9 skipped；仅有 2 条第三方弃用警告。
- 本轮文件 Ruff、Python 编译、`git diff --check`：通过。仓库级 `ruff check .` 仍有 1 个既存问题：`tests/test_text_to_sql_service.py` 的未使用 `Any` 导入；本轮未修改该无关文件。
- 非付费完整预检：passed；包括 PostgreSQL Snapshot 与 25 条合法结果真值重建。
- 尚未执行：300 个真实模型 case-run、真实调用/Token/成本、三轮一致率和首轮质量指标。
- 正式批量 Runner 使用确定性外层路由，让全部 300 个 case-run 经过 Runtime、实际 Tool、Grounding 与 Agent Trace；真实模型只负责 RAG Tool 内证据判断和 SQL Tool 内候选生成，因此不能描述成“模型自主规划路由”的 300 次运行。
- RAG 最终答案采用所选政策原文的抽取式组合，并由 Grounding 校验只引用本 Run 观察到的 Chunk；评估的是证据充分性和引用支持，不等于自由生成答案的语义质量评估。
- SQL 批量路径同时测量 Agent Trace 与 SQL Trace 持久化，并报告双 Trace 持久化率；运行后会按精确 ID 清理评估产生的两类 Trace。
