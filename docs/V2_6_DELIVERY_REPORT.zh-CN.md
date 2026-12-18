# V2-6 集成与交付验证报告

> 日期：2026-09-13  
> 基线 HEAD：`0a4343773736151960433eb88a2cbca96aca3900`  
> 验证范围：本地集成、独立留出评估与检索性能实验

## 1. 已完成交付

- V2-6A：Agentic Policy RAG 以显式可选复合 Tool 接入 API → Runtime → Tool → Trace，
  默认普通 RAG 不变；单元、API 隔离和 Mock 控制器到真实 PostgreSQL 持久化通过。
- V2-6B：Safe Text-to-SQL 以默认关闭的显式 Tool 接入同一链路，保留受控 SQL Tool；
  AST、专用只读权限、资源限制、结果证据、参数哈希和双 Trace 已验证。
- V2-6C：建立两套各12条的独立留出集和不可变哈希清单；冻结后首次真实模型运行均为
  12/12，并保存调用数、Token、延迟和全部Case结果。
- V2-6D：完成 Reranker 候选数单变量实验，并依据固定开发集三轮结果把共享默认值从
  10 调整为 6。
- V2-6E：补齐 Docker/API 冒烟、README、项目状态和 Demo Runbook。

## 2. 验收标准

最终验收需要同时满足：默认测试无回归；V2-6 定向契约测试通过；Compose 当前镜像可
构建并健康；Tool 发现包含 5 个 Tool；非法模式和多余字段在模型调用前返回 422；数据库
安全边界测试保持通过；真实模型运行采用显式付费开关。

2026-09-13实测结果：默认测试`332 passed, 9 skipped, 1 warning`；当前源码镜像构建
成功，API与数据库均healthy，Tool发现返回5项，两类非法请求均返回422；镜像内真实
PostgreSQL安全、Mock生成执行和Agent/SQL Trace持久化定向测试`14 passed, 1 skipped`。
验证结束后已执行`docker compose down`并保留数据卷。

随后完成真实模型评估：Agentic Policy RAG留出12/12（16次调用、
24,463 Token），Safe Text-to-SQL留出12/12（13次调用、13,237 Token），两个可选
应用模式真实冒烟`2 passed`。应用冒烟入口尚未采集Provider Token，因此不虚构其精确
用量。

## 3. 工程成果

- 设计并实现可追踪 Agent Runtime，将受控 SQL、普通/有界 Agentic RAG 与默认关闭的
  Safe Text-to-SQL 统一接入 Tool/Trace 链路，覆盖模式隔离、引用闭包、有限预算、错误
  映射和 PostgreSQL 三层持久化。
- 为 Safe Text-to-SQL 建立“模型候选 + PostgreSQL AST 白名单 + 专用只读角色 + 事务/
  行数/时限约束 + 脱敏 Trace”纵深防线，并在固定合成集和真实 PostgreSQL 边界验证危险
  语句、越权对象、超时与合法查询。
- 在固定 24 题质量门槛下，将 Cross-Encoder 重排候选从 10 减至 6；三轮本地单进程实验
  的热运行中位 P95 从 437.35ms 降至 263.19ms（约 39.8%），Recall@3/5、MRR 与
  nDCG@5 不下降。

两套独立留出集均为12/12，均在固定合成集、单次运行的范围内验证。

## 4. 核心设计决策

Runtime 负责跨 Tool 的步骤预算、可见 Tool、外层超时/重试、Grounding 和持久化；
Agentic RAG 控制器只负责一次复合 Tool 内的检索—判断—至多一次改写。Safe Text-to-SQL
中模型没有数据库权限，只能给出候选；AST 校验和数据库只读权限分别阻止语义越界与执行
越权。性能优化只改一个变量，并同时守住质量门槛，避免把“更快”建立在召回退化上。
