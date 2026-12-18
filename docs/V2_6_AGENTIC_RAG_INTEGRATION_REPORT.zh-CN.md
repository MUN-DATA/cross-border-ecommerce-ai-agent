# V2-6A Agentic RAG 应用接入报告

> 状态：Verified（单元测试 + API隔离 + Mock控制器到真实PostgreSQL集成）  
> 验证日期：2026-09-13  
> 基线提交：`0a4343773736151960433eb88a2cbca96aca3900`

## 1. 交付结论

V2-4D的有界政策检索控制器已通过显式可选模式接入实际
`POST /agent/runs → AgentRuntime → Tool Registry/Executor → Agent Step Trace`
链路。默认`standard`模式继续使用普通`search_policy`，只有请求明确指定
`policy_retrieval_mode=agentic`时才向决策Provider暴露
`search_policy_agentic`。

复合Tool内部仍遵守最多2次检索、1次语义改写和证据充分性判断；外层Executor不重试
整个控制器，避免重复模型判断和不可控调用放大。逐轮Query、检索状态、候选证据、判断、
改写/拒答和耗时随Tool结果进入已有Agent Step JSONB，不新增第二套Trace模型。

## 2. 契约与职责

- API请求：新增`policy_retrieval_mode=standard|agentic`，默认`standard`。
- Runtime：按模式裁剪可见政策Tool，并拒绝调用已注册但被当前模式隐藏的Tool。
- Agentic复合Tool：把一个Runtime Tool调用适配为一次有界控制器运行，并关闭外层整段重试。
- 检索控制器：负责内部检索轮次、一次改写、证据选择和拒答。
- Grounding：只允许引用Agentic结果`evidence`中实际观察到的Chunk ID。
- Trace：复用Run/Step/Attempt持久化，Agentic逐轮Trace存放于Step的`result`字段。

默认模式的系统指令和模型输入保持原有内容；仅Agentic模式追加专属说明和模式字段，避免
历史标准路径因新字段发生无意Prompt漂移。

## 3. 验收结果

默认全量回归：

```bash
conda run -n ecommerce-agent python -m pytest -q -p no:cacheprovider
```

结果：`316 passed, 8 skipped, 1 warning in 2.50s`。警告来自既有
Starlette TestClient弃用提示。

真实PostgreSQL持久化：

```bash
RUN_AGENT_PERSISTENCE_INTEGRATION=1 \
conda run -n ecommerce-agent python -m pytest -q -p no:cacheprovider \
tests/integration/test_agent_run_persistence.py
```

结果：`2 passed in 0.57s`。其中新增用例使用固定Mock控制器结果，经真实Runtime和
Repository写入Agentic Step的嵌套Trace，回读JSONB断言后清理测试Run。

同时通过：`python -m compileall -q app`与`git diff --check`。

覆盖场景包括：正常回答、两轮/一次改写预算耗尽后拒答、错误拒答措辞、虚构引用、依赖
失败、外层重复关闭、模式越权、分析日期不一致、等待超时、API响应、Repository序列化及
真实PostgreSQL写入回读。

## 4. 已知边界

- 本轮没有调用真实或付费模型；V2-4D历史24/24评估不能冒充新增应用链路的真实模型复验。
- PostgreSQL集成使用固定Mock控制器结果，只验证持久化链路，不验证模型判断质量。
- Executor超时仅停止等待，不能硬取消已进入底层线程、网络请求或数据库驱动的工作。
- 现有Agent Trace仍会保存请求参数与结果，尚未实现统一脱敏、Token/成本、保留策略和
  历史查询API；当前测试数据均为合成数据。
- 默认路径未改为Agentic；这项能力是显式实验/演示模式，不代表生产级Agentic RAG。

## 5. 可用于简历的候选表述

以下表述与当前证据一致：

1. 将有界Agentic RAG以显式可选模式接入FastAPI、Agent Runtime、Tool Executor与
   持久化Trace链路，保留普通RAG默认路径并通过模式级Tool白名单阻止越权调用。
2. 设计检索控制器与Runtime的分层预算：内部限制2次检索和1次语义改写，外层关闭整段
   重试，避免重复模型调用，同时记录逐轮检索、判断、拒答与失败Trace。
3. 使用确定性故障用例和真实PostgreSQL验证正常回答、无依据拒答、非法引用、依赖失败、
   等待超时及嵌套JSONB Trace持久化；默认回归`316 passed`。

不能写成“生产级”“真实业务准确率提升”“exactly-once”或“底层执行可取消”。

## 6. 投递收口补充验证

在上述Mock与持久化边界之后，经明确付费授权，以冻结的12条新留出集完成第一次真实
模型运行：12/12，16次调用、24,463 Token；另以开发型问题完成Agentic可选应用模式
真实冒烟。运行后没有依据留出结果修改实现。该补充证明固定配置下链路可运行，不代表
生产质量或重复稳定性。
