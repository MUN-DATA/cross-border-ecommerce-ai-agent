# AI Agent 项目概念地图

> 用途：理解项目中各技术的边界和关系  
> 原则：先理解数据流，再学习框架 API  
> 最后更新：2026-07-28

## 1. 最小技术地图

```text
用户
 ↓
FastAPI：接收请求并返回响应
 ↓
Harness：创建运行、控制循环、状态、错误和追踪
 ├── Agent：判断下一步做什么
 ├── Tool Registry：管理可用工具
 ├── Tool Executor：校验并执行工具
 ├── Tool Calling：模型请求工具及参数
 └── Controlled SQL Analytics Tool / RAG Tool
 ↓
PostgreSQL / 向量索引：保存业务数据、知识与运行记录
 ↓
Agent 综合证据形成回答
 ↓
Evaluation：判断任务是否做对
```

核心关系：

- LLM 负责理解、判断和生成；
- Agent 负责动态决定下一步；
- Tool 负责执行外部动作；
- RAG 负责找文档知识；
- SQL 负责查结构化业务数据；
- Harness 负责让 Agent 稳定、可控、可追踪地运行；
- FastAPI、PostgreSQL 和 Docker 把它变成软件系统。

## 2. LLM、Prompt 与 Context

### LLM

大语言模型能理解和生成文本，但不知道项目私有数据，也不能天然执行 SQL 或可靠保存状态。

### Prompt

给模型的角色、任务、约束和输出格式。Prompt 不能替代数据、工具、错误处理与评估。

### Context 与 Context Engineering

Context 是某次模型调用能看到的系统指令、问题、必要历史、工具说明和 SQL/RAG 结果。Context Engineering 决定每轮给模型看什么、不看什么；目标不是塞入最多信息，而是选择最相关的信息。

## 3. 检索与 RAG

### Embedding

把文本转成表示语义的数字向量，用于相似度检索，不负责生成答案。

#### Embedding运行、适配与检索的职责边界

```text
FastEmbed：加载并运行Embedding模型，将文本转换成向量
FastEmbedProvider：适配FastEmbed的输入输出，使其符合项目统一的Embedding接口
PolicyIndex：保存和比较向量，根据相似度返回最相关的Policy Chunk
PolicySearchTool：将政策检索封装成可发现、可校验的结构化工具
```

### 向量检索、BM25、混合检索与 Reranker

- 向量检索适合语义相近但措辞不同的问题；
- BM25 适合 SKU、政策编号和精确关键词；
- 混合检索结合两者；
- Reranker 对候选片段进行更精细的二次排序。

### RAG

先检索外部知识，再让 LLM 基于证据回答。适合政策、FAQ、产品说明，不适合直接计算退款率、销量和排名。

### Agentic RAG

由 Agent 动态决定是否检索、检索什么、是否改写查询、证据是否足够以及是否再次检索。它是 Harness 中的一项进阶能力，不是项目整体；Agent 只调用一次 RAG Tool 仍不等于完整 Agentic RAG。

AgentRequest：
启动一次Agent Run的用户问题。

AgentToolCall：
Agent决定调用哪个Tool以及传什么参数。

AgentFinalAnswer：
Agent决定停止循环并返回最终答案。

AgentObservation：
Harness执行Tool后保存的结构化观察结果。

AgentRunState：
记录一次Agent Run当前进行到哪里。

AgentDecisionProvider：
根据State和可用Tools提供下一步决策的统一接口。


## 4. Tool、Workflow 与 Agent

### Tool

Agent 可请求调用的外部能力。一个好 Tool 应有清晰名称、描述、输入 Schema、稳定输出和可理解错误。

### Tool Calling

模型输出结构化调用请求：

```json
{
  "tool_name": "analyze_refund_trend",
  "arguments": {
    "product_id": "SKU-001",
    "days": 30
  }
}
```

程序负责校验和真正执行。

### Tool Registry 与 Tool Executor

Registry 统一注册和发现工具；Executor 负责查找、参数校验、超时、执行、错误包装和 Trace。

### Controlled SQL Analytics Tool 与 Safe Text-to-SQL

- **受控 SQL 分析工具**：查询由开发者预先定义，模型或调用方只提供受校验参数；当前 `get_product_risk` 属于此类；
- **Safe Text-to-SQL**：模型根据自然语言生成或构造 SQL，必须增加只读权限、表/列白名单、语法解析、行数与时延限制；本项目尚未实现。

受控 SQL 工具更安全、更容易测试；Text-to-SQL 更灵活，但风险和评估复杂度更高。两者不得混称。

### Workflow

固定流程稳定、易测试，但灵活性较低。

### Agent 与 Agent Loop

Agent 根据任务动态选择下一步。Agent Loop 是：

```text
判断下一步 → 调用工具 → 获取 Observation → 再判断 → 完成或继续
```

当前最小决策契约只允许两种下一步：`AgentToolCall`请求调用
一个已注册工具，或`AgentFinalAnswer`结束运行并返回回答。

以下是当前Agent Loop MVP的目标数据流，以“先查询商品风险，再检索政策”
的SQL + RAG联合任务为例。当前最小Runtime已使用脚本决策Provider和假Tool
验证“决策 → 执行 → Observation → 再决策 → 完成”循环；真实模型和SQL + RAG
联合路径尚未集成。实际运行时，Tool的选择和顺序应由Agent动态决定，
不固定为SQL → RAG。

#### 本项目Agent Loop目标数据流（SQL + RAG联合任务示例）

```text
[用户输入Prompt]
       │
       ▼
[创建初始状态：state=RECEIVED, step=0]
       │
┌──────┴───────────────────────────────────────────┐
│ 进入Agent决策循环（Agent Loop）                 │
│                                                │
│ provider.decide(state, tools)                  │
│ └─→ AgentToolCall("get_product_risk")          │
│                                                │
│ registry.invoke(...)执行SQL Tool                │
│ ├─→ AgentObservation(step=1)                   │
│ └─→ 追加到state.observations                   │
│                                                │
│ provider.decide(state, tools)                  │
│ ├─→ 读取step=1的Observation                   │
│ └─→ AgentToolCall("search_policy")             │
│                                                │
│ registry.invoke(...)执行RAG Tool                │
│ ├─→ AgentObservation(step=2)                   │
│ └─→ 追加到state.observations                   │
│                                                │
│ provider.decide(state, tools)                  │
│ ├─→ 读取step=1和step=2的Observation          │
│ └─→ AgentFinalAnswer(...)                      │
└──────┬───────────────────────────────────────────┘
       │
       ▼
[设置status=COMPLETED，输出最终结果]
```

当前最小Runtime已限制最大决策步数；超时、成本和重复调用限制尚未实现。

## 5. Runtime、Harness、State 与 Memory

### Agent Runtime

负责实际执行 Agent Loop 的运行时核心。

### Agent Harness

让 Agent 可靠运行的控制系统，包含 Context Builder、Tool Registry/Executor、Agent Loop、State、Timeout/Retry、Error Recovery、Memory、Tracing 和 Evaluation 数据采集。

Agent 更像“决定做什么”，Harness 更像“确保整个过程如何安全、稳定地做完”。

### State 与 Memory

State 记录一次任务当前进行到哪里；Memory 保存过去哪些信息对未来仍有用。

### Retry 与 Error Recovery

Retry 是有限重试；Error Recovery 还包括改参数、换工具、降级、追问或终止。

## 6. Logging、Tracing 与 Evaluation

- Logging 记录离散事件；
- Tracing 用 request/session/run ID 串联一次在线任务的全部步骤；
- 在线 Evaluation Telemetry 在产品 Harness 中采集延迟、成本、错误和执行结果；
- 离线 Evaluation Harness 使用固定任务集批量运行、记录轨迹、打分、回归比较并生成报告。

## 7. 后端与基础设施

- FastAPI：Python Web 后端框架；
- Uvicorn：运行 FastAPI 的 ASGI Server；
- Pydantic：定义和校验 API/Tool Schema；
- PostgreSQL：保存业务数据和运行记录；
- pgvector：PostgreSQL 向量扩展，RAG 阶段按需采用；
- Redis：缓存、短期状态、限流、幂等，第一版非必需；
- Docker：打包应用与依赖；
- 消息队列：适合异步、削峰、解耦和重试，有真实耗时任务后再采用。

## 8. 框架与协议

- LangChain：模型、Prompt、Retriever、Tool 和 Agent 组件；
- LangGraph：有状态工作流、分支、循环和恢复；
- MCP：连接 Agent 与外部工具/资源的标准协议；
- 多 Agent：增加成本、延迟、状态和评估复杂度，本项目当前不做。

使用框架不等于理解能力。先理解最小数据流，再选择框架。

## 9. 本项目学习顺序

1. Python、FastAPI、Pydantic、PostgreSQL、SQL；
2. Tool Base Protocol、Tool Registry 与当前 `get_product_risk` 受控 SQL 工具；
3. 真实 PostgreSQL 集成与 Controlled SQL Analytics Tool 验证；
4. 普通 RAG Tool；
5. Agent Loop 与 State；
6. Harness：Context、Timeout、Retry、Recovery、Tracing；
7. Evaluation；
8. Agentic RAG、Redis、混合检索；
9. 轻量代码仓库理解工具。

Safe Text-to-SQL 不属于当前阶段；应在受控 SQL、普通 RAG、Agent Loop、Tracing 和 Evaluation 均稳定后，再根据真实 JD 频次决定是否加入。

## 10. 面试中的准确表达

早期：

> “我正在开发一个 Python 后端驱动的 Agent 项目，目前完成了……”

Harness MVP 验证后：

> “我实现了基础 Agent Runtime，包括工具注册、执行循环、超时重试与 Trace。”

Agentic RAG 验证后：

> “Agent 能按任务判断是否检索、改写查询，并在证据不足时有限重试或拒答。”

原则：项目相关题用真实实现回答；未实现技术说明理解和设计；指标必须来自可重复测试。
