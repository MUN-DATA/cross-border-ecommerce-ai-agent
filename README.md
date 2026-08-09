# Agentic Business Intelligence Platform

面向零售与电商经营场景的企业数据智能 Agent 项目。

项目目标是让用户通过自然语言查询经营数据和业务制度，由系统调用
Text-to-SQL、RAG与数据诊断工具，生成带数据证据和文档引用的分析结果。

> 当前处于早期开发阶段。项目中的客户、订单、评论和退款数据均为模拟数据，
> 不代表任何真实企业。

## 当前进度

- [x] FastAPI本地服务与请求校验
- [x] PostgreSQL业务数据模型
- [x] 模拟业务数据
- [x] 多表JOIN与商品风险汇总查询
- [x] FastAPI连接PostgreSQL
- [x] 商品数据访问层与数据库异常处理
- [x] API正常及数据库故障自动化测试
- [x] 单商品经营风险指标API（销量、评论、退款）
- [x] 首个结构化受控SQL工具（商品风险查询）
- [x] 最小Tool Registry（注册、发现和按名称调用）
- [x] 商品风险工具真实PostgreSQL只读集成测试
- [x] 政策Chunk、真实中文Embedding与`search_policy`检索工具
- [x] 固定政策检索评估集与Recall@1基线
- [x] 固定RAG回答服务、引用校验与API隔离测试
- [x] 真实OpenAI带引用回答集成验证
- [x] 普通RAG v1收尾与真实SQL/RAG Agent联合集成验证
- [x] Agent决策/State契约与最小循环单元测试
- [x] Agent API装配与SQL/RAG联合路径隔离测试
- [x] Agent Run内存基础Trace与正常/失败路径验证
- [x] 基于结构化`retryable`结果的有限Tool重试与Attempt Trace
- [x] Agent Run三层Trace持久化与真实PostgreSQL写入/回读验证
- [x] Agent固定任务集、确定性Trace评分器与离线批量Runner
- [ ] 安全Text-to-SQL
- [ ] 可控Agent工作流
- [ ] 评估与可观测性
- [ ] Docker与更完整的自动化测试

## 当前数据模型

```text
customers 1 ──< orders 1 ──< order_items >── 1 products
    │               │              │
    │               │              ├──< reviews
    │               │              └──< refunds
    │               ├── 0..1 shipments
    └──< support_tickets >── 0..1 orders
```

详细设计见：

- `docs/DAY_2_SCHEMA.md`
- `docs/DAY_2_SEED_DATA.md`
- `docs/RAG_INTERVIEW_REVIEW.zh-CN.md`

## 技术栈

- Python
- FastAPI
- Pydantic
- PostgreSQL
- SQLAlchemy
- psycopg
- pytest

## 本地开发

激活项目环境：

```bash
conda activate ecommerce-agent
```

启动API：

```bash
python -m uvicorn app.main:app --reload
```

接口文档：

```text
http://127.0.0.1:8000/docs
```

当前主要业务接口：

```text
GET /products
GET /products/{product_id}/risk
GET /tools
POST /policies/answer
POST /agent/runs
```

当前可复用工具：

```text
get_product_risk
search_policy
```

`POST /agent/runs`结束后会在一个PostgreSQL事务中保存Run、Step和Attempt三层
Trace。Agent执行状态与持久化状态分别返回；落库失败时API返回503，但保留真实的
Agent执行结果。首次使用前需要执行`sql/003_agent_run_tracing.sql`。

Agent Evaluation v1使用`data/evaluation/agent_task_cases.json`中的3条固定任务，
按Trace确定性检查Run完成、Tool顺序、关键参数和政策引用。可通过
`python -m scripts.evaluate_agent_tasks`显式运行真实配置；该命令会调用OpenAI并产生
费用。首个3题真实基线为3/3通过，分项指标均为1.0；结果仅适用于当前合成固定集，
报告见`data/evaluation/reports/agent_task_baseline_2026-08-09.json`。

该工具使用Pydantic校验输入和输出，将数据库查询结果统一为
`success`、`not_found`或`error`状态，可同时供FastAPI接口和后续Agent
Runtime调用。它只执行预先定义的只读查询，不允许调用方提交任意SQL。
输入模型拒绝未声明字段，因此额外的`sql`参数或拼写错误参数会在执行
Repository之前直接校验失败。

`ToolRegistry`负责集中注册工具、拒绝重复名称、输出工具的JSON Schema，
并通过稳定名称调用工具。当前商品风险API已通过Registry调用
`get_product_risk`，后续新增工具不需要在Agent核心逻辑中堆叠工具专用判断。

`search_policy`使用本地BGE中文Embedding和内存向量索引返回带来源的
政策Chunk。应用导入时只注册工具Schema，第一次真正搜索时才加载
模型并建立索引。当前9题固定合成评估集实测Recall@1为1.0，使用仅适用于
当前数据的0.64候选阈值；政策扩展后必须重新评估。

`POST /policies/answer`执行一次政策检索和一次文本生成，无证据时不调用LLM，
并拒绝模型生成的未检索`chunk_id`。当前固定Workflow、Provider和API已通过隔离测试；
一条固定政策问题已通过真实OpenAI Responses API集成验证。该边界不等于大规模
生成质量评估或真实HTTP端到端验证。

`POST /agent/runs`将OpenAI决策Provider、Agent Runtime和现有SQL/RAG工具
装配为一条有最大步数限制的基础Agent链路。当前已通过脚本决策Provider、
注册工具和Mock外部依赖的API隔离测试，验证SQL Tool、RAG Tool、Observation
与最终答案的数据流。若RAG返回政策证据，Runtime要求最终答案引用本次检索到的
真实`chunk_id`，并拒绝漏引或伪造引用。真实联合链路已有手动冒烟记录和显式
集成测试入口。Runtime会在执行前阻止同一Run内完全相同的Tool名称与参数重复
调用；ToolExecutor为单次Tool调用设置30秒等待上限并将超时归一化为
`tool_timeout`。每次Run响应还会返回UTC起止时间、总耗时和逐步结构化Trace，记录
决策类型、Tool输入/结果、决策与Tool耗时、步骤状态和错误码。当前Trace仅保存在
内存响应中，尚未脱敏、持久化或采集Token/成本。ToolExecutor只对Tool明确返回
`retryable=true`的临时故障额外重试1次，并在同一个Step下记录每次Attempt；未知
Tool、参数错误、无结果和当前线程等待超时不会自动重试。两次Attempt之间默认等待
0.1秒，避免立即重复请求刚发生故障的依赖。

普通单元与API隔离测试（默认不连接真实数据库）：

```bash
python -m pytest -q -p no:cacheprovider
```

显式运行商品风险工具的真实PostgreSQL只读集成测试：

```bash
RUN_POSTGRES_INTEGRATION=1 \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_postgres_product_risk.py
```

集成测试依赖本地`.env`、正在运行的PostgreSQL以及已导入的项目种子数据。

显式运行真实OpenAI + PostgreSQL + Embedding Agent联合测试（会产生API费用）：

```bash
RUN_AGENT_INTEGRATION=1 \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_openai_agent_run.py
```

普通RAG v1的闭卷数据流、面试题、答题要点和1/3/7天复习计划见
`docs/RAG_INTERVIEW_REVIEW.zh-CN.md`。
