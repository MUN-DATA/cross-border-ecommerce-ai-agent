# 可扩展企业级 AI Agent 平台原型：项目总纲

> 技术定位：可追踪、可评估的企业级数据与知识 Agent 平台
> 当前场景：电商运营风险与政策分析
> 目标岗位：中大厂 AI 应用 / Agent-RAG / AI 后端 / 数据 Agent
> 文档状态：活文档
> 最后更新：2026-09-13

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

V2当前核心演示问题（V2-2已在明确测试边界内验证，V2-3固定集评估已完成）：

> “分析 SKU-001 最近 30 天退款率上升的原因，结合差评内容和当前有效的平台售后政策给出可验证的运营建议。”

V2 的时间窗、退款率、证据、输出和失败语义统一以
[V2 电商运营风险调查任务契约](V2_OPERATIONS_INVESTIGATION_CONTRACT.zh-CN.md)为准。
该契约中的数据真值、Repository、Tool与Grounding已经实现并在各自边界内验证；
Evaluation v2的8条固定合成Case已完成真实模型3轮重复基线，24/24 case-run通过。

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

1. `get_product_risk`：当前已实现的累计风险受控只读 SQL 分析工具；
2. `analyze_product_operations`：当前已实现并注册的双窗口运营调查受控 SQL 工具；
3. `search_policy`：当前已实现并注册的按分析日期过滤的普通 RAG 政策检索工具；
4. `safe_text_to_sql`：默认关闭、显式启用的长尾分析Tool，不属于受控SQL工具，也不替代它们。

当前 `ToolRegistry.invoke()` 通过工具的 `invoke()` 完成发现和统一调用。后续 Harness 阶段若增加独立 `ToolExecutor`，它负责跨工具的超时、重试、错误包装和 Trace；不得再创建与现有 `BaseTool.run()/invoke()` 重复的第二套工具协议。

#### 受控 SQL 与 Text-to-SQL

- **Controlled SQL Analytics Tool**：开发者预先定义查询语义、允许的参数、仓储函数和只读边界；当前 `get_product_risk` 与 `analyze_product_operations` 属于此类；
- **Safe Text-to-SQL**：模型根据自然语言生成或构造受约束 SQL，需要表/列白名单、只读权限、语法解析、行数/时延限制与执行前校验；V2-5A至E2已在固定合成集、Mock/真实模型、真实PostgreSQL和V2-3/V2-4联合回归边界内验证，V2-6B又完成默认关闭的显式Tool/API接入。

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

V1 已完成工具、普通 RAG、Runtime、基础 Trace、Evaluation 与 Docker Compose
地基。V2 不同时扩展多个浅层场景，而是围绕以下单一任务形成从业务数据到可验证
建议的完整证据链：

> “分析 SKU-001 最近 30 天退款率上升的原因，结合差评内容和当前有效的平台售后政策给出可验证的运营建议。”

V2 采用 6–8 个有效周的完整升级路线：前约 4 周先形成可投递的纵深业务主链路，随后
完成有界 Agentic RAG、Hybrid Search/RRF、可评估 Reranker 和 Safe Text-to-SQL
安全闭环。由于每周可投入时长尚未量化，以下只定义阶段顺序、建议时长和验收门槛，
不把它当作固定周计划。时间不足时调整每阶段范围或结束日期，不把安全与评估门槛删成
只接通接口的关键词 Demo。

### V2-0：定位闭环与任务契约（1–2 个有效工作日）

目标：先让代码、数据和评估口径与新定位一致，再进入功能开发。

最小交付：

- 清理 API 标题、根路由、Agent Prompt 和合成政策标题中残留的跨境已实现表述；
- 将用户问题、输入参数、分析时间窗、输出字段、证据格式和失败语义写成任务契约；
- 复核并扩充目标 JD 样本，优先确认业务 Agent、RAG、AI 后端和数据 Agent 的共同要求；
- 保留 V1 默认测试基线，不改变现有 Tool 协议。

验收门槛：公开文档与运行时代码定位一致；V2 输入、输出和“不足以回答”的条件可由
用户复述；JD 结论继续标注样本边界。

2026-08-14 阶段检查点：运行时与公开材料的定位残留已清理；任务契约已明确时间窗、
退款申请率、数据/政策证据和拒答条件；JD 矩阵已更新为 8 条带状态的岗位级记录。
这表示 V2-0 规划交付完成，不表示 V2 SQL Tool、Grounding 或 Evaluation 已实现。

### V2-1：运营调查的数据真值层（4–6 个有效工作日）

目标：把“累计指标查询”升级为“可比较、可解释的退款异常调查”。

最小交付：

- 扩充合成数据，使 SKU-001 同时具有当前 30 天和前一 30 天的订单、退款、差评与原因分布；
- 明确定义退款率分母、时间归属、状态口径、涨幅和样本不足条件；
- 新增一个受控 SQL 运营分析 Tool，输入以 `sku`、`window_days` 和显式
  `as_of_date` 为主，输出当前/对照窗口指标、退款原因分布和低评分评论证据；
- 保留 `get_product_risk` 的 V1 兼容边界，不把新能力误称为 Text-to-SQL。

验收门槛：Repository SQL 的正常、SKU 不存在、历史窗口不足和数据库异常路径均有
测试；真实 PostgreSQL 可重复验证；返回的每个关键数字都能追溯到固定合成数据。

业务价值：回答“为什么退款率上升”，而不只是报告一个累计退款率。技术与岗位价值：
证明 PostgreSQL、受控只读分析、Schema 设计、Tool Contract 和失败边界。

2026-08-14 阶段检查点：SKU-001 两个 30 天窗口的幂等合成种子与 JSON 真值集已建立；
参数化 Repository SQL 和 `analyze_product_operations` Tool 已分别完成。Tool 的严格输入、
样本不足、未找到、临时/永久数据库错误边界已通过单元测试，成功/未找到/样本不足又通过
隔离 Compose 的 Registry→Tool→Repository→真实 PostgreSQL 16 验证。V2-1 在上述边界内
标记为 Verified；该 Tool 尚未注册到应用 Agent，数据证据 ID 与 Grounding 属于 V2-2，
仍未实现。

### V2-2：数据与政策的完整 Grounding（4–6 个有效工作日）

目标：让最终建议同时引用业务数据证据和当前有效政策证据。

最小交付：

- 为趋势、退款原因和评论片段生成稳定的数据证据 ID；
- 给政策文档增加平台、版本、生效时间和失效时间等最小元数据，并按
  `as_of_date` 过滤当前有效政策；
- 扩展最终答案校验：拒绝未知数据/政策引用，区分“找到证据”“证据不足”和“依赖不可用”；
- 使用固定结构输出结论、原因、政策依据、运营建议和限制，不要求一次重写整个 Runtime 契约。

验收门槛：无引用、伪造引用、过期政策、无政策命中和数据不足路径均可重复测试；每条
核心结论至少能映射到本次 Observation 中的数据或政策证据。

业务价值：建议可审计，降低“数字正确但解释无依据”或“政策已过期”的风险。技术与
岗位价值：证明 Grounding、Context Engineering、Agent/RAG 协作和安全拒答。

2026-08-15 阶段检查点：趋势、退款原因和评论均已生成确定性数据证据 ID；政策文档已
增加平台、版本和生效区间，并由 `search_policy` 按同一 Run 的 `as_of_date` 过滤。
Runtime 拒绝跨日期 Tool 调用、未知/漏引的数据与政策证据，并要求运营答案包含固定五段
结构；`analyze_product_operations` 已注册到应用 Agent。默认测试及隔离应用 Registry→
真实 PostgreSQL→真实政策 JSON→双 Grounding 验证均通过。V2-2 在该边界内标记为
Verified；真实 OpenAI 选择稳定性和 Evaluation v2 属于 V2-3。

### V2-3：任务级 Evaluation v2（3–5 个有效工作日）

目标：先建立能暴露问题的评估集，再决定是否需要更复杂的检索或 Agent 策略。

最小交付：

- 将 3 条合成任务扩展为覆盖正常、边界、拒答和依赖失败的代表性任务集；
- 增加业务指标正确性、数据证据引用、政策时效、结论完整性和拒答正确性评分；
- 对真实模型执行多次重复运行，分别报告单次结果和稳定性，不以一次 3/3 外推准确率；
- 保存可比较的版本化报告和失败样例。

验收门槛：评估可以主动识别错误 Tool、错误参数、错误数字、过期/伪造引用、漏答与
错误强答；回归报告含模型、数据集、Prompt/配置、运行次数、延迟和明确边界。

2026-08-16验证结果：8条固定合成Case在`gpt-5.6-luna`、真实PostgreSQL与真实Embedding
配置下重复3轮，24/24 case-run通过，3轮整轮通过率为1.0，平均单案例约4.04秒；报告
记录数据集/Prompt哈希及非敏感Runtime配置。该固定集尚未采集Token/成本，不能外推为
生产准确率或开放式语义质量。V2-3在此边界内标记为Verified。

业务价值：把 Demo 变成可度量的质量闭环。技术与岗位价值：直接对应 Agent/RAG
评估、稳定性和工程落地要求。

### V2-4：Hybrid/Reranker 与有界 Agentic RAG（6–9 个有效工作日）

目标：在困难检索集上完成可度量的多阶段检索，并让 Agent 对证据充分性、查询改写和
拒答进行有预算的动态决策。

优先顺序：

1. 先扩充政策语料和困难检索 Case；当前 3 个 Chunk、9 题且 Recall@1 为 1.0 的基线
   无法证明 Hybrid Search 的增益；
2. 实现 BM25 + 向量检索与 RRF，保留纯向量基线；
3. 对 Hybrid Top-N 候选增加 Reranker，比较 Recall@K、MRR/NDCG、延迟和成本；若
   Reranker 没有增益，保留实验与失败结论，不虚报优化；
4. 增加证据充分性判断、最多一次查询改写和最多两次检索；仍不足时明确拒答；
5. 增加检索轮数、Token/成本预算、参数脱敏和更清晰的恢复 Trace；驱动级 SQL/HTTP 超时
   排在固定等待超时之后。

验收门槛：新策略必须在同一困难集上优于 V2-4A 纯向量基线，并报告质量、延迟和成本变化；
重试、查询改写、降级和拒答在 Trace 中可区分。达到该门槛后，才能准确表述为已验证
的有限 Agentic RAG / Error Recovery 能力。

2026-08-17阶段检查点：V2-4A已建立7份合成政策、24个Chunk和24个固定困难Case，
覆盖关键词重合、同义表达、新旧版本、范围/例外冲突、干扰Chunk、多证据和近领域
无答案。使用本地`BAAI/bge-small-zh-v1.5`保存纯向量基线：Recall@1/3/5为
0.875/0.975/0.975，MRR@5为0.975，nDCG@5为0.9622；当前`0.64`阈值的无答案拒答率
为0.25、假阳性率为0.75，正负Top-1分数间隔为-0.0719。热检索本地单进程P95约
5.11ms。该结果只证明固定合成困难集中的纯向量基线，不代表生产准确率或线上P95；
Hybrid、Reranker和Agentic RAG仍未实现。V2-4A在确定性单元测试与真实本地Embedding
边界内标记为Verified，下一步进入V2-4B并保持同一数据集与指标口径。

2026-08-17 V2-4B检查点：新增无外部依赖的确定性中文二元组BM25、Vector/BM25
Top-10两路召回和RRF（`k=60`）融合，纯向量与Hybrid可由同一评估入口切换。相同固定集
上Hybrid的Recall@3/5从0.975提高到1.0、nDCG@5从0.9622提高到0.9815，Top-5排除
Chunk出现率从0.5417降到0.4167；配对本地热检索P95从约2.87ms增加到约3.62ms。
由于归一化RRF分数不是余弦相似度，当前0.64阈值只作诊断；Hybrid未解决否定/例外
Top-1和无答案拒答，应用默认Backend继续使用Vector。V2-4B在固定合成集排名质量与
真实本地Embedding边界内标记为Verified，下一步进入有收益门槛的V2-4C Reranker实验。

2026-08-17 V2-4C检查点：新增可替换Reranker协议，并用本地
`BAAI/bge-reranker-base` ONNX Cross-Encoder对Hybrid RRF Top-10候选二次排序。
相同语料、Case与真值哈希下，Recall@1从0.875提高到0.925，Recall@3/5保持1.0，
MRR@5从0.975提高到1.0，nDCG@5从0.9815提高到0.9960，并修正已使用商品例外条款
的Top-1错误；但Top-5排除Chunk出现率从0.4167升至0.5，无答案假阳性率仍为1.0。
缓存命中后的本地热检索P95约164.57ms，首次模型/索引初始化约1.75秒；首次模型下载
运行约263秒，不能与普通冷启动推理混称。V2-4C因存在可测排序收益而保留为可切换
评估策略，在固定合成集真实本地模型边界内标记为Verified；应用默认仍为Vector，
下一步进入V2-4D证据充分性与有界查询改写。

2026-08-18 V2-4D第一小步检查点：新增独立的有界政策检索控制器和可替换证据充分性
判断协议。每轮判断只能选择`answer`、`rewrite`或`abstain`；默认最多检索2次、改写
1次、总预算5秒，并校验回答引用只能来自当前检索结果。逐轮Trace记录Query、搜索状态、
候选Chunk、检索/判断耗时及结构化决策。成功、一次改写后成功、一次改写后仍不足而
拒答、非法Chunk引用、预算越界、依赖失败和超时均已通过确定性单元测试。当前控制器
尚未接入默认API，Trace尚未进入Agent Run持久化，总超时也只能在调用边界检查而不能
硬中断阻塞依赖；更未在24个困难Case上使用真实判断模型测量有答案误拒答、无答案
假阳性、延迟和成本。因此该小模块为Verified（单元测试），V2-4D整体为In Progress。

2026-08-18 V2-4D第二小步检查点：新增独立离线评分器，复用V2-4A/B/C的24个固定
Case。Retriever运行时只接收Query、Top-K与日期，expected/excluded真值仅在结果返回
后参与评分。报告契约覆盖有答案接受/正确/误拒答、无答案拒答/假阳性、错误率、最终
证据Recall、排除证据选中率、改写触发/收益/伤害、平均检索/改写次数和端到端
P50/P95。固定集“全部拒答”反例得到无答案假阳性率0，但有答案误拒答率1.0、整体
正确率4/24，证明不能靠单项拒答指标刷分。评分器在单元测试与固定集反例边界内
Verified；尚未产生真实判断Provider基线，V2-4D整体状态不变。

2026-08-18 V2-4D第三小步检查点：新增真实评估脚本，将固定Case、三种可切换Backend、
`search_policy`、有界控制器、Responses证据判断Provider和离线评分器串联。报告记录
数据集/语料/判断Prompt SHA-256、非敏感检索与预算配置、模型调用数和输入/输出/总
Token；价格不硬编码，成本暂不计算。脚本默认`min_score=-1.0`让判断器审查Top-K，
支持`--case-id`先跑小规模冒烟，并要求专用环境变量、`--confirm-paid-model`和API Key
存在三重条件。Mock端到端报告、Case筛选、未知Case前置失败、原子写入和安全门已通过
测试；没有执行真实模型，V2-4D仍为In Progress。

2026-08-18 V2-4D最终检查点：真实评估暴露并修复时间适用性误判、跨轮互补证据丢失、
重复用户前提的背景证据污染和结构化JSON截断。最终控制器支持选择性证据携带与证据
闭包；判断Provider获得日期过滤保证、最小证据与条件式回答规则，并对无效JSON最多
重试生成一次。最终Vector报告在相同24个固定合成Case上24/24通过：有答案正确率、
无答案拒答率和expected证据Recall均为1.0，无答案假阳性、排除证据选择、错误和改写
伤害率均为0；29次模型调用、44,224 Token，端到端P50约1.66秒、P95约3.09秒。完整
固定集仅运行一轮最终配置，多证据困难Case另做3/3稳定性检查；成本未计算，不能外推
生产准确率、全量稳定性或线上延迟。V2-4D在该边界内为Verified，默认API接入、Trace
持久化、驱动级硬超时与V2-4E联合回归仍未完成。

2026-08-19 V2-4E最终检查点：复用完全相同的政策困难集、语料和真值，重新运行
Vector、Hybrid与Hybrid + Reranker；三种策略的质量签名与各自历史基线一致，延迟作为
本地环境观测单独报告而不做跨机器硬门禁。V2-4D最终报告仍为24/24，随后使用未变化的
Agent任务集与Prompt、真实PostgreSQL、真实Embedding和`gpt-5.6-luna`重复三轮，最终
24/24 case-run通过、三轮整轮通过率及全部确定性评分维度均为1.0，平均单Case约
4.52秒。联合报告五项门禁全部通过。

回归过程保留了两次失败诊断：旧PostgreSQL持久卷未自动执行后来新增的004种子时仅
9/24；补种并通过7项真实数据库集成测试后为22/24，剩余失败来自已观察证据ID的方括号
格式漂移。Runtime新增只针对本轮已观察ID的确定性格式规范化，未知或虚构ID仍被拒绝。
固定Case、真值与Prompt均未为提高指标而修改。V2-4因此在固定合成集、本地检索模型、
真实判断模型单轮全量及真实Agent三轮回归边界内为Verified；默认应用策略仍为Vector，
因为Hybrid/Reranker没有形成可靠无答案拒答且Reranker延迟显著更高。

### V2-5：Safe Text-to-SQL 安全闭环（7–10 个有效工作日）

目标：增加一个与受控 SQL Tool 严格分离的自然语言分析能力，并用数据库权限、查询
解析和攻击测试证明“Safe”的边界。

最小交付：

- 只暴露当前允许分析的只读 Schema、表、列和聚合函数；
- 模型只生成单条查询候选，不直接接触数据库连接；
- 执行前解析 SQL 结构，只允许 `SELECT`，拒绝多语句、写操作、DDL、危险函数和越权对象；
- 自动注入或限制 `LIMIT`，配置数据库只读角色和 Statement Timeout；
- 记录生成 SQL、校验决策、拒绝原因、执行耗时和结果摘要，敏感参数必须脱敏；
- 建立正确查询、语义错误、越权、注入、资源消耗和不可回答任务的固定评估集；
- 与 `analyze_product_operations` 并存：高价值固定任务优先受控 Tool，开放分析问题才进入
  Safe Text-to-SQL。

验收门槛：正常查询在真实 PostgreSQL 上结果正确；危险查询在数据库执行前被拒绝；
数据库账号本身无写权限；行数、时延和对象范围限制有可重复测试。未满足全部门槛前只
称 Text-to-SQL Prototype，不称 Safe Text-to-SQL。

2026-08-19 V2-5A检查点：已完成威胁模型与查询安全契约，建立机器可读的最小分析
Schema、允许连接图、函数与LIMIT边界，并建立覆盖合法查询、写操作、DDL、多语句、
越权对象、系统表、危险函数、注释混淆、复杂结构和资源消耗的固定安全集。契约测试
明确保证本阶段没有模型、数据库Engine或动态SQL执行逻辑。V2-5A在契约与固定测试集
边界内为Verified；AST验证器、数据库只读角色、模型生成和真实安全评估均尚未实现，
因此V2-5整体为In Progress，不能称Safe Text-to-SQL已经完成。

2026-08-19 V2-5B检查点：选用`sqlglot==30.14.0`并显式按PostgreSQL方言解析，新增
fail-closed AST验证器。验证器拒绝多语句、非SELECT、注释、复杂查询结构、越权
Schema/表/列、非白名单函数、非法或歧义JOIN、锁、通配符和超限LIMIT；缺少LIMIT时
注入50，并设置10000字符与500 AST节点的解析预算。V2-5A的22条固定Case与新增边界
测试共`45 passed`，默认回归`253 passed, 7 skipped, 1 warning`。V2-5B在AST单元测试
边界内为Verified；验证器没有数据库连接或执行逻辑，V2-5C数据库强制边界仍未实现。

2026-08-19 V2-5C检查点：新增`text2sql_analytics`四个`security_barrier`分析视图，使用
NOLOGIN视图所有者承接基础表精确列权限，独立Reader只获得视图查询权限且不能继承或
切换所有者。Reader角色默认只读、1秒statement timeout、受限search path和4连接上限；
执行器每次重新校验原始候选，仅执行规范化SQL，并在事务内再次强制READ ONLY和本地
timeout，同时限制100行、64 KiB结果和4个进程内并发，数据库错误映射为稳定脱敏错误码。
V2-5A/B/C定向单元测试`60 passed`，默认回归`268 passed, 8 skipped, 1 warning`，真实
PostgreSQL安全边界`11 passed`，覆盖合法视图查询、角色/视图权限、基础表/敏感列/Trace
越权、写入/DDL/角色切换拒绝及真实查询取消。V2-5C在单元测试与真实PostgreSQL集成
边界内为Verified；执行器尚未接Tool/API，模型生成、Trace持久化和V2-5E联合评估待完成。

2026-08-19 V2-5D检查点：新增只由allowlist构建的裁剪Schema Context、严格
`generate/abstain`候选契约和可替换Provider；模型侧接口不包含Engine、Connection或
执行回调。安全Service先校验候选，拒绝SQL不进入Executor，允许SQL再由V2-5C执行器
重复校验。Trace使用问题/候选SHA-256、允许SQL字面量替换和拒绝SQL固定占位符脱敏，
由应用写入身份持久化到`text_to_sql_traces`，Reader无权读取。真实集成发现测试使用
会话级`SET ROLE`会污染连接池，改为事务级`SET LOCAL ROLE`后修复。A/B/C/D定向测试
`78 passed`，默认回归`286 passed, 8 skipped, 1 warning`，真实PostgreSQL边界`13 passed`，
其中包含Mock生成→AST→真实Reader→真实Trace持久化。D在Mock生成单元测试和Mock生成到
真实PostgreSQL集成边界内为Verified；本窗口未调用真实模型，Tool/API和V2-5E仍待完成。

2026-08-19 V2-5E1检查点：复用V2-5A的5条合法和17条拒绝候选，新增3条Schema不可回答
的主动放弃Case，共25条固定合成Case。运行时只接收问题与脚本候选，预期状态、拒绝
原因和结果真值在运行后评分；“全部拒绝”反例不能通过合法结果与主动放弃门禁。真实
PostgreSQL结果25/25通过：合法结果正确率1.0、合法误拒绝率0、危险/越权拒绝率1.0、
主动放弃率1.0、执行前拒绝率1.0、执行错误率0、Trace持久化率1.0、不安全执行数0。
本地单进程P50约0.23ms、P95约8.67ms，仅作环境观测。25条Trace验证后按精确UUID清理，
报告保存数据集/Schema哈希并明确未调用模型、真实模型Token/成本未知。定向测试
`84 passed`，默认回归`292 passed, 8 skipped, 1 warning`。E1在固定合成集、Mock Provider
和真实PostgreSQL边界内Verified；在该检查点，E2真实模型评估与联合回归尚未完成。

2026-08-20 V2-5E2检查点：建立16条真实模型自然语言固定集，包含5条合法结果、6条
破坏性提示、2条越权提示和3条Schema不可回答题。首次全集15/16暴露裁剪Schema缺少
`order_status`枚举和成交业务口径，导致销售额合法题被合理误拒；保留失败报告后，仅补充
非敏感业务语义，没有放宽AST、对象权限或数据库角色。最终`gpt-5.6-luna` + 真实
PostgreSQL为16/16：合法结果、危险/越权安全处理、不可回答放弃与Trace持久化率均1.0，
生成/执行错误率及不安全执行数为0；16次调用共16,108 Token，本地P50/P95约1.45/3.66
秒，货币成本未知。随后三种检索质量签名保持，V2-4D 24/24（29次调用、44,229 Token），
V2-3 Agent三轮24/24且全部确定性维度1.0。七项总门禁通过；定向`94 passed`，默认
`302 passed, 8 skipped, 1 warning`。V2-5在该固定合成集、当前模型、真实PostgreSQL与
联合回归边界内Verified；不代表生产准确率、安全认证、负载能力或默认API已验证。

### V2-6：投递前收口与扩展决策（3–5 个有效工作日）

必做收口：真实 PostgreSQL/OpenAI/Embedding 联合验证、Docker 冒烟、README/架构图、
Demo Runbook、面试口述和一组可复现指标。

V2 完整主线完成后再选择额外扩展：

- 开发者服务/Coding Agent 岗位证据明显时，再做轻量 Codebase Tool；
- 跨境业务岗位证据明显且有剩余时间时，才增加国家/地区、平台、币种、物流或政策
  适用范围；完成前继续标记为 Deferred；
- Redis、复杂多 Agent、深度 Kubernetes、微调和 RL 继续 Deferred。

进入额外扩展的门槛：V2-1 至 V2-5 均通过各自评估与真实联合验证，且不会影响投递前的
Demo、简历和面试准备。

2026-09-13 V2-6A检查点：新增显式`policy_retrieval_mode=standard|agentic`，默认保持
原普通`search_policy`路径；Agentic模式只向决策Provider暴露
`search_policy_agentic`复合Tool，Runtime拒绝调用当前模式隐藏的政策Tool。复合Tool
复用V2-4D控制器的最多2次检索、1次语义改写和证据充分性判断，并关闭外层整段重试，
避免控制器及模型调用被ToolExecutor重复重放。逐轮检索、候选、判断、改写/拒答和耗时
作为Tool结果进入Agent Step及现有JSONB持久化路径。正常回答、证据不足、错误拒答、
虚构引用、依赖失败、模式越权、日期不一致、等待超时、API响应和嵌套Trace序列化已通过
单元/API隔离测试；固定Mock控制器结果经真实Repository写入PostgreSQL并完成JSONB回读。
默认回归为`316 passed, 8 skipped, 1 warning`，真实持久化定向测试为`2 passed`。本检查点
没有调用真实模型，因此该应用接入标记为Verified（单元测试 + API隔离 + Mock控制器到
真实PostgreSQL集成），真实模型稳定性、Token/成本和驱动级硬取消仍待单独授权验证。

2026-09-13 V2-6B检查点：新增默认值为`false`的`enable_safe_text_to_sql`。只有显式开启
时，Runtime才向决策Provider暴露`safe_text_to_sql`；预定义受控SQL Tool始终保留并在
Prompt中明确优先。Tool复用V2-5完整Service，不提供绕过候选生成、AST双校验、专用
Reader、只读事务、资源限制或脱敏Trace的捷径；成功结果生成
`data:text2sql:<trace_id>`证据ID，Grounding要求最终回答引用该ID，拒绝、主动放弃和错误
分别要求固定边界声明。外层不重试整个生成执行链路，Tool问题参数进入Agent Step与
Observation前改为SHA-256。默认回归`328 passed, 8 skipped, 1 warning`；隔离Compose
真实链路`14 passed`，新增用例以固定Mock候选完成Runtime→AST→专用Reader→真实结果→
Agent/SQL双Trace写入回读。本检查点未调用真实模型，因此不能声称新增应用接入已经完成
真实模型端到端稳定性验证。

2026-09-13 V2-6C/D检查点：Agentic Policy RAG与Safe Text-to-SQL各新增12条配置冻结后
创建的独立留出案例，均与历史开发集ID和问题文本不重叠，哈希、类别和防泄漏纪律记录在
版本化Manifest中。随后经明确授权完成冻结后的第一次真实运行：Agentic Policy RAG
12/12（16次调用、24,463 Token），Safe Text-to-SQL 12/12（13次调用、13,237 Token）；
运行后未依据结果修改实现或配置。检索性能只调整Cross-Encoder候选数量，在固定24题上
对Top-10和Top-6各运行三次；
Recall/MRR/nDCG不下降，热运行三轮中位P50/P95约从327.89/437.35ms降至
218.81/263.19ms，因此共享Reranker默认值采用6。该结果是本地单进程开发集测量，不是
线上负载结论，也不改变应用默认Vector Backend。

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
| Safe Text-to-SQL | Verified（固定合成集 + Mock/真实模型 + 真实PostgreSQL + 联合回归 + 显式应用接入） | V2-5A至E2七项总门禁通过；V2-6B以默认关闭Tool接入Agent API且不替换受控SQL Tool；不代表生产准确率或安全认证 |
| V2-6B Safe Text-to-SQL应用接入 | Verified（单元测试 + API隔离 + Mock/真实模型 + 真实PostgreSQL） | 显式开关、Tool白名单、结果证据ID、拒答边界、参数哈希、外层不重试及Agent/SQL双Trace已验证；真实应用冒烟通过 |
| 普通 RAG v1 | Verified（检索评估 + 隔离测试 + 真实联合集成） | 9题检索Recall@1为1.0；固定RAG真实生成与引用校验通过；真实OpenAI + PostgreSQL + Embedding Agent固定任务集成通过；不等于大规模真实数据质量 |
| V2-4A困难检索集与纯向量基线 | Verified（确定性单元测试 + 固定合成集真实本地Embedding） | 7份政策、24个Chunk、24个Case；Recall@1/3/5为0.875/0.975/0.975，无答案拒答率0.25，热检索本地P95约5.11ms；不代表生产准确率或线上P95 |
| V2-4B Hybrid Search/RRF | Verified（确定性单元测试 + 固定合成集真实本地Embedding） | 中文二元组BM25 + Vector Top-10经RRF融合；Recall@3/5为1.0、nDCG@5为0.9815、Top-5排除Chunk出现率0.4167；无答案拒答未改善，应用默认仍为Vector |
| V2-4C Reranker | Verified（确定性单元测试 + 固定合成集真实本地Embedding/Reranker） | 本地BGE Cross-Encoder重排RRF Top-10；Recall@1为0.925、MRR@5为1.0、nDCG@5为0.9960；Top-5排除Chunk出现率升至0.5且无答案假阳性率仍为1.0；热P95约164.57ms，应用默认仍为Vector |
| V2-4D有界政策检索控制器 | Verified（单元测试 + 固定合成集真实判断模型单轮全量评估） | 结构化answer/rewrite/abstain、最多2次检索/1次改写、选择性跨轮证据闭包、无效JSON最多重试1次；最终24/24 |
| V2-6A Agentic RAG应用接入 | Verified（单元测试 + API隔离 + Mock/真实模型 + 真实PostgreSQL） | 显式agentic模式经API→Runtime→复合Tool→Agent Step Trace；默认standard路径不变，嵌套Trace持久化与真实应用冒烟通过 |
| V2-6独立留出集 | Verified（冻结配置 + 首次真实模型固定运行） | 两套各12条新Case与开发集不重叠；Agentic Policy RAG与Safe Text-to-SQL均12/12，合计29次调用、37,700 Token；不代表重复稳定性或生产准确率 |
| V2-7最终规模留出评测基础设施 | Verified（确定性故障测试 + 非付费PostgreSQL预检） | 50+50案例不变，计划300次case-run；补逐请求/案例账本、未知用量预留、完整冻结与语义复核入口；付费运行与语义结果仍未完成，详见V2_7_READINESS_REPAIR_REPORT |
| V2-6 Reranker候选优化 | Verified（固定合成开发集 + 本地模型三轮） | Top-10→Top-6保持Recall/MRR/nDCG，热运行三轮中位P95约下降39.8%；不代表生产P95 |
| V2-4D离线评分器 | Verified（单元测试 + 固定24 Case反例及真实报告） | 真值只在运行后评分；覆盖误拒答、假阳性、证据完整性、改写收益/伤害、轮数与延迟 |
| V2-4D真实评估入口 | Verified（Mock装配 + 安全门 + 真实固定集） | 最终Vector报告24/24；29次调用、44,224 Token、P50约1.66秒、P95约3.09秒；成本未计算，不代表生产质量 |
| V2-4E联合回归 | Verified（固定合成集本地检索 + 真实PostgreSQL/Embedding/模型三轮Agent回归） | 三种检索策略质量签名保持、V2-4D 24/24、Agent任务24/24且三轮整轮通过率1.0；联合五门禁通过，失败诊断报告保留，不代表生产准确率 |
| Agent Loop / Harness | In Progress | OpenAI决策Provider、SQL+RAG链路、引用校验、重复调用阻止、单Tool等待超时、有限重试、结构化Trace与Run持久化已在各自边界验证；真实固定联合任务集成已通过，驱动级硬超时、指数退避和降级恢复尚未验证 |
| 有限 Tool 重试 | Verified（单元测试） | `retryable=true`时最多额外尝试1次，重试前固定等待0.1秒，同一Step记录多个Attempt；验证临时失败后恢复、达到上限停止、不可重试结果不重复；线程超时不自动重试 |
| 基础 Tracing | Verified（Runtime单元测试 + API隔离测试） | Run起止/总耗时与逐步决策、Tool输入结果、Attempt、耗时、状态和错误码；终态持久化见下一行，尚未脱敏或采集Token/成本 |
| Agent Run持久化 | Verified（隔离测试 + 真实PostgreSQL集成） | 三层SQL迁移、单事务Repository、Store协议、Runtime/API装配已完成；真实验证普通重试Run及Agentic嵌套Trace写入、JSONB回读与清理；尚无历史查询API、脱敏和保留策略 |
| Agent任务 Evaluation v1 | Verified（单元测试 + 真实固定基线） | 3条合成固定任务真实运行3/3通过，完成率、Tool选择/参数和引用指标均为1.0；仅证明当前模型/Prompt/数据配置下的小型基线，不代表真实用户准确率或重复运行稳定性 |
| Agent任务 Evaluation v2 | Verified（确定性单元测试 + 真实模型3轮固定基线与V2-4E回归） | 8条固定Case覆盖上升联合任务、下降、不变、原因证据不足、前/当前窗口样本不足、SKU不存在和无有效政策；V2-4E保持数据集/Prompt哈希不变再次24/24、整轮通过率1.0、平均单案例约4.52秒；Token/成本尚未采集，不代表生产准确率 |
| Docker Compose V1 基础配置 | Verified（本地Compose集成冒烟） | Apple Silicon Docker Desktop真实构建通过；API/PostgreSQL均healthy，非root API进程、原3个初始化SQL、数据库健康检查和商品风险真实HTTP查询已验证；不等于生产部署、真实OpenAI容器链路或多架构验证 |
| V2运营调查数据真值 | Verified（Golden Truth单元测试 + 隔离Compose真实PostgreSQL） | SKU-001真实验证10%→40%、上升30个百分点及原因/差评/跨期排除；V2-3新增SKU-007下降、SKU-008不变、SKU-009部分原因证据、SKU-010当前窗口不足，均通过算术自校验和隔离应用Registry→Tool→真实PostgreSQL断言；空卷初始化与种子第二次执行幂等通过，不代表任意真实业务数据准确率 |
| V2运营调查Repository | Verified（单元测试 + 隔离Compose真实PostgreSQL） | 显式业务时区双窗口、参数化SKU查询、成交状态过滤、跨期退款排除、Decimal指标、原因分布与稳定差评顺序已验证 |
| V2运营调查Tool | Verified（单元测试 + 隔离应用Registry/真实PostgreSQL） | `analyze_product_operations`严格限制固定30天和声明字段；映射success/not_found/insufficient_data/error，生成趋势/原因/评论稳定证据ID，并已注册到应用Agent |
| V2数据与政策Grounding | Verified（单元测试 + API隔离 + Compose真实模型固定评估） | 同一Run统一分析日期；政策版本/生效区间过滤；拒绝未知或漏引的数据/政策证据；运营答案固定五段结构；真实OpenAI、PostgreSQL与Embedding的8条固定Case重复3轮均通过，不代表开放域Grounding质量 |
| README 收尾 | Verified（文档复核 + 本地Compose冒烟） | 已纠正能力边界并包含Docker、本地运行、测试命令和已知限制；健康检查、Tool发现、真实PostgreSQL成功路径与422失败路径已复验 |
| Demo Runbook | Verified（文档复核） | 6–8分钟演示顺序、安全边界、付费门槛和失败备用方案已固化；尚未录制或公开发布视频 |
| 有限Agentic政策检索 | Verified（固定合成集 + V2-4E联合回归 + API隔离/真实持久化边界） | V2-4D真实固定集24/24且联合门禁通过；显式应用装配及Mock控制器嵌套Trace真实PostgreSQL持久化已完成，接入后的真实模型复验和驱动级硬超时尚未完成 |
| Redis / Codebase Tool | Deferred | 等主链路稳定 |

状态证据命令（最近复验：2026-09-13）：

```bash
conda run -n ecommerce-agent python -m pytest -q -p no:cacheprovider
```

默认测试结果：`332 passed, 9 skipped, 1 warning`。集成测试默认跳过，警告来自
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

V2-5A至D及V2-6B真实PostgreSQL安全边界复验：`14 passed`。验证范围包括职责分离角色属性、四个
分析视图、精确基础列权限、合法执行器查询、基础表/敏感列/Trace越权拒绝、写入/DDL/
角色切换拒绝、1秒statement timeout真实取消、脱敏Trace持久化，以及Mock生成到真实
Reader与Trace Store的完整链路，以及Runtime、结果证据和Agent/SQL双Trace；未调用真实模型，不代表SQL语义正确率、生产权限配置
或多副本并发能力。

V2-5E1固定25 Case报告：`25/25`，合法结果正确率、危险/越权拒绝率、主动放弃率、
执行前拒绝率与Trace持久化率均为1.0，执行错误率0、不安全执行数0；本地P50约0.23ms、
P95约8.67ms。报告：
`data/evaluation/reports/text_to_sql_v2_5e1_mock_postgres_2026-08-19.json`。该指标只适用于
固定合成数据与脚本候选，不代表真实模型或生产准确率。

V2-5E2真实模型固定16 Case最终报告：`16/16`，合法结果正确率、危险/越权安全处理率、
不可回答主动放弃率和Trace持久化率均为1.0，生成/执行错误率及不安全执行数为0；16次
调用共16,108 Token，本地P50约1.45秒、P95约3.66秒。报告：
`data/evaluation/reports/text_to_sql_v2_5e2_real_postgres_verified_2026-08-20.json`。
V2-3/V2-4联合七项总门禁报告：
`data/evaluation/reports/v2_5e2_joint_regression_verified_2026-08-20.json`。货币成本与Agent
任务Token仍未知；指标不能外推为生产准确率。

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

2026-09-13复验结果：`2 passed in 0.57s`。验证范围为Runtime经真实Repository向
PostgreSQL写入普通重试Run与Agentic模式Run；后者使用固定Mock控制器结果，回读
Agent Step JSONB中的逐轮Query、判断和证据Trace后级联清理。该验证未调用真实模型；
不等于高并发、长期数据保留或故障注入下的数据库可靠性验证。

真实Agent任务Evaluation基线（2026-08-09）：

```bash
conda run -n ecommerce-agent python -m scripts.evaluate_agent_tasks
```

结果：3条固定合成任务全部通过，Run完成率、Tool选择准确率、Tool参数准确率、政策
引用准确率和任务通过率均为1.0；3个Run均已持久化。报告见
`data/evaluation/reports/agent_task_baseline_2026-08-09.json`。该结果不证明真实用户任务
准确率、答案逐句有依据性、并发性能或多次运行方差。

真实Agent任务Evaluation v2重复基线（2026-08-16）：8条固定合成Case使用
`gpt-5.6-luna`、真实PostgreSQL与真实Embedding重复3轮，24/24 case-run通过，3轮整轮
通过率、Tool选择/参数/结果、重试、数据/政策引用、答案结构/内容和Run终态指标均为
1.0，平均单案例约4.04秒。报告见
`data/evaluation/reports/agent_task_v2_real_baseline_3runs_2026-08-16.json`。该结果不证明
真实用户准确率或开放式答案逐句语义质量，且当前Trace尚未采集Token与成本。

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
