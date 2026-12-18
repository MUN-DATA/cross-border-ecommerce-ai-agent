# Data & Knowledge AI Agent

**面向电商运营风险与政策分析的可追踪、可评估 Agent 后端**

Python · FastAPI · PostgreSQL · OpenAI Responses API · Agentic RAG · Safe Text-to-SQL

[![Tests](https://github.com/MUN-DATA/cross-border-ecommerce-ai-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/MUN-DATA/cross-border-ecommerce-ai-agent/actions/workflows/tests.yml)

本项目实现自研 Agent Runtime，通过工具调用联合结构化经营数据与政策知识，提供带证据的分析结果、受控执行、故障处理和离线评估。业务数据与政策均为合成数据，项目为独立工程原型。

## 项目亮点

- **Agent Runtime**：统一 Tool Registry、Function Calling、参数校验、步骤预算、超时、有限重试、引用闭包与 Run/Step/Attempt 三层 Trace。
- **Agentic RAG**：政策版本和生效日期过滤，证据充分性结构化判断，最多两轮检索、一次改写，支持证据不足拒答。
- **Safe Text-to-SQL**：模型生成候选 SQL，AST 双重校验、专用只读数据库角色、事务及行数/字节/超时/并发限制、脱敏 Trace。
- **Evaluation**：固定案例、独立合成留出集、模型与数据配置冻结、逐次调用记录、失败归因和检索性能对照。

## 评估结果

| 实验 | 已验证结果 | 证据 |
| --- | --- | --- |
| Agent 联合任务 | 8 个固定合成案例 × 3 轮，24/24 通过 | [原始报告](data/evaluation/reports/agent_task_v2_real_baseline_3runs_2026-08-16.json) |
| Agentic Policy RAG 留出集 | 12/12，含 4 条无答案拒答；期望证据 Recall 1.0 | [原始报告](data/evaluation/reports/agentic_policy_vector_v2_6_holdout_first_run_2026-09-13.json) |
| Safe Text-to-SQL 留出集 | 12/12，含合法、危险、越权、不可回答场景；不安全执行 0 | [原始报告](data/evaluation/reports/text_to_sql_v2_6_holdout_first_run_2026-09-13.json) |
| Reranker 性能对照 | 固定 24 题、三轮本地实验，热运行 P95 中位数 437.35 → 263.19 ms（下降 39.8%），Recall/MRR/nDCG 保持一致 | [实验报告](data/evaluation/reports/policy_reranker_v2_6_candidate_reduction_2026-09-13.json) |
| 自动化测试 | 356 项通过、9 项跳过；另有 16 项真实 PostgreSQL 安全与持久化集成测试通过 | [验证记录](docs/V2_7_READINESS_REPAIR_REPORT.zh-CN.md) |

结果适用于各自固定合成数据、模型配置和验证环境。RAG 留出成绩来自证据选择及拒答评分，答案逐句语义质量需另行复核。SQL 留出成绩包含模型主动放弃；AST 拒绝与权限边界另有真实数据库及确定性安全测试。

V2-7 已建立 RAG 与 SQL 各 50 条新案例并通过冻结及数据库预检，计划各重复三轮。正式模型运行与语义评分尚未完成。[预检结果](data/evaluation/reports/v2_7_readiness_preflight_2026-09-18.json)

## 业务示例

> 以 2026-08-14 为分析日，比较 SKU-001 前后两个 30 天窗口的退款申请率，并结合当前有效的质量退款政策给出运营建议。

固定合成数据的预期结果为：

- 前期退款申请率 10%（1/10），当期 40%（4/10），上升 30 个百分点。
- 返回关联的退款原因与评论证据，结合当日适用的政策条款。
- 最终回答包含结论、关联信号、政策依据、运营建议以及限制，并引用本次运行观察到的证据 ID。

[业务真值与验证契约](docs/V2_OPERATIONS_INVESTIGATION_CONTRACT.zh-CN.md) · [三轮任务原始报告](data/evaluation/reports/agent_task_v2_real_baseline_3runs_2026-08-16.json)

## 系统架构

```mermaid
flowchart TD
    A["FastAPI / Agent Request"] --> R["Agent Runtime"]
    R --> P["Decision Provider"]
    P --> R
    R --> T["Tool Registry / Executor"]
    T --> S["Controlled SQL Analytics"]
    T --> K["Policy RAG / Agentic RAG"]
    T --> Q["Safe Text-to-SQL"]
    S --> DB[("PostgreSQL")]
    K --> IDX["Date-filtered vector index"]
    Q --> V["AST validation / read-only executor"]
    V --> DB
    T --> R
    R --> G["Grounding / final answer"]
    R --> TR["Run / Step / Attempt Trace"]
    TR --> DB
    E["Offline Evaluation"] --> R
    E --> O["Versioned reports"]
```

默认请求使用预定义 SQL 分析与普通政策检索。Agentic RAG 和 Safe Text-to-SQL 由请求显式开启；外层复合工具禁止整段重试，避免重复生成与执行。Hybrid Search（BM25 + Vector + RRF）和 Cross-Encoder Reranker 提供可切换的离线检索对照；默认应用使用 Vector。

## 快速开始

需要 Docker 和 Docker Compose。以下基础 SQL 演示无需模型密钥。

```bash
git clone https://github.com/MUN-DATA/cross-border-ecommerce-ai-agent.git
cd cross-border-ecommerce-ai-agent
OPENAI_API_KEY= docker compose up --build -d
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/health/database
curl http://127.0.0.1:8000/products/2/risk
curl http://127.0.0.1:8000/tools
```

API 文档：<http://127.0.0.1:8000/docs>。首次启动初始化合成数据、分析视图、只读角色和 Trace 表。已有数据卷需按顺序应用新增 SQL 迁移。

### Agent 调用（使用自己的模型凭证）

配置本地 `.env` 中的 `OPENAI_API_KEY`（参考 [.env.example](.env.example)），重新创建 API 容器。模型调用可能产生费用。

```bash
docker compose up -d api
curl -X POST http://127.0.0.1:8000/agent/runs \
  -H 'Content-Type: application/json' \
  -d '{"query":"比较SKU-001前后两个30天窗口的退款申请率，并结合适用政策给出建议。","as_of_date":"2026-08-14","policy_retrieval_mode":"agentic"}'
```

Safe Text-to-SQL 示例请求体：

```json
{"query":"按商品类别统计商品数量","enable_safe_text_to_sql":true}
```

结束演示后执行 `docker compose down`，保留数据库和模型缓存卷。

## 测试与复现

默认测试使用 Mock 和隔离夹具，无需付费模型。

```bash
python -m pip install -r requirements.txt
python -m pytest -q -p no:cacheprovider
```

真实 PostgreSQL 安全与 Trace 集成：

```bash
docker compose run --rm -e OPENAI_API_KEY= \
  -e RUN_POSTGRES_INTEGRATION=1 -e RUN_AGENT_PERSISTENCE_INTEGRATION=1 \
  -v "$PWD:/app:ro" api python -m pytest -q -p no:cacheprovider \
  tests/integration/test_text_to_sql_database_boundary.py \
  tests/integration/test_agent_run_persistence.py
```

V2-7 预检使用冻结的 Docker 依赖环境，完整命令及版本约束见[评测协议与验证报告](docs/V2_7_READINESS_REPAIR_REPORT.zh-CN.md)。

## 核心代码

| 模块 | 入口 |
| --- | --- |
| Agent Loop、Grounding、Trace | [app/agent](app/agent) |
| 工具协议、注册、执行与预算 | [app/tools](app/tools) |
| 政策检索与有界改写 | [app/retrieval](app/retrieval)、[app/rag](app/rag) |
| SQL 安全执行 | [app/text_to_sql](app/text_to_sql) |
| 数据访问与持久化 | [app/repositories](app/repositories)、[sql](sql) |
| 评估器及数据 | [app/evaluation](app/evaluation)、[data/evaluation](data/evaluation)、[scripts](scripts) |

## 技术文档

- [运营风险调查任务契约](docs/V2_OPERATIONS_INVESTIGATION_CONTRACT.zh-CN.md)
- [Agentic RAG 接入与验证](docs/V2_6_AGENTIC_RAG_INTEGRATION_REPORT.zh-CN.md)
- [检索对照实验与评估契约](docs/V2_4_RETRIEVAL_EVALUATION_CONTRACT.zh-CN.md)
- [Safe Text-to-SQL 安全契约](docs/V2_5_TEXT_TO_SQL_SECURITY_CONTRACT.zh-CN.md) · [应用接入](docs/V2_6_SAFE_TEXT_TO_SQL_INTEGRATION_REPORT.zh-CN.md)
- [留出集与性能实验报告](docs/V2_6_HOLDOUT_AND_PERFORMANCE_REPORT.zh-CN.md)
- [V2-7 评测可信度与冻结验证](docs/V2_7_READINESS_REPAIR_REPORT.zh-CN.md)
- [演示流程](docs/V2_6_DEMO_RUNBOOK.zh-CN.md)

## 当前边界

本地部署原型，业务范围为通用电商分析；国家、地区、跨境物流与币种分析尚未实现。HTTP 等待超时无法保证底层远端取消，单进程并发限制和固定数据集测试无法覆盖生产负载。完整评测的费用、稳定性及语义质量将在正式运行后报告。
