# 可扩展企业级 AI Agent 平台原型：项目总纲

> 技术定位：可追踪、可评估的企业级数据与知识 Agent 平台
> 当前场景：电商运营风险与政策分析
> 目标岗位：中大厂 AI 应用 / Agent-RAG / AI 后端 / 数据 Agent
> 文档状态：活文档
> 最后更新：2026-08-14

## 1. 项目目标

构建以 Python 后端为基础的可扩展数据与知识 Agent 平台原型。系统以电商运营风险与政策分析作为当前演示场景，动态选择 SQL 与 RAG 等工具完成多步骤任务，并提供数据依据、文档引用、错误恢复、执行追踪和可重复评估。

当前业务边界：

- 已实现能力覆盖通用商品风险指标查询与平台政策检索；
- 当前数据模型尚未覆盖国家/地区、平台、币种、税费、关务或跨境物流，不得对外宣称已实现跨境业务能力；
- 跨境电商保留为可选扩展方向，是否投入由目标 JD、业务价值和剩余时间共同决定；
- 平台核心不依赖电商领域，但V2应先把一个运营分析任务做深，再考虑第二业务场景。

项目不是普通 PDF 知识库聊天、单次 LLM API 调用、模板化框架拼装、复杂多 Agent 演示、Claude Code 复刻或模型训练项目。

项目要证明：

- 能把 AI 接入真实后端与数据系统；
- 理解 Agent 如何决策、调用工具并完成任务；
- 能处理错误、状态、上下文、追踪和评估；
- 能用测试与指标而非主观 Demo 证明质量；
- 能根据真实中大厂 JD 持续校准。

## 2. 典型业务任务

当前已验证核心问题：

> “分析商品 2 的经营风险，并结合适用的售后政策给出建议。”

V2目标演示问题（Planned，尚未实现）：

> “分析 SKU-001 最近 30 天退款率上升的原因，结合差评内容和当前有效的平台售后政策给出可验证的运营建议。”

V2目标路径：

1. FastAPI 接收请求，Pydantic 校验；
2. Harness 创建 `request_id`、`session_id`、`run_id`；
3. Agent 判断需要业务数据和政策知识；
4. SQL Tool 查询订单、退款、评分和评论趋势；
5. Agent 识别主要异常原因；
6. RAG Tool 检索相关政策条款；
7. 证据不足时有限改写查询或拒答；
8. Agent 综合数据与引用生成建议；
9. 保存工具调用、耗时、错误、成本和结果；
10. Evaluation 对任务完成、工具选择和引用评分。

## 3. 总体架构

```text
Client / Streamlit / API Consumer
               ↓
          FastAPI API
               ↓
      Agent Runtime / Harness
      ├── Context Builder
      ├── Agent Loop
      ├── Run State
      ├── Retry / Timeout / Recovery
      ├── Tracing / Online Telemetry
      └── Tool Registry / Executor
          ├── Controlled SQL Analytics Tool
          ├── RAG Policy Tool
          ├── Review Analysis Tool（后续）
          └── Report Tool（后续）
          ↓                ↓
   PostgreSQL         Document / Vector Index
          ↓                ↓
       Business Data     Policy Knowledge
               ↓
   Offline Evaluation Harness
```

## 4. 核心模块

### 4.1 API 与数据层

- FastAPI、Pydantic、统一错误响应；
- PostgreSQL、SQLAlchemy、迁移和种子数据；
- 商品、订单、评论、退款、政策文档；
- `agent_runs`、`tool_calls`、`evaluation_results` 按真实需要逐步加入；
- 主键、外键、约束、索引、事务与数据来源说明。

### 4.2 Tool 协议

工具统一包含：

- `name`
- `description`
- `input_schema`
- `output_schema`
- `run(tool_input)`：由具体工具实现，接收已经校验的输入；
- `invoke(arguments)`：当前统一调用入口，负责原始参数与返回结果校验；
- 结构化成功/错误返回

当前与下一批工具：

1. `get_product_risk`：当前已实现的受控只读 SQL 分析工具；
2. `search_policy`：当前已实现并注册的普通 RAG 政策检索工具；
3. `safe_text_to_sql`：后续独立能力，不属于当前受控 SQL 工具。

当前 `ToolRegistry.invoke()` 通过工具的 `invoke()` 完成发现和统一调用。后续 Harness 阶段若增加独立 `ToolExecutor`，它负责跨工具的超时、重试、错误包装和 Trace；不得再创建与现有 `BaseTool.run()/invoke()` 重复的第二套工具协议。

#### 受控 SQL 与 Text-to-SQL

- **Controlled SQL Analytics Tool**：开发者预先定义查询语义、允许的参数、仓储函数和只读边界；当前 `get_product_risk` 属于此类；
- **Safe Text-to-SQL**：模型根据自然语言生成或构造受约束 SQL，需要表/列白名单、只读权限、语法解析、行数/时延限制与执行前校验；当前尚未实现。

README、总纲和面试表达不得把两者混称。

### 4.3 Agent Runtime / Harness

MVP 状态机：

```text
RECEIVED
→ PLANNING
→ TOOL_REQUESTED
→ TOOL_RUNNING
→ OBSERVATION_READY
→ PLANNING / COMPLETED / FAILED
```

必须具备：

- 最大步骤数和工具白名单；
- 参数校验和单工具超时；
- 有上限的重试和重复调用检测；
- 追问、拒答、降级和终止；
- Run State 持久化；
- Trace。

### 4.4 RAG 与 Agentic RAG

第一版普通 RAG：

- 文档解析、清洗和 Chunking；
- Embedding、向量检索、Top-K；
- 带来源引用；
- 固定测试问题。

第二版可加入 BM25、向量混合检索、RRF、可选 Reranker 和检索评估。

Agentic RAG 只能在普通 RAG、Tool Registry、Agent Loop 和基础 Trace 验证后增加：

- 是否检索判断；
- 查询拆分/改写；
- 检索结果自检；
- 有限重试；
- 无依据拒答；
- Token、时延和轮数限制。

### 4.5 Context Engineering

Context Builder 按任务动态选择系统指令、当前请求、必要历史摘要、可用工具、Tool Observation、SQL 结果、RAG 证据与 Token 预算。禁止无差别塞入全部历史、原始数据库行或全部文档片段。

### 4.6 Tracing 与 Evaluation

每次运行记录 request/session/run ID、步骤、工具名、脱敏参数、结果摘要、错误、重试、Token/成本、延迟与最终状态。

- 在线运行数据采集属于产品 Harness / Tracing；
- 批量执行固定任务、打分、回归比较和报告生成属于离线 Evaluation Harness。

核心指标：

- 工具选择和参数正确率；
- SQL 成功率与结果正确性；
- Recall@K / 检索命中率；
- 引用准确率；
- 任务完成率；
- 无依据拒答率；
- P50 / P95 延迟；
- 成本、超时率、重试恢复率。

## 5. 分阶段实施计划

### 阶段 0：仓库审计与基线

确认当前代码、测试与运行命令，建立状态表，不误报已有能力。

### 阶段 1：Python 后端与数据基础

完成 FastAPI/Pydantic、PostgreSQL/SQLAlchemy、业务表、种子数据、基础 API 与 pytest。

### 阶段 2：工具地基与两个可独立验证的工具

先完成并验证 Tool Base Protocol、Tool Registry 和 `get_product_risk` 受控 SQL 分析工具；再完成普通 RAG 政策工具。统一输入输出、单元测试和错误规范属于本阶段。

### 阶段 3：Harness MVP

在已验证 Tool Registry 基础上增加 Tool Executor、Agent Loop/State、最大步数、超时、重试、SQL+RAG 联合任务和基础 Trace。

### 阶段 4：可靠性、评估与部署

完成固定评估集、回归指标、失败恢复、Docker Compose、README、架构图、ER 图和 Demo 视频。

### 阶段 5：差异化增强

按多个真实 JD 与剩余时间选择 Redis、混合检索/Reranker、Agentic RAG、Provider 抽象或轻量代码仓库理解工具。

## 6. 状态规范与当前快照

| 状态 | 含义 |
|---|---|
| Planned | 已规划，尚未开发 |
| In Progress | 正在实现 |
| Implemented | 可运行，未充分验证 |
| Verified | 有可重复测试或评估 |
| Deferred | 有意推迟 |
| Removed | 已移除并记录原因 |

| 模块 | 状态 | 证据或说明 |
|---|---|---|
| 项目路线 | 当前已确认方向 | 不属于软件功能状态 |
| FastAPI 基础路由 | Verified（API 隔离测试） | 包含Agent Run接口；不等于真实外部依赖全链路 |
| PostgreSQL 数据访问代码 | Verified（真实 PostgreSQL 集成） | 商品风险受控只读查询；不代表全部查询或写入链路 |
| Tool Base Protocol | Verified（单元测试） | Schema、调用与输出校验 |
| Tool Registry | Verified（单元测试） | 注册、发现、异常与参数校验 |
| Controlled SQL Analytics Tool | Verified（Mock 单元测试 + 真实 PostgreSQL 集成） | 当前 `get_product_risk`；覆盖成功与未找到 |
| Safe Text-to-SQL | Planned | 后续独立能力 |
| 普通 RAG v1 | Verified（检索评估 + 隔离测试 + 真实联合集成） | 9题检索Recall@1为1.0；固定RAG真实生成与引用校验通过；真实OpenAI + PostgreSQL + Embedding Agent固定任务集成通过；不等于大规模真实数据质量 |
| Agent Loop / Harness | In Progress | OpenAI决策Provider、SQL+RAG链路、引用校验、重复调用阻止、单Tool等待超时、有限重试、结构化Trace与Run持久化已在各自边界验证；真实固定联合任务集成已通过，驱动级硬超时、指数退避和降级恢复尚未验证 |
| 有限 Tool 重试 | Verified（单元测试） | `retryable=true`时最多额外尝试1次，重试前固定等待0.1秒，同一Step记录多个Attempt；验证临时失败后恢复、达到上限停止、不可重试结果不重复；线程超时不自动重试 |
| 基础 Tracing | Verified（Runtime单元测试 + API隔离测试） | Run起止/总耗时与逐步决策、Tool输入结果、Attempt、耗时、状态和错误码；终态持久化见下一行，尚未脱敏或采集Token/成本 |
| Agent Run持久化 | Verified（隔离测试 + 真实PostgreSQL集成） | 三层SQL迁移、单事务Repository、Store协议、Runtime/API装配已完成；真实验证1个Run、2个Step、2个Attempt写入与JSONB回读并清理；尚无历史查询API、脱敏和保留策略 |
| Agent任务 Evaluation v1 | Verified（单元测试 + 真实固定基线） | 3条合成固定任务真实运行3/3通过，完成率、Tool选择/参数和引用指标均为1.0；仅证明当前模型/Prompt/数据配置下的小型基线，不代表真实用户准确率或重复运行稳定性 |
| Docker Compose 本地运行配置 | Verified（本地Compose集成冒烟） | Apple Silicon Docker Desktop真实构建通过；API/PostgreSQL均healthy，非root API进程、3个初始化SQL、数据库健康检查和商品风险真实HTTP查询已验证；不等于生产部署、真实OpenAI容器链路或多架构验证 |
| README 收尾 | Verified（文档复核 + 本地Compose冒烟） | 已纠正能力边界并包含Docker、本地运行、测试命令和已知限制；健康检查、Tool发现、真实PostgreSQL成功路径与422失败路径已复验 |
| Demo Runbook / 视频 | Deferred | 当前不投入演示稿、录制、剪辑或发布；投递前再按需要完成 |
| Agentic RAG | Deferred | 等阶段 3–4 |
| Redis / Codebase Tool | Deferred | 等主链路稳定 |

状态证据命令（2026-08-05）：

```bash
conda run -n ecommerce-agent python -m pytest -q -p no:cacheprovider
```

默认测试结果：`94 passed, 6 skipped, 1 warning`。集成测试默认跳过，警告来自
FastAPI/Starlette TestClient弃用提示。

真实PostgreSQL集成验证：

```bash
RUN_POSTGRES_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_postgres_product_risk.py
```

结果：`2 passed`。验证范围为Registry调用商品风险工具后的真实只读查询成功路径
与商品未找到路径。

真实OpenAI + PostgreSQL + Embedding Agent联合验证（2026-08-05）：

```bash
RUN_AGENT_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_openai_agent_run.py
```

结果：`1 passed in 10.71s`。验证范围为一个固定商品风险问题中模型依次调用受控
SQL与政策RAG Tool，并在最终答案中引用真实检索`chunk_id`；不等于多任务Agent
成功率或大规模生成质量评估。

真实Agent Run持久化验证（2026-08-08）：

```bash
RUN_AGENT_PERSISTENCE_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_agent_run_persistence.py
```

结果：`1 passed in 0.22s`。验证范围为Runtime经真实Repository向PostgreSQL写入
1个Run、2个Step和2个Attempt，回读状态、中文JSONB参数与重试轨迹后级联清理；
不等于高并发、长期数据保留或故障注入下的数据库可靠性验证。

真实Agent任务Evaluation基线（2026-08-09）：

```bash
conda run -n ecommerce-agent python -m scripts.evaluate_agent_tasks
```

结果：3条固定合成任务全部通过，Run完成率、Tool选择准确率、Tool参数准确率、政策
引用准确率和任务通过率均为1.0；3个Run均已持久化。报告见
`data/evaluation/reports/agent_task_baseline_2026-08-09.json`。该结果不证明真实用户任务
准确率、答案逐句有依据性、并发性能或多次运行方差。

## 7. JD 能力—项目证据映射

| 常见 JD 要求 | 项目证据 |
|---|---|
| Python 研发 | 类型标注、异步、异常处理、测试 |
| FastAPI / 后端 | API、生命周期、统一错误 |
| SQL / 数据库 | PostgreSQL、受控 SQL 工具、表设计、索引、事务 |
| RAG | 文档处理、检索、引用、Recall@K |
| Agent / Tool | Registry、Loop、多步骤任务 |
| 工程落地 | 超时、重试、恢复、Docker |
| AgentOps | Trace、延迟、成本、失败分析 |
| Evaluation | 固定数据集与回归指标 |
| 开发者服务 | 后期 Codebase Search / Run Tests |
| 算法、OS、网络 | 项目外独立准备 |

岗位级来源、职位 ID、URL、抓取日期、时长和出现频次统一维护在 `docs/JD_REQUIREMENTS_MATRIX.zh-CN.md`。本表只做能力到项目证据的映射，不单独证明“中大厂普遍要求”。

## 8. 对外展示与真实性

项目标题建议：

> **可追踪、可评估的企业级数据与知识 Agent 平台｜电商运营风险分析场景**

只有实际验证后才能写实现了 Agent Runtime/Harness、Agentic RAG、混合检索、Redis、P95 或任务完成率。项目应诚实说明为自主 Portfolio Project，公开与合成数据必须标明。

## 9. 变更记录

### 2026-07-28

- 明确 Harness / Runtime 为核心；
- 明确 RAG 是工具、Agentic RAG 为后续能力；
- 加入状态、教学式开发和阶段门槛；
- 根据当前 Tool Registry 开发状态更新快照。
- 根据 19 项测试更新验证边界；
- 区分 Controlled SQL Analytics Tool 与 Safe Text-to-SQL；
- 将 Tool Registry 画入 Harness，并区分在线数据采集与离线 Evaluation Harness。

### 2026-08-14

- 将技术定位调整为企业级数据与知识Agent平台，电商运营风险与政策分析作为当前Demo；
- 明确现有代码未实现跨境业务要素，跨境降为可选扩展方向；
- 区分当前已验证核心问题与V2计划中的退款趋势、评论分析和政策时效任务；
- 保留既有Runtime、Tool、Grounding、Trace、Evaluation与Docker技术主线。
