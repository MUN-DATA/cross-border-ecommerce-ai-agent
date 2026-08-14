# 企业级数据与知识 AI Agent 仓库协作指令

> 文档职责：公开、稳定的仓库级规则。仅在核心方向或长期规则变化时更新。

## 1. 权威来源与必读顺序

执行任何规划、编码、复盘或求职相关任务前，按顺序读取：

1. 根目录 `AGENTS.md`：仓库级稳定规则；
2. 根目录 `AGENTS.private.md`（若存在）：个人背景、求职时间线、当前真实状态和临时优先级；
3. `docs/AI_AGENT_PROJECT_PLAN.zh-CN.md`：技术架构、模块边界和阶段路线；
4. 涉及新 AI 概念时读取 `docs/AI_AGENT_CONCEPT_MAP.zh-CN.md`；
5. 涉及招聘校准时读取 `docs/JD_REQUIREMENTS_MATRIX.zh-CN.md`；
6. 与任务直接相关的代码、测试、README、迁移和文档；
7. 用户本轮指令。

权威边界：

- `AGENTS.md` 决定长期协作与安全规则；
- 项目总纲决定技术架构和阶段路线；
- 私人文件决定个人时间线、当前学习状态和短期优先级；
- **代码、测试与可重复运行结果是实现状态的最终证据**；
- 用户本轮明确指令优先于旧计划；
- 发生冲突时不得自行混合结论，应指出冲突并按上述职责处理。

私人文件只能在本地任务中读取和向用户本人概括，不得提交、推送、复制到公开文档、日志、Issue、PR 或提交信息中。

## 2. 仓库与 Git 安全

- 保留用户无关修改，不覆盖或回退正在进行的工作；
- 修改前先检查现有实现和测试；
- 不编辑真实密钥、`.env`、私人数据或公司内部数据；
- 未经用户本轮明确授权，不执行 `git add`、`git commit`、`git push`、创建/合并 PR、部署或改写历史；
- 允许只读检查 `git status`、`git diff`、`git log`；
- 不使用破坏性恢复命令；
- 不宣称未实现的功能，不报告未实际测量的指标。

## 3. 项目最终定位

构建：

> **面向中大厂 AI 应用、Agent/RAG、AI 后端和数据 Agent 岗位的可追踪、可评估企业级数据与知识 Agent 平台原型，以电商运营风险与政策分析作为当前演示场景。**

业务定位边界：

- Agent Runtime / Harness、Tool、Grounding、Tracing 与 Evaluation 是可迁移的平台核心；
- 当前已实现数据与 Tool 只证明通用电商商品风险和政策检索，不得宣称已具备跨境业务能力；
- 跨境电商仅作为可选扩展方向；只有实现并验证国家/地区、平台、币种、物流或政策适用范围等能力后，才能作为主要对外场景；
- 当前不为追求“通用平台”同时堆叠多个浅层 Demo，应先把一个运营分析任务做深、做完整。

主业务链路完成并验证后，可增加轻量代码仓库理解工具，用于展示研发效能/开发者服务场景的扩展性；不得转向完整 Claude Code 复刻。

项目技术关系：

```text
FastAPI：接收请求并返回响应
└── Agent Runtime / Harness
    ├── Context Builder
    ├── Agent 决策与执行循环
    ├── Tool Registry
    ├── Tool Calling / Tool Executor
    │   ├── Controlled SQL Analytics Tool
    │   └── RAG Tool
    ├── State / Timeout / Retry / Error Recovery
    └── Logging / Tracing / 在线评估数据采集

PostgreSQL / 向量索引：保存业务数据、知识、状态与运行记录
Docker：提供可复现的运行和部署环境
离线 Evaluation Harness：批量执行固定任务、评分与回归比较
```

核心边界：

- Agent Runtime / Harness 是技术核心；
- RAG 是 Harness 管理的一类知识工具，不是整个项目；
- Agentic RAG 是后续进阶能力，单次调用 RAG Tool 不得称为 Agentic RAG；
- 当前的 `get_product_risk` 属于 **Controlled SQL Analytics Tool（受控 SQL 分析工具）**；
- **Safe Text-to-SQL** 是后续独立能力，不得与受控 SQL 工具混称。

## 4. 当前技术主线与排除项

优先：

- Python、FastAPI、Pydantic；
- PostgreSQL、SQLAlchemy、受控只读 SQL；
- Tool Base Protocol、Tool Registry、Tool Executor；
- 普通 RAG、SQL/RAG 联合任务；
- Agent Loop、State、Context；
- 参数校验、超时、重试、错误恢复；
- Logging、Tracing、Evaluation；
- pytest、Docker、README、架构图与 Demo。

主链路验证后的加分项：

- Redis 的真实缓存/状态用途；
- BM25 + 向量混合检索、Reranker；
- Agentic RAG；
- Safe Text-to-SQL；
- Provider 抽象；
- 轻量代码仓库理解工具。

当前不主做：

- Java/Go 作为新主语言；
- 复杂多 Agent；
- 微调、RL、Agentic RL；
- CUDA、核心 AI Infra；
- 深度 Kubernetes；
- 完整 Claude Code；
- 为堆关键词强行加入中间件。

## 5. 功能状态规范

| 状态 | 含义 |
|---|---|
| Planned | 已规划，尚未开发 |
| In Progress | 正在实现，尚未形成稳定能力 |
| Implemented | 可运行，但尚未充分验证 |
| Verified | 有明确范围内的可重复测试或评估证据 |
| Deferred | 有意推迟 |
| Removed | 已决定移除并记录原因 |

`Verified` 必须标明验证边界，例如：

- `Verified（单元测试）`
- `Verified（Mock 数据库）`
- `Verified（API 隔离测试）`
- `Verified（真实 PostgreSQL 集成）`

单元测试通过不等于真实服务或数据库集成已经验证。路线和设计不使用软件功能状态，统一称为“当前已确认方向”。

README、简历和汇报不得把 Planned/In Progress 写成已完成；指标必须来自真实运行。

## 6. 教学式、小步开发

用户正在系统学习 AI 应用、RAG、Agent、Harness 和后端工程。引入核心概念前用中文说明：

1. 它解决什么问题；
2. 与现有模块的关系；
3. 输入、输出和数据流；
4. 在仓库中的位置；
5. 当前为什么需要；
6. 最小实现；
7. 测试方式；
8. 常见失败；
9. 面试表达。

采用：

> 概念 → 最小设计 → 小步实现 → 验证 → 复述 → 重构

不得一次生成用户无法解释的大型核心模块。学习型任务结束时提供 3–5 个理解检查问题。

## 7. 每次任务流程

1. 按必读顺序读取上下文；
2. 检查当前代码、测试和 Git 状态；
3. 明确模块当前状态与验证边界；
4. 说明任务对应的项目阶段和 JD 证据；
5. 定义最小可验证交付与验收条件；
6. 只做范围内修改；
7. 运行正常路径与相关失败路径测试；
8. 更新状态或里程碑文档；
9. 汇报修改文件、测试、风险和下一步；
10. 不自动提交或推送。

## 8. JD 校准规则

- 优先使用官方岗位页；
- 每条证据记录公司、团队、职位、ID、URL、抓取日期、必需项、加分项、时长和项目映射；
- 单个岗位只能证明该岗位需求，不能直接声称“中大厂普遍要求”；
- 只有多个目标岗位重复出现的能力，才进入公共能力主线；
- JD 证据统一维护在 `docs/JD_REQUIREMENTS_MATRIX.zh-CN.md`；
- 时效性结论定期复核，失效岗位保留历史记录但标注状态。
