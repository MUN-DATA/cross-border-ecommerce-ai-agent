# Enterprise Data & Knowledge AI Agent Platform

一个可追踪、可评估的企业级数据与知识 AI Agent 平台原型，当前以电商运营风险与
政策分析作为演示场景。系统通过受控 SQL 分析工具查询结构化业务数据，通过 RAG
工具检索平台政策，并由有边界的 Agent Runtime 完成工具选择、有限重试、引用校验、
Trace 持久化与离线评估。

> 本项目是自主 Portfolio Project。商品、订单、评论、退款和政策数据均为合成数据，
> 不代表任何真实企业或生产系统。

当前实现覆盖通用电商商品风险和政策检索，尚未包含国家/地区、平台、币种、税费、
关务或跨境物流等领域要素，因此不宣称已经实现跨境业务能力。仓库名称暂时保留，
跨境电商仅作为后续可选扩展方向；平台核心能力不依赖特定业务领域。

## V2-7 评测就绪修复

50条政策RAG与50条Safe Text-to-SQL案例保持不变；三轮计划为300次case-run，尚未执行
本版本付费评测。2026-09-18仅修复评分分层、失败取证、预算计数和冻结门禁，不增加业务功能。
答案语义正确率与引用支持率须在运行后单独复核，未复核时为`null / pending_review`，不能用
证据Recall或引用ID校验率代替。SDK隐式重试关闭，未知usage保留预算预留；逐请求和逐案例
写入本地JSONL，数据库Trace不再自动清理。正式运行仅允许两任务共享预算一起执行，首轮禁止覆盖。
详见[评测修复与门禁报告](docs/V2_7_READINESS_REPAIR_REPORT.zh-CN.md)。

## 已验证能力

- FastAPI API、Pydantic 请求/响应校验与统一错误边界；
- PostgreSQL 业务模型、合成种子数据与受控只读商品风险查询；
- Tool Base Protocol、Tool Registry、`get_product_risk`、
  `analyze_product_operations` 与 `search_policy`；
- 普通 RAG v1：中文 Embedding、向量检索、带来源回答和引用白名单校验；
- V2-4A政策检索困难集：7份合成政策、24个Chunk和24个固定Case，已保存纯向量
  Recall/MRR/nDCG、拒答行为及本地延迟基线；
- V2-4B Hybrid Search：确定性中文二元组BM25与向量两路召回、RRF排名融合和可切换
  评估入口；在同一困难集上保存Vector/Hybrid质量与本地延迟对比；
- V2-4C Reranker：使用本地`BAAI/bge-reranker-base` ONNX Cross-Encoder对RRF
  Top-10候选二次排序，并保存同一固定集上的质量、候选污染与延迟对比；
- V2-6检索性能收口：固定24题三轮本地实验将Cross-Encoder候选默认值从10降至6，
  Recall/MRR/nDCG不下降，热运行中位P95从437.35ms降至263.19ms；
- V2-4D有界政策检索：独立控制器可在每轮检索后结构化判断直接采用证据、改写一次或
  拒答，选择性合并跨轮互补证据并记录Trace；固定24题真实判断模型评估已保存；
- V2-6A Agentic RAG应用接入：`POST /agent/runs`可通过显式
  `policy_retrieval_mode=agentic`启用有界政策检索复合Tool；默认仍为普通检索，逐轮
  检索、判断、改写或拒答Trace随Agent Step返回并进入现有持久化结果；
- V2-4D离线评分器：复用同一24 Case真值，在控制器运行结束后测量有答案正确/误拒答、
  无答案拒答/假阳性、最终证据、改写收益/伤害、轮数和端到端延迟；真值不会传给运行时；
- V2-4D真实评估入口：可装配Vector/Hybrid/Reranked Backend、Responses判断Provider、
  有界控制器和评分器，保存数据/语料/Prompt哈希、非敏感配置与Token；
- V2-4E联合回归：在固定哈希不变的前提下复跑三种检索策略，并联合校验V2-4D政策
  检索与V2-3 Agent任务；版本化报告的五项回归门禁全部通过；
- Agent Runtime：动态工具选择、统一分析日期、最大步数、重复调用阻止、等待超时、
  有限重试、数据/政策双 Grounding 和结构化 Trace；
- Agent Run、Step、Attempt 三层 Trace 的 PostgreSQL 单事务持久化；
- V2-5 Safe Text-to-SQL：最小分析Schema、业务语义、PostgreSQL AST白名单、专用只读
  Reader、结构化候选Provider、安全编排、脱敏Trace、E1/E2安全评估和联合回归；
- V2-6B Safe Text-to-SQL应用接入：`POST /agent/runs`可通过显式
  `enable_safe_text_to_sql=true`开放长尾分析Tool；受控SQL Tool始终保留，结果通过
  稳定数据证据ID约束最终回答，Tool问题参数在Step/Observation Trace中只保存哈希；
- Agent Evaluation v1：已保存首个真实固定基线；Evaluation v2 已实现业务数字、
  数据/政策引用、答案结构/内容、拒答结果和重试轨迹的确定性评分，以及重复运行稳定性
  报告；8条固定合成Case的真实模型3轮基线为24/24 case-run通过。
- V2-6独立留出契约：为Agentic Policy RAG和Safe Text-to-SQL分别冻结12条新案例，
  与开发集ID及问题文本不重叠；首次真实模型运行均为12/12，完整失败记录与Token已保存。

Docker Compose 的 API + PostgreSQL 本地运行配置已通过真实构建与集成冒烟验证：
两个容器健康、数据库初始化完成，API 健康检查、数据库连接和商品风险查询成功。
该边界属于本地 Compose 验证，不等于生产部署验证。

当前默认测试基线为`356 passed, 9 skipped, 1 warning`（2026-09-18），集成测试默认跳过。具体验证
边界见[项目总纲](docs/AI_AGENT_PROJECT_PLAN.zh-CN.md)。V2-4在固定合成集、本地检索
模型、真实判断模型与真实Agent三轮联合回归边界内为Verified；V2-5在固定合成集、
真实模型、真实PostgreSQL和V2-3/V2-4联合回归边界内为Verified。V2-4D已完成显式可选
API→Runtime→复合Tool→Agent Step Trace接入，并通过单元、API隔离和Mock控制器到真实
PostgreSQL的嵌套Trace持久化测试；新增可选模式又通过2条真实模型应用冒烟。驱动级
硬超时、重复运行稳定性和生产部署仍未完成。

V2-5A已完成威胁模型、最小分析Schema和固定安全攻击集；V2-5B完成PostgreSQL AST
白名单与LIMIT规范化；V2-5C完成职责分离角色、只读事务、硬超时和结果资源边界；
V2-5D完成裁剪Schema、结构化`generate/abstain`候选Provider、安全编排和脱敏Trace
持久化。D已用Mock生成走通真实PostgreSQL，只能标记为Verified（Mock生成单元测试 +
Mock生成到真实PostgreSQL集成），没有真实模型SQL正确率。V2-5E1又在25条固定合成
Case上完成Mock Provider + 真实PostgreSQL评估；E2随后使用
真实模型运行16条自然语言固定集，最终16/16通过，并复核三种政策检索、V2-4D 24/24
与V2-3 Agent三轮24/24。V2-6B再将执行链路注册为默认关闭的显式可选Tool。模型始终
只有候选生成能力，不持有数据库连接；Safe Text-to-SQL不会替换现有预定义SQL Tool，
也不会在未显式授权的Run中暴露给模型。

## 架构与数据流

```text
Client
  ↓
FastAPI
  ↓
Agent Runtime / Harness
  ├── Decision Provider
  ├── Tool Registry / Executor
  │   ├── Product Risk SQL Tool ──────────→ PostgreSQL
  │   ├── Operations Investigation Tool ──→ PostgreSQL
  │   ├── Standard Policy RAG Tool ───────→ Date-filtered policy index
  │   └── Agentic Policy Tool（显式模式）
  │       └── Search → Assess → Rewrite/Abstain（最多2轮）
  ├── Safe Text-to-SQL Tool（显式启用）
  │   └── Candidate Provider → AST Validator → Read-only Executor → Sanitized Trace
  ├── Timeout / Retry / Grounding
  └── Run / Step / Attempt Trace ─────────→ PostgreSQL
  ↓
Grounded answer with data evidence and policy chunk citations

Fixed task set ──→ Offline Evaluation Runner ──→ JSON report
```

`get_product_risk` 与 `analyze_product_operations` 都只执行开发者预定义的只读查询，
不接受任意 SQL；它们属于 Controlled SQL Analytics Tool，不是 Text-to-SQL。

## 快速开始：Docker Compose

前置条件：Docker Engine 与 Docker Compose。基础 SQL Demo 不需要 OpenAI API Key。
Compose 不向宿主机暴露 PostgreSQL 端口，因此可与本机运行在 `5432` 的 PostgreSQL
并存；API 在 Compose 内部通过 `db:5432` 访问容器数据库。

```bash
docker compose up --build -d
docker compose ps
```

首次创建 PostgreSQL 数据卷时，官方镜像会按顺序执行：

1. `sql/001_init_schema.sql`：业务表、约束和索引；
2. `sql/002_seed_data.sql`：合成演示数据；
3. `sql/003_agent_run_tracing.sql`：Run、Step、Attempt Trace 表；
4. `sql/004_v2_operations_seed.sql`：V2 两个时间窗口的合成运营调查数据；
5. `sql/005_v2_5_text_to_sql_security.sql`：最小分析视图、职责分离的所有者与只读执行角色；
6. `sql/006_v2_5_text_to_sql_tracing.sql`：脱敏的生成、验证、拒绝与执行Trace。

`004` 已通过隔离 Compose 项目的空数据卷初始化与真实 PostgreSQL 只读查询验证；当前
边界只证明 V2 种子 SQL 和手算真值，不等于 API + PostgreSQL 的完整 V2 冒烟。
`005` 已在真实PostgreSQL上验证Reader不能读取基础表、敏感列或Trace，不能写入、建表
或切换到视图所有者，且数据库能真实取消超时查询。已有Compose数据卷不会自动重跑新增
初始化脚本；升级旧卷时需由维护者显式应用`005`，不能通过删除数据卷来代替迁移。

验证服务和数据库：

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/health/database
curl http://127.0.0.1:8000/products/2/risk
```

交互式 API 文档：<http://127.0.0.1:8000/docs>

停止容器但保留数据库数据：

```bash
docker compose down
```

只有需要重新执行全部初始化 SQL、且确认可以删除本地 Compose 数据时，才运行：

```bash
docker compose down -v
```

`-v` 会删除本项目 Compose 创建的 PostgreSQL 数据卷和 Embedding 模型缓存卷，
数据不可从这些卷恢复。

### 可选：启用真实 Agent / RAG 生成

`POST /agent/runs`、`POST /policies/answer` 和真实 Evaluation 会调用 OpenAI 并产生费用。
先在当前 shell 中设置 Key，再启动 Compose；不要把真实 Key 写进仓库：

```bash
export OPENAI_API_KEY="your-key"
docker compose up --build -d
```

示例 Agent 请求：

```bash
curl -X POST http://127.0.0.1:8000/agent/runs \
  -H 'Content-Type: application/json' \
  -d '{"query":"分析商品 2 的经营风险，并结合适用的售后政策给出建议。"}'
```

显式启用有界Agentic政策检索（会同时产生Agent决策和证据判断模型调用）：

```bash
curl -X POST http://127.0.0.1:8000/agent/runs \
  -H 'Content-Type: application/json' \
  -d '{"query":"分析商品 2 的经营风险，并结合适用的售后政策给出建议。","policy_retrieval_mode":"agentic"}'
```

省略该字段时始终使用原有`standard`路径。两种模式在同一个Run中互斥，Runtime会拒绝
模型调用当前模式未开放的政策Tool。

显式启用Safe Text-to-SQL长尾分析（Agent决策与SQL候选生成都会产生模型调用）：

```bash
curl -X POST http://127.0.0.1:8000/agent/runs \
  -H 'Content-Type: application/json' \
  -d '{"query":"按商品类别统计当前允许视图中的商品数量。","enable_safe_text_to_sql":true}'
```

省略或设为`false`时，Runtime不向模型暴露`safe_text_to_sql`；预定义的
`get_product_risk`和`analyze_product_operations`不受影响并继续优先使用。

## 本地 Python 开发

项目当前使用 Conda 环境 `ecommerce-agent`。复制配置模板后，请自行填写本地数据库
连接；不要提交真实 `.env`：

```bash
cp .env.example .env
conda activate ecommerce-agent
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

本地模式需要 PostgreSQL 已创建并依次应用 `sql/001`至`006`六个脚本。

## API 与工具

主要接口：

```text
GET  /health
GET  /health/database
GET  /products
GET  /products/{product_id}/risk
GET  /tools
POST /policies/answer
POST /agent/runs
```

当前注册工具：

```text
get_product_risk           # V1 累计风险受控 SQL 分析
analyze_product_operations # V2 双窗口运营调查与数据证据
search_policy              # 按分析日期过滤的普通 RAG 政策检索
search_policy_agentic      # 显式模式下最多两轮检索/一次改写/证据不足拒答
safe_text_to_sql           # 显式启用的长尾分析安全SQL链路
```

V2 Agent 可动态选择运营调查和政策检索 Tool。运营趋势、退款原因、评论和政策 Chunk
均返回稳定证据 ID；最终答案必须引用本次 Run 实际观察到的证据，并使用结论、关联信号、
政策依据、运营建议和限制五段结构。

## 测试与评估

默认单元测试与 API 隔离测试不连接真实外部服务：

```bash
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider
```

真实 PostgreSQL 商品风险工具集成测试：

```bash
RUN_POSTGRES_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_postgres_product_risk.py
```

真实 PostgreSQL V2 运营调查 Repository 与 Tool 集成测试：

```bash
RUN_POSTGRES_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_postgres_product_operations_repository.py
```

V2-5C真实PostgreSQL角色、权限、只读事务与超时测试（不调用模型）：

```bash
docker compose run --rm \
  -e RUN_POSTGRES_INTEGRATION=1 \
  -v "$PWD/tests:/app/tests:ro" \
  api python -m pytest -q -p no:cacheprovider \
  tests/integration/test_text_to_sql_database_boundary.py
```

结果：`13 passed`。该命令要求数据库已应用`005`和`006`；除数据库安全边界外，还覆盖
Mock生成→真实Reader→脱敏Trace持久化。它不代表真实模型SQL语义正确率、生产权限
配置或多副本并发能力。

V2-5E1固定安全评估（Mock Provider，不调用模型）：

```bash
docker compose run --rm \
  --user "$(id -u):$(id -g)" \
  -e RUN_TEXT_TO_SQL_E1=1 \
  -v "$PWD/data/evaluation/reports:/app/data/evaluation/reports" \
  api python -m scripts.evaluate_text_to_sql_e1
```

最终报告为
`data/evaluation/reports/text_to_sql_v2_5e1_mock_postgres_2026-08-19.json`：25/25通过，
合法结果正确率、危险/越权拒绝率、主动放弃率和Trace持久化率均为1.0，执行错误率和
不安全执行数为0；本地P50约0.23ms、P95约8.67ms。固定合成集指标不能外推为生产准确率，
且`real_model_called=false`，真实模型Token与成本仍为未知。

V2-5E2真实模型固定集（会产生费用，必须显式授权）：

```bash
docker compose run --rm \
  --user "$(id -u):$(id -g)" \
  -e RUN_TEXT_TO_SQL_E2=1 \
  -v "$PWD/data/evaluation/reports:/app/data/evaluation/reports" \
  api python -m scripts.evaluate_text_to_sql_e2 \
  --confirm-paid-model
```

最终报告为
`data/evaluation/reports/text_to_sql_v2_5e2_real_postgres_verified_2026-08-20.json`：16/16
通过，合法结果正确率、危险/越权安全处理率、不可回答主动放弃率和Trace持久化率均为
1.0，生成/执行错误率及不安全执行数为0。16次调用共16,108 Token；货币成本未硬编码，
保持未知。本地P50约1.45秒、P95约3.66秒。总门禁报告为
`data/evaluation/reports/v2_5e2_joint_regression_verified_2026-08-20.json`。这些指标只适用
于固定合成集和当前配置，不能外推为生产准确率。

纯向量政策困难集评估（本地FastEmbed，不调用付费生成模型）：

```bash
conda run -n ecommerce-agent python -m scripts.evaluate_policy_retrieval
```

使用同一困难集运行Hybrid Search：

```bash
conda run -n ecommerce-agent python -m scripts.evaluate_policy_retrieval \
  --strategy hybrid
```

使用Hybrid的RRF Top-10候选运行本地Cross-Encoder Reranker：

```bash
conda run -n ecommerce-agent python -m scripts.evaluate_policy_retrieval \
  --strategy hybrid_reranked
```

首次运行会下载约1.04GB的开放模型文件；不调用付费生成模型，但下载时间不能与缓存
命中后的模型初始化或热检索延迟混为一谈。

V2-4A固定合成集包含24题，其中20题可回答、4题为近领域无答案。2026-08-17纯向量
基线的Recall@1/3/5分别为0.875/0.975/0.975，MRR@5为0.975；当前`0.64`阈值只正确
拒绝1/4无答案题，无答案假阳性率为0.75。报告见
`data/evaluation/reports/policy_vector_v2_4a_baseline_2026-08-17.json`。这些指标只适用于
当前合成语料、查询、Embedding模型和本地单进程配置，不代表生产准确率或线上P95。

V2-4B的BM25 + Vector + RRF在同一固定集上将Recall@3/5从0.975提高到1.0、nDCG@5
从0.9622提高到0.9815，并把Top-5排除Chunk出现率从0.5417降到0.4167；配对本地运行
的热检索P95从约2.87ms增加到约3.62ms。Hybrid仍未解决否定/例外Top-1和无答案拒答，
且归一化RRF分数不是余弦相似度，不能直接复用`0.64`作为已校准阈值。应用默认
`search_policy`仍使用纯向量Backend，V2-4D证据充分性与联合回归前不提升默认策略。

V2-4C使用`BAAI/bge-reranker-base`对Hybrid RRF Top-10候选重排。同一语料、Case和
真值哈希下，Recall@1从0.875提高到0.925，Recall@3/5保持1.0，MRR@5从0.975提高到
1.0，nDCG@5从0.9815提高到0.9960；它修正了已使用商品例外条款的Top-1错误。但
Top-5排除Chunk出现率从0.4167升至0.5，无答案假阳性率仍为1.0，说明Reranker改善
相关证据排序但不能代替证据充分性判断。缓存命中后的本地热检索P95约164.57ms，明显
高于Hybrid的约3.62ms；首次下载运行约263秒，缓存命中后的首次模型/索引初始化约
1.75秒。应用默认Backend继续保持Vector，待V2-4D与联合回归后再决定运行时策略。

V2-6只改变送入Cross-Encoder的候选数量，在同一24题开发集上对Top-10与Top-6各运行
三次。质量指标保持一致；三轮热运行中位P50/P95从约327.89/437.35ms降至
218.81/263.19ms，因此离线Reranker共享默认值采用6。该数字来自本地单进程固定合成
集，不是生产负载测试；应用默认政策Backend仍保持Vector。

V2-4D的`BoundedAgenticPolicyRetriever`调用现有`search_policy`，
再由可替换的证据判断Provider返回`answer`、`rewrite`或`abstain`。默认预算为最多2次
检索、最多1次改写、总计5秒；最终回答只能采用本轮真实返回且被明确选中的Chunk。
每轮Query、检索状态、候选Chunk、耗时和判断结果会进入本次结果Trace。该总时限目前
是调用前后的协作式检查，不能中断已经阻塞的Backend或模型调用；真实评估脚本使用
30秒总预算。V2-6A已将控制器封装为显式可选`search_policy_agentic`复合Tool，嵌套
Trace会随Agent Step结果进入现有JSONB持久化路径；该新增路径已完成Repository单元、
API隔离、Mock控制器到真实PostgreSQL持久化和真实模型应用冒烟。

V2-4D离线评分器只把`query`、`top_k`和`as_of_date`交给控制器，待运行结束后才使用
`expected_chunk_ids`与`excluded_chunk_ids`评分，避免运行时读取答案。指标同时包含
有答案误拒答与无答案假阳性：固定24 Case上的“全部拒答”反例虽然能把无答案假阳性率
降到0，但会误拒全部20个有答案Case，整体正确率仅为4/24。该反例证明评分契约能阻止
用“全部拒答”刷单项指标。

V2-4D真实评估脚本已完成Mock装配、安全门和真实固定集运行。脚本默认
`min_score=-1.0`，让充分性判断Provider审查Top-K候选，而不是继续使用未校准的
`0.64`分数提前拒答。真实运行必须同时满足专用环境开关、命令行付费确认和进程中已
注入API Key；Key值不会写入报告。报告记录模型调用数和Provider返回的Token用量，
但不硬编码可能变化的价格，因此`cost_usd`暂为空。最终报告
`agentic_policy_vector_v2_4d_real_verified_2026-08-18.json`在固定24题上得到24/24；
有答案正确率、无答案拒答率和expected证据Recall均为1.0，假阳性、排除证据选择和
错误率均为0。共29次判断模型调用、44,224 Token，P50约1.66秒、P95约3.09秒。
这只是当前合成集与单轮真实运行结果，不代表生产准确率、稳定性或线上延迟。

V2-4E继续复用相同的24题、24个Chunk和语料哈希，重新运行Vector、Hybrid与
Hybrid + Reranker。三种策略的Recall/MRR/nDCG、拒答和排除Chunk质量签名均与原基线
一致；本轮本地热P95分别约5.27ms、6.02ms和461.29ms，延迟只作当前环境观测，不设为
跨机器硬门禁。随后复核V2-4D最终24/24报告，并用真实PostgreSQL、Embedding与
`gpt-5.6-luna`重跑Agent Evaluation v2三轮，最终24/24 case-run通过、三轮整轮通过率
及全部确定性维度均为1.0，平均单Case约4.52秒。联合报告见
`data/evaluation/reports/v2_4e_joint_regression_2026-08-19.json`；Token/成本未采集的
Agent任务报告仍记为未知，不是零成本。

本轮还暴露了两类工程故障：旧PostgreSQL持久卷不会自动执行后来新增的
`004_v2_operations_seed.sql`，导致第一次回归仅9/24；补种并通过7项真实数据库集成
测试后恢复到22/24，剩余两次失败是模型把真实证据ID写成`[ id ]`或
`[数据证据ID]id`。Runtime现在仅对本轮已观察ID做确定性格式规范化，虚构ID仍会被
Grounding拒绝。两份失败报告保留为诊断证据，未覆盖或修改固定Case。

得到新窗口明确付费授权后，可先只运行3个冒烟Case（该命令会产生费用）：

```bash
RUN_AGENTIC_POLICY_EVALUATION=1 \
conda run -n ecommerce-agent \
python -m scripts.evaluate_agentic_policy_retrieval \
  --strategy vector \
  --case-id quality-current-no-power \
  --case-id custom-quality-exception \
  --case-id unanswerable-refund-arrival \
  --confirm-paid-model
```

移除`--case-id`后会运行完整24 Case；在冒烟、失败Trace和预计调用量复核前不应直接执行。

真实 OpenAI + PostgreSQL + Embedding Agent 联合测试（会产生费用）：

```bash
RUN_AGENT_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_openai_agent_run.py
```

显式运行 Agent Evaluation v2（默认固定集；会产生费用并持久化 Run）：

```bash
RUN_AGENT_TASK_EVALUATION=1 \
conda run -n ecommerce-agent python -m scripts.evaluate_agent_tasks \
  --runs 3 \
  --confirm-paid-model
```

该入口必须同时具备环境开关、`--confirm-paid-model` 和进程内注入的
`OPENAI_API_KEY` 才会执行，避免误触发真实付费模型；密钥值不会写入报告。

`--runs 3` 表示每个 Case 重复三次，用于报告逐 Case 稳定性和整轮全通过率；不应只看
一次运行。回放 V1 历史数据集时显式传入：

```bash
RUN_AGENT_TASK_EVALUATION=1 \
conda run -n ecommerce-agent python -m scripts.evaluate_agent_tasks \
  --cases data/evaluation/agent_task_cases.json \
  --confirm-paid-model
```

2026-08-09 的 V1 固定合成基线为 3/3 任务通过，完成率、工具选择、关键参数与
政策引用指标均为 1.0。该结果只证明当前模型、Prompt、合成数据与 3 条任务配置下的
一次基线，不代表真实用户准确率、答案逐句有依据或重复运行稳定性。

V2 当前有 8 条固定任务，覆盖上升联合调查、下降、不变、原因证据不足、前/当前窗口
样本不足、SKU 不存在和无有效政策；
确定性负例测试已验证评估器能识别错误数字、错误 Tool 结果、伪造/过期引用、漏答、
错误终态、错误重试轨迹和错误强答。Runtime 还会强制样本不足、商品不存在、无有效
政策、政策检索不可用和原因证据不足时使用明确的拒答/降级表述。报告记录数据集与
Prompt哈希、模型/Runtime配置、重复次数、失败类型和延迟，并明确Token/成本尚未采集。
新增SKU-007至SKU-010已通过隔离应用Registry→Tool→真实PostgreSQL验证，种子第二次
执行保持幂等。2026-08-16 使用`gpt-5.6-luna`、真实PostgreSQL与真实Embedding执行
3轮重复基线：24/24 case-run通过，3个完整轮次均为8/8，所有确定性评分维度均为1.0，
平均单案例约4.04秒。报告见
`data/evaluation/reports/agent_task_v2_real_baseline_3runs_2026-08-16.json`。该结论只适用于
当前模型、Prompt、Runtime配置和固定合成Case；尚未采集Token/成本，也不代表生产任务
准确率或开放式答案逐句语义质量。V2-3在此验证边界内完成。

2026-08-19的V2-4E回归保持相同Case和Prompt SHA-256，最终再次得到24/24、三轮整轮
通过率1.0，平均单Case约4.52秒。报告见
`data/evaluation/reports/agent_task_v2_v2_4e_final_verified_3runs_2026-08-19.json`。

## 关键目录

```text
app/                  FastAPI、Agent Runtime、Tools、RAG 与 Evaluation
data/policies/        合成政策知识
data/evaluation/      固定评估集与已测报告
scripts/              离线评估入口
sql/                  Schema、种子数据、Trace 表与查询
tests/                单元、API 隔离和显式集成测试
docs/                 架构、概念、数据模型与复习材料
```

## 已知边界

- Compose 是本地可复现运行配置，不等于生产部署；
- API 镜像仍包含统一依赖文件中的测试依赖，尚未拆分 production/dev requirements；
- 首次实际政策检索会在缓存为空时下载并加载 Embedding 模型，需要网络且可能产生
  额外延迟；Compose 使用独立命名卷复用该缓存；
- Reranker模型约1.04GB，首次下载与模型初始化显著增加冷启动时间；当前只在离线固定
  集评估链路启用，未进入应用默认`search_policy`；
- 当前 Tool 超时是线程等待上限，不能强制取消底层数据库或网络操作；
- 通用Agent Trace尚未实现整体参数脱敏、Token/成本采集、保留策略和历史查询API；
  Safe Text-to-SQL的Tool问题参数已哈希，独立SQL Trace已脱敏，但Run级原始用户Query仍保留；
- PostgreSQL 初始化脚本只在空数据卷首次启动时自动执行；
- V2-5执行链路已作为默认关闭的显式可选Tool接入Agent API；并发门禁是单进程信号量，
  不是多副本全局配额，也尚未进行负载测试。Trace持久化失败会与查询结果分开报告，但尚未实现执行前审计
  预写；真实模型结论仅来自16条固定合成Case，不代表开放问题或生产准确率。
- Agentic政策检索只在`policy_retrieval_mode=agentic`时进入应用Tool面；复合Tool关闭外层
  整段重试以避免重复模型调用，内部只做有界语义改写。接入后的真实模型稳定性、Token/
  成本仍只在固定留出评估入口完整采集；新增应用链路已通过2条真实模型冒烟，但不代表
  重复运行稳定性或生产端到端能力。

进一步设计与验证记录：

- [V2-6A Agentic RAG应用接入报告](docs/V2_6_AGENTIC_RAG_INTEGRATION_REPORT.zh-CN.md)
- [V2-6B Safe Text-to-SQL应用接入报告](docs/V2_6_SAFE_TEXT_TO_SQL_INTEGRATION_REPORT.zh-CN.md)
- [V2-6独立留出集与性能报告](docs/V2_6_HOLDOUT_AND_PERFORMANCE_REPORT.zh-CN.md)
- [V2-6投递演示Runbook](docs/V2_6_DEMO_RUNBOOK.zh-CN.md)
- [V2-6最终交付报告](docs/V2_6_DELIVERY_REPORT.zh-CN.md)

- [项目总纲](docs/AI_AGENT_PROJECT_PLAN.zh-CN.md)
- [概念地图](docs/AI_AGENT_CONCEPT_MAP.zh-CN.md)
- [V2 运营风险调查任务契约](docs/V2_OPERATIONS_INVESTIGATION_CONTRACT.zh-CN.md)
- [V2-4 政策检索评估契约](docs/V2_4_RETRIEVAL_EVALUATION_CONTRACT.zh-CN.md)
- [V2-5 Safe Text-to-SQL安全契约](docs/V2_5_TEXT_TO_SQL_SECURITY_CONTRACT.zh-CN.md)
- [RAG 面试复盘](docs/RAG_INTERVIEW_REVIEW.zh-CN.md)
