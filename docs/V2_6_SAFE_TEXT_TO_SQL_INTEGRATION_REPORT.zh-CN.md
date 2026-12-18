# V2-6B Safe Text-to-SQL 应用接入报告

> 状态：Verified（单元测试 + API隔离 + Mock候选/真实PostgreSQL）  
> 验证日期：2026-09-13  
> 基线提交：`0a4343773736151960433eb88a2cbca96aca3900`

## 1. 交付结论

V2-5 Safe Text-to-SQL已作为默认关闭的`safe_text_to_sql`复合Tool接入
`POST /agent/runs → AgentRuntime → ToolExecutor → SafeTextToSQLService`。请求只有显式
设置`enable_safe_text_to_sql=true`时才会向决策Provider暴露该Tool。原有预定义受控SQL
Tool始终保留并优先，不被长尾生成式查询替换。

## 2. 安全与数据流

```text
自然语言问题
→ 结构化候选生成（模型无数据库能力）
→ PostgreSQL AST白名单校验
→ 专用只读Reader、只读事务与statement_timeout
→ 行数/字节/并发上限
→ 稳定结果证据ID + 脱敏SQL Trace + Agent Step Trace
```

- Tool没有新增原始SQL执行入口，Service和Executor的两次AST校验都保留。
- 成功结果生成`data:text2sql:<trace_id>`；最终回答必须引用本Run实际返回的ID。
- `rejected`、`abstained`和`error`分别要求固定边界声明，禁止模型从失败尝试中推断答案。
- 外层Executor不重试整个Service，避免重复候选生成、查询执行和Trace写入。
- Tool问题参数在Agent Observation/Step中只保存SHA-256；独立SQL Trace继续保持问题哈希、
  SQL字面量脱敏和稳定错误码。

## 3. 验收证据

默认回归：`328 passed, 8 skipped, 1 warning in 2.09s`。

隔离Compose真实PostgreSQL：

```bash
docker compose run --rm \
  -e RUN_POSTGRES_INTEGRATION=1 \
  -v "$PWD/app:/app/app:ro" \
  -v "$PWD/tests:/app/tests:ro" \
  api python -m pytest -q -p no:cacheprovider \
  tests/integration/test_text_to_sql_database_boundary.py
```

结果：`14 passed in 1.93s`。新增用例使用固定Mock候选生成器，实际经过Runtime、双重AST
校验、专用Reader、真实PostgreSQL查询、证据约束及Agent/SQL两套持久化Trace。

覆盖显式开关、默认拒绝、预定义Tool保留、成功引用、漏引拒绝、三类失败声明、配置缺失、
外层不重试、API响应、参数哈希、只读权限、真实超时和双Trace写入回读。

## 4. 未完成边界

- 本轮没有调用付费或真实模型；历史V2-5E2的16/16结果不能冒充新增应用链路复验。
- 通用Agent Run仍保存原始用户Query；只有Text-to-SQL Tool参数与独立SQL Trace完成脱敏。
- 单进程并发门禁不是多副本全局配额，未做负载测试。
- 不能宣称生产安全认证、开放问题准确率、exactly-once或全链路硬取消。

## 5. 简历候选表述

1. 将Safe Text-to-SQL以默认关闭的显式Tool接入统一Agent Runtime，保留预定义SQL Tool
   优先级，并通过运行时白名单阻止未授权调用。
2. 贯通结构化候选、PostgreSQL AST双校验、专用只读角色、事务/超时/结果资源限制与
   双层持久化Trace，模型始终不持有数据库连接。
3. 为动态查询结果生成Run级证据ID并执行最终回答Grounding；通过328项默认回归和14项
   隔离PostgreSQL测试覆盖危险SQL拒绝、主动放弃、依赖失败、参数哈希及真实只读执行。

## 6. 投递收口补充验证

经明确付费授权，冻结的12条新留出集第一次真实运行12/12：合法结果准确率、危险/越权
安全处理率、不可回答放弃率和Trace持久化率均为1.0，不安全执行数为0；13次模型调用、
13,237 Token。另以开发型问题完成可选应用模式真实冒烟，实际到达只读Reader和Agent/SQL
双Trace。运行后没有依据留出结果修改实现；该结果不能外推为开放问题或生产安全认证。
