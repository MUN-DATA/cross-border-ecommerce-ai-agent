# AI Agent 项目概念地图

> 用途：理解项目中各技术的边界和关系  
> 原则：先理解数据流，再学习框架 API  
> 最后更新：2026-09-13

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

### 业务场景与平台核心的关系

当前项目用“电商运营风险与政策分析”解释这套技术：SQL Tool查询商品经营数据，
RAG Tool检索平台政策，Agent Runtime负责组合证据并控制运行。电商是当前Demo，
Runtime、Tool、Grounding、Trace与Evaluation才是可迁移的平台核心。

当前实现不包含国家/地区、币种、关务或跨境物流等要素，因此不能称为已验证的
跨境业务系统；跨境只属于未来可能增加的一类领域扩展。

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

当前普通RAG v1已完成文档切分、真实中文Embedding、向量检索、固定评估、
证据生成、引用白名单校验以及真实OpenAI + PostgreSQL + Embedding联合集成验证。
V2-4A又在7份合成政策、24个Chunk和24个固定困难Case上保存了纯向量Recall、MRR、
nDCG、拒答与本地延迟基线，暴露了否定/例外、多证据和近领域无答案缺陷。V2-4B已用
确定性中文二元组BM25与Vector两路Top-10候选，经RRF按排名融合并保存同集对比；它
改善了Top-3/5完整性与排除证据污染，但未解决无答案拒答。V2-4C进一步使用本地
Cross-Encoder对RRF Top-10候选重排，改善了正确证据Top-1、MRR和nDCG，也暴露了
Top-5排除证据污染反弹与约45倍热P95开销；因此Reranker只保留为可切换评估策略，
不能当作无答案判断器。V2-4D已增加独立的有界检索控制器、结构化证据判断、选择性跨轮
证据携带和有界无效JSON恢复，并在固定24题合成集上完成真实判断模型评估；尚未接入
默认路径；V2-6A已增加显式可选应用模式，pgvector和更完整的生产级Agentic RAG仍属于
后续能力。

### Agentic RAG

由 Agent 动态决定是否检索、检索什么、是否改写查询、证据是否足够以及是否再次检索。它是 Harness 中的一项进阶能力，不是项目整体；Agent 只调用一次 RAG Tool 仍不等于完整 Agentic RAG。

当前V2-4D控制器把一次证据判断限制为三个动作：`answer`表示证据直接且完整支持问题，
并必须列出本轮真实返回的支持Chunk；`rewrite`表示证据不足但一次更聚焦的查询可能补齐；
`abstain`表示应停止并拒答。默认最多检索两次、改写一次，第二轮仍不足必须拒答。这个
最终固定集真实运行24/24通过，但完整集只运行一轮。V2-6A将它封装为显式可选复合Tool：
`policy_retrieval_mode=agentic`时，Runtime以一个Agent Step调用控制器，逐轮Trace随
Step结果进入现有JSONB持久化路径；默认仍为普通检索。该新增接入已完成单元、API隔离、
Mock控制器到真实PostgreSQL持久化和真实模型应用冒烟；单次固定冒烟仍不能称生产质量
已验证。

V2-4D离线评估必须把“运行”和“评分”分开：控制器运行时只得到Query与日期，结束后
评分器才读取expected/excluded真值。评分不能只看无答案假阳性，还要同时报告有答案
误拒答、最终证据完整性、改写收益/伤害和检索轮数；否则把所有问题都拒答也可能制造
一个看似完美的单项指标。

真实评估入口还要区分“脚本可运行”和“已经产生真实基线”。当前脚本使用专用环境开关、
命令行付费确认和API Key存在性三重保护，并记录模型调用数、Token、数据集/语料/Prompt
哈希；最终真实报告记录29次调用、44,224 Token、24/24通过和P50/P95，但只适用于固定
合成集、当前模型和Prompt哈希，不能外推生产准确率。

V2-4E不是第四种检索算法，而是联合回归阶段：保持政策Case、语料、Agent Case和Prompt
哈希不变，重新检查Vector、Hybrid、Reranker、有限Agentic政策检索以及完整Agent任务。
联合门禁全部通过后，才能说明V2-4没有破坏V2-3；它仍不能说明线上流量或开放域质量。
本轮还说明“模型答案语义基本正确”不等于“输出契约一定正确”：Runtime可以把本轮已
观察证据ID的有限格式漂移规范化，但不能用格式修复放行不存在或语义不适用的证据。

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

当前第一版`ToolExecutor`将实际查找与参数/结果校验继续委托给Registry和
`BaseTool.invoke()`，自身只增加统一的单Tool等待超时。线程超时表示Runtime停止
等待，不等于强制终止底层数据库或网络操作；硬取消仍需驱动级超时配合。

### Controlled SQL Analytics Tool 与 Safe Text-to-SQL

- **受控 SQL 分析工具**：查询由开发者预先定义，模型或调用方只提供受校验参数；当前 `get_product_risk` 属于此类；
- **Safe Text-to-SQL**：模型根据自然语言生成或构造 SQL，必须增加只读权限、表/列白名单、语法解析、行数与时延限制；V2-5A至E2已在固定合成集、Mock/真实模型、真实PostgreSQL和V2-3/V2-4联合回归边界内验证。

受控 SQL 工具更安全、更容易测试；Text-to-SQL 更灵活，但风险和评估复杂度更高。两者不得混称。

V2-5A先把模型候选SQL视为不可信代码：模型只能看到`text2sql_analytics`的裁剪关系，
不能持有数据库连接。候选必须依次通过AST白名单验证、LIMIT规范化和数据库只读边界。
V2-5D新增Candidate Provider，把自然语言问题和裁剪Schema交给生成能力，只接受严格的
`generate/abstain`结构化输出。Provider没有Engine、Connection或执行回调；Service仍会
先调用AST Validator，允许后才进入会重复校验的Executor。当前已用Mock生成走通真实
Reader和Trace Store；E2又使用真实模型完成16条自然语言固定集。V2-6B更新了此前尚未
注册Tool/API的边界：当前只有显式`enable_safe_text_to_sql=true`时才暴露
复合Tool，预定义受控SQL Tool仍然保留。模型始终没有Engine、Connection或执行回调；
成功结果通过`data:text2sql:<trace_id>`进入Grounding，Tool问题参数在Step Trace中哈希。

数据库侧采用职责分离：NOLOGIN视图所有者只获得创建安全视图所需的精确基础列权限，
Reader不能继承或切换所有者，只能查询分析视图。应用侧再强制只读事务、statement
timeout、行数/字节/并发上限和错误脱敏。这是纵深防御：AST漏拦时数据库权限继续拒绝，
数据库默认配置被改变时执行器仍会在事务中重申关键限制。

V2-5D Trace同样遵循最小披露：原始问题只保存哈希；允许SQL保留结构但替换全部字面量，
拒绝SQL只保存固定占位符、哈希和长度；原始Provider/驱动错误不入库。Trace由应用写入
身份保存，Reader不能读写，避免为了审计反而给模型或查询角色新增权限。

V2-5E1把“安全”和“可用”放在同一张评分表：危险与越权候选必须拒绝，合法候选必须
返回固定真值，Schema无法回答的问题必须主动放弃。如果只看危险SQL拒绝率，把所有请求
都拒绝也会得到漂亮数字；因此还要同时报告合法结果正确率、合法误拒绝率和主动放弃率。
当前25/25只证明固定合成数据和脚本候选，不是生产准确率或真实模型质量。

V2-5E2说明裁剪Schema不能只有“表名和字段名”。首次真实模型全集15/16，模型因不知道
`order_status`的允许值和“成交=delivered+refunded”口径而合理拒绝销售汇总题。系统
补充非敏感枚举、成交口径和销售额计算语义后最终16/16；这没有扩大可访问对象或执行
权限。它体现了Text-to-SQL的语义层：DDL回答“有什么字段”，业务语义回答“字段怎么用”。
最终指标仍只适用于固定合成集和当前模型，不能外推生产准确率。

AST验证的价值在于识别“语句是什么”，而不是在字符串里寻找危险单词。例如
`SELECT pg_sleep(10)`语法合法但函数越权；`SELECT ... FOR UPDATE`以SELECT开头但会加锁；
只有解析出函数节点和锁节点后，才能按结构拒绝。正则可以辅助快速筛查，不能承担唯一
安全边界。

### Workflow

固定流程稳定、易测试，但灵活性较低。

### Agent 与 Agent Loop

Agent 根据任务动态选择下一步。Agent Loop 是：

```text
判断下一步 → 调用工具 → 获取 Observation → 再判断 → 完成或继续
```

当前最小决策契约只允许两种下一步：`AgentToolCall`请求调用
一个已注册工具，或`AgentFinalAnswer`结束运行并返回回答。

以下是当前Agent Loop MVP的数据流，以“先查询商品风险，再检索政策”
的SQL + RAG联合任务为例。当前Runtime已完成OpenAI决策Provider实现，并通过
FastAPI、脚本决策Provider、真实Registry和Mock外部依赖的隔离测试验证
“决策 → SQL Tool → Observation → RAG Tool → Observation → 完成”链路；
真实OpenAI决策、PostgreSQL与Embedding同时参与的固定联合任务也已通过显式集成测试，
但该边界不等于多任务稳定性、大规模真实数据质量或生产HTTP端到端验证。
实际运行时，Tool的选择和顺序应由Agent动态决定，不固定为SQL → RAG。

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

当前最小Runtime已限制最大决策步数，阻止同一Run内Tool名称与参数完全相同的
重复调用，并通过ToolExecutor限制单Tool等待时间。Executor只对结构化结果中明确
声明`retryable=true`的临时故障额外重试1次；同一个Agent决策保持同一Step，每次
执行记录为独立Attempt，重试前默认固定等待0.1秒。成本预算尚未实现。

OpenAIAgentDecisionProvider：只做决策，不执行数据库/RAG

ToolRegistry：只负责查找和执行 Tool，不负责推理

AgentRuntime：负责循环调度，把决策和执行连接起来

Agent Grounding校验：`analyze_product_operations`返回确定性数据证据 ID，
`search_policy`只返回分析日期有效的政策`chunk_id`。最终答案只能引用本次 Run 的
Observation；趋势必须引用指标证据，证据充分时至少引用一条原因或评论证据，政策主张
必须引用实际检索 Chunk。漏引、伪造、跨日期调用或缺少固定答案结构时不得标记为完成。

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

当前最小重试边界：`database_unavailable`和`retrieval_unavailable`等Tool明确标记的
临时错误可重试；`not_found`、`no_results`、参数错误、未知Tool和线程等待超时不
自动重试。一次Provider决策对应一个Step，Executor对该决策的每次执行对应一个
Attempt。当前只验证了“临时失败后同参数重试成功”和“达到上限停止”，尚未实现
指数退避、随机抖动、换Tool、改参数或降级回答。

## 6. Logging、Tracing 与 Evaluation

- Logging 记录离散事件；
- Tracing 用 request/session/run ID 串联一次在线任务的全部步骤；
- 在线 Evaluation Telemetry 在产品 Harness 中采集延迟、成本、错误和执行结果；
- 离线 Evaluation Harness 使用固定任务集批量运行、记录轨迹、打分、回归比较并生成报告。

Agent Evaluation v1将固定Case中的期望与`AgentRunState.trace_steps`比较：Run是否
完成、Tool集合是否一致、关键参数是否匹配、最终答案是否包含要求的政策`chunk_id`。
V2在此基础上增加Tool业务结果、数据证据引用、政策有效期、答案结构与关键业务表述、
期望失败终态、重试Attempt和失败类型评分；重复运行报告分别统计逐Case通过率与整轮
全通过率。对于样本不足、商品不存在、无有效政策、政策检索不可用和原因证据不足，
Grounding还要求明确的拒答或降级表述，避免五段结构完整却错误强答。报告用数据集和
Prompt哈希标识输入版本，并保存非敏感Runtime配置；Token与成本仍待Trace采集。默认不
强制彼此独立Tool的先后
顺序，只有Case明确声明存在顺序依赖时才按序评分。这些仍属于固定真值上的确定性回归，
不等于开放式答案语义质量、逐句事实支持或真实用户满意度。V1真实OpenAI基线仅运行
3题一次；V2真实重复基线尚未执行，不能外推
为真实用户任务准确率或“Agent准确率100%”。

当前最小基础Trace由`AgentRuntime`采集，并随`AgentRunState`返回：Run级包含
`run_id`、UTC起止时间、总耗时和最终状态；Step级包含决策类型、Tool名称与参数、
结果、决策耗时、Tool耗时、步骤状态和错误码。它已覆盖正常完成、Provider失败和
Tool超时等路径；Tool调用Step还会保存Attempt列表，用于区分同一决策下的首次执行
与有限重试。终态Run/Step/Attempt已可通过`AgentRunStore`持久化到PostgreSQL，
但参数脱敏、Token/成本、保留策略、历史查询API和跨服务Trace传播尚未实现。

持久化状态与Agent执行状态分开：`status`回答任务本身是否完成，
`persistence_status`回答终态State是否可靠写入长期存储。Runtime只依赖
`AgentRunStore`协议；保存失败时保留原始Agent结果并标记持久化失败，API可返回503，
避免把“推理失败”和“数据库写入失败”混成一个错误。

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
8. Agentic RAG、混合检索与Reranker；
9. Safe Text-to-SQL安全闭环；
10. Redis或轻量代码仓库理解工具按真实需求再评估。

Safe Text-to-SQL A至E2已在固定合成集、Mock/真实模型、真实PostgreSQL与联合回归边界
验证完成；默认Tool/API接入、生产并发和安全认证不在该结论内。

## 10. 面试中的准确表达

早期：

> “我正在开发一个 Python 后端驱动的 Agent 项目，目前完成了……”

Harness MVP 验证后：

> “我实现了基础 Agent Runtime，包括工具注册、执行循环、超时重试与 Trace。”

Agentic RAG 验证后：

> “Agent 能按任务判断是否检索、改写查询，并在证据不足时有限重试或拒答。”

原则：项目相关题用真实实现回答；未实现技术说明理解和设计；指标必须来自可重复测试。
