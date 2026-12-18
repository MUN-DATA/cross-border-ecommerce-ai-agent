# V2-6 投递演示 Runbook

> 目标：在 6–8 分钟内展示统一 Runtime 下的受控分析、普通/Agentic RAG、Safe
> Text-to-SQL、安全边界和 Trace。数据均为合成数据。

## 1. 演示前检查

```bash
docker compose up --build -d
docker compose ps
curl -s http://localhost:8000/health
curl -s http://localhost:8000/health/database
curl -s http://localhost:8000/tools
```

预期：API 与数据库健康；Tool 列表包含预定义 SQL、普通政策检索、运营调查，以及新增
的 `search_policy_agentic` 和 `safe_text_to_sql`。后两个能力受请求模式控制，不能由
默认请求任意调用。

## 2. 推荐讲解顺序

1. **平台边界（40 秒）**：FastAPI 只接收请求；Runtime 管理步骤、预算、重试、
   Grounding 和 Trace；RAG/SQL 都是受控 Tool。强调当前是合成电商场景，不宣称生产或
   跨境业务能力。
2. **默认链路（90 秒）**：用一个商品运营问题展示受控 SQL 与普通政策检索，指出稳定
   数据/政策证据 ID 和固定回答结构。
3. **Agentic RAG（90 秒）**：显式传入 `policy_retrieval_mode=agentic`，展示最多两次
   检索、一次改写、证据选择或拒答的嵌套 Trace；解释外层不重试整个复合 Tool，避免
   嵌套重放导致成本失控。
4. **Safe Text-to-SQL（90 秒）**：显式传入 `enable_safe_text_to_sql=true`，展示模型只
   产生候选、AST 白名单二次校验、专用只读 Reader、资源限制和脱敏 SQL Trace。说明
   它处理长尾问题，但不替代预定义 SQL Tool。
5. **失败路径（60 秒）**：展示危险 SQL/隐藏列被执行前拒绝、无依据政策问题拒答、模式
   隐藏 Tool 被 Runtime 拒绝，以及参数只保留 SHA-256 的 Trace。
6. **评估证据（60 秒）**：展示历史固定集、V2-6 独立留出集冻结清单、两套首次运行
   报告，以及候选缩减的三轮性能实验。明确区分开发集、回归集和独立留出集。

## 3. 真实模型演示门槛

有效的 `/agent/runs` 请求会调用外部模型。只有在用户明确授权具体方案后执行；演示前先
确认模型、最多调用数、Token 预算和费用硬上限。建议一次演示只准备三条固定请求：默认
联合任务、Agentic RAG、Safe Text-to-SQL，并保存脱敏响应作为网络异常时的备用证据。

未经授权时，只演示健康检查、Tool 发现、请求 Schema/422 边界、离线测试与已有版本化
报告，不发送有效 Agent 请求。

## 4. 收尾

```bash
docker compose down
```

保留数据卷便于下次复现，不执行 `down -v`。演示中不得展示 `.env`、API Key、完整原始
用户输入或未脱敏 SQL。
