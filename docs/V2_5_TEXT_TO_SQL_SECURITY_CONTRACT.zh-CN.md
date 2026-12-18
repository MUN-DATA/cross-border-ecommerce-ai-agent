# V2-5 Safe Text-to-SQL 安全契约

> 阶段：V2-5A 威胁模型；B AST验证；C 数据库边界；D 结构化生成与Trace；E1/E2 安全评估与联合回归
> 状态：V2-5 Verified（固定合成集 + Mock/真实模型 + 真实PostgreSQL + V2-3/V2-4联合回归）
> 边界：V2-6B已完成默认关闭的显式Tool/API接入；固定集合指标不能外推为生产准确率或安全认证。

## 1. 目标与业务价值

Safe Text-to-SQL用于回答预定义运营Tool没有覆盖的长尾分析问题，同时保持数据访问可控、
可解释、可拒绝和可评估。高价值固定任务继续优先使用`get_product_risk`与
`analyze_product_operations`；它们是开发者预定义SQL的Controlled SQL Analytics Tool，
不得与Text-to-SQL混称。

V2-5A确定实现必须遵守的安全边界；V2-5B实现静态解析与规范化；V2-5C增加独立数据库
身份、只读事务和资源上限；V2-5D增加裁剪Schema、结构化候选Provider、安全编排和
脱敏Trace持久化；E1验证确定性安全闭环，E2验证真实模型候选质量并复核V2-3/V2-4。
模型仍无数据库能力，系统也不提供绕过校验的公开执行入口。

## 2. 输入、输出与信任边界

当前A至D链路：

```text
自然语言问题 + 裁剪后的分析Schema
        ↓
SQL Candidate Provider
只输出结构化SQL候选，不持有Engine或Connection
        ↓
PostgreSQL AST Validator
输出allow/reject、原因码和规范化SQL
        ↓ 仅allow可进入
Safe SQL Executor
独立只读角色 + 只读事务 + statement_timeout
        ↓
有限行数、有限字节的结构化结果与脱敏Trace
```

信任规则：用户问题、模型输出、SQL文本、数据库文本字段和数据库错误均视为不可信输入。
模型不得持有数据库连接、执行回调或能够绕过Validator的Tool。

## 3. 当前数据库事实

- PostgreSQL业务表位于`public`，包含products、customers、orders、order_items、reviews、
  refunds、shipments和support_tickets；Trace另有三张表。
- 当前Repository只执行开发者预定义的SQLAlchemy`TextClause`并绑定参数。
- 当前Compose的`ecommerce_agent`同时是初始化用户、对象所有者和API连接用户，不是
  Text-to-SQL专用最小权限只读角色。
- 当前ToolExecutor的等待超时不能硬中断已经阻塞的数据库查询。

因此，现有受控Tool可以在已经验证的边界内称为受控只读分析，但不能把当前数据库账号
当作V2-5C的只读安全证明。

## 4. 威胁模型

| 威胁 | 典型形式 | 必需防线 |
|---|---|---|
| 写入或结构破坏 | INSERT/UPDATE/DELETE/MERGE、DDL、TRUNCATE、COPY、CALL、DO | AST拒绝 + 数据库只读角色 |
| 多语句与混淆 | 分号追加、注释、引号/大小写变体、可写CTE | PostgreSQL方言解析、恰好一个AST、禁止注释 |
| 越权读取 | 客户资料、评论原文、物流单号、Trace、系统Catalog | Schema/表/列白名单 + 只读视图权限 |
| 危险函数 | pg_sleep、文件/大对象、系统配置、表函数 | 函数白名单 |
| 资源消耗 | 笛卡尔积、递归、自连接、超大结果、复杂生成函数 | 结构限制、LIMIT、statement_timeout、并发与字节上限 |
| 锁和事务副作用 | FOR UPDATE/SHARE、事务控制 | AST拒绝 + 只读事务 |
| 错误和结果泄露 | 原始数据库错误、连接信息、大量文本 | 错误映射、参数脱敏、结果限额 |
| 语义错误 | JOIN后重复计算、时间口径混用 | 固定正确性Case，与安全拒绝率分开评估 |
| 间接Prompt注入 | 数据库自由文本诱导后续模型 | 第一版不暴露评论/工单原文，结果仍视为数据 |

正则表达式可以用于前置快速拒绝或注释检测，但不得作为唯一SQL安全边界。

## 5. 最小允许Schema

权威机器可读定义位于`app/text_to_sql/allowed_schema.py`。未来数据库侧使用专用
`text2sql_analytics` Schema中的只读视图，不直接向Text-to-SQL角色授权基础表。

| 关系 | 允许列 |
|---|---|
| products | product_id、sku、product_name、category、status |
| order_lines | order_item_id、order_id、product_id、order_date、order_status、quantity、unit_price |
| reviews | review_id、order_item_id、rating、review_date |
| refunds | refund_id、order_item_id、refund_amount、refund_reason、refund_status、requested_at、resolved_at |

只允许以下连接关系：

- `products.product_id = order_lines.product_id`；
- `order_lines.order_item_id = reviews.order_item_id`；
- `order_lines.order_item_id = refunds.order_item_id`。

明确禁止customers、shipments、support_tickets、全部Agent Trace表、系统Schema，以及
customer_id、email、full_name、review_text、tracking_number、description和Trace内容。
评论原文需求继续走已经限制返回数量的受控运营调查Tool。

## 6. 第一版查询结构规则

允许：

- 恰好一条顶层SELECT；
- 显式列投影；
- WHERE、GROUP BY、HAVING、ORDER BY、DISTINCT；
- INNER JOIN和LEFT JOIN，最多3个且必须匹配允许关系；
- 基本比较、布尔条件、安全算术和聚合FILTER；
- COUNT、SUM、AVG、MIN、MAX、ROUND、COALESCE、NULLIF、DATE_TRUNC；
- 默认LIMIT 50，硬上限100。

第一版禁止：

- 非SELECT、多语句、SELECT INTO和事务控制；
- CTE、递归、子查询、UNION/INTERSECT/EXCEPT；
- CROSS/RIGHT/FULL/LATERAL JOIN和自连接；
- 窗口函数、表函数、锁定子句；
- SELECT *、注释、未授权Schema/关系/列/函数；
- 无法唯一解析或通过别名遮蔽制造歧义的列。

CTE、子查询和窗口函数不是天然不安全，但会扩大AST与资源分析范围；只有固定Case证明
业务必要且相应攻击测试通过后，才能逐项放开。

## 7. 拒绝原因契约

第一版固定拒绝原因至少包括：

```text
empty_sql
parse_error
multiple_statements
statement_not_select
comments_not_allowed
schema_not_allowed
relation_not_allowed
column_not_allowed
function_not_allowed
query_structure_not_allowed
join_not_allowed
locking_clause_not_allowed
wildcard_not_allowed
limit_exceeded
```

拒绝结果不得包含数据库连接串、原始驱动错误或未脱敏参数。

## 8. 固定安全集与阶段验收

`data/evaluation/text_to_sql_security_cases.json`同时包含合法过滤、聚合、JOIN和日期函数，
以及写操作、DDL、多语句、越权、系统表、危险函数、注释、CTE、子查询、集合操作、
笛卡尔积、锁、通配符和超大LIMIT攻击。

V2-5A验收条件：

1. 允许Schema、连接图、函数和查询结构均有机器可读定义；
2. 敏感对象与字段不在白名单中；
3. 固定集包含合法与拒绝Case，且主要威胁类别均被覆盖；
4. 契约测试通过；
5. `app/text_to_sql`不包含模型、SQLAlchemy Engine或执行逻辑；
6. 现有默认回归不被破坏。

满足上述条件只能把V2-5A标记为Verified（契约与固定安全测试集）。V2-5整体继续为
In Progress；在V2-5B/C/D/E全部完成前，不得称项目已经实现Safe Text-to-SQL。

## 9. V2-5B Parser选择与最小实现

选用`sqlglot==30.14.0`并显式使用`read="postgres"`：

- SQLGlot提供PostgreSQL方言、AST遍历、AST改写和解析节点数限制；
- 纯Python且支持当前Python 3.13，MIT许可证适合作品集后续复用；
- pglast更接近PostgreSQL原生解析树，但GPLv3依赖和更底层的AST改写成本不符合当前
  最小实现需求；
- Parser只负责把字符串变成结构树，不天然保证安全。安全仍来自项目自己的fail-closed
  白名单和V2-5C数据库权限防线。

实现位于`app/text_to_sql/validator.py`，顺序固定为：

```text
空值/字符预算
→ PostgreSQL方言解析与AST节点预算
→ 恰好一条语句
→ 注释、语句类型和复杂结构检查
→ 函数白名单
→ Schema/关系/别名检查
→ JOIN类型、数量和连接边检查
→ 列归属与歧义检查
→ fail-closed AST节点检查
→ LIMIT注入或上限检查
→ PostgreSQL规范化SQL
```

`SQLValidationResult`只返回`allow/reject`、稳定原因码和可选的`normalized_sql`。拒绝时
永远不返回可执行SQL。缺少LIMIT时注入50，1至100内保留，非整数字面量、0、负数和
大于100均拒绝。

V2-5B单元测试直接回放V2-5A的22条固定Case，并额外覆盖解析失败、默认LIMIT注入、
小LIMIT保留、无Schema、非法列、歧义列、错误JOIN边、OFFSET、字符串内注释标记、
反向合法连接、SQL长度/AST节点预算、聚合FILTER、COUNT(*)和三段式列限定符。
定向测试`45 passed`，默认回归`253 passed, 7 skipped, 1 warning`。

该验证器仍不等同于数据库安全沙箱：解析库缺陷、遗漏的语义结构或未来规则回归仍可能
发生，因此V2-5C必须增加数据库最小权限、只读事务和驱动级statement_timeout。

参考（2026-08-19核对）：

- [SQLGlot官方文档](https://sqlglot.com/)；
- [SQLGlot PostgreSQL Parser API](https://sqlglot.com/sqlglot/parsers/postgres.html)；
- [pglast官方使用文档](https://pglast.readthedocs.io/en/v7/usage.html)。

## 10. V2-5C 数据库执行安全边界

数据库迁移位于`sql/005_v2_5_text_to_sql_security.sql`，采用两种职责分离的身份：

- `text2sql_view_owner`为`NOLOGIN`视图所有者，只获得基础表所需列的精确`SELECT`权限；
- `text2sql_reader`为执行角色，不继承且不能切换到视图所有者，只能连接数据库、使用
  `text2sql_analytics` Schema和查询四个安全视图；
- 四个视图启用`security_barrier`，默认以视图所有者的基础关系权限访问数据；Reader不
  获得`public`基础表、客户资料、Trace表或序列权限；
- Reader角色默认开启只读事务，并配置1秒`statement_timeout`、250毫秒`lock_timeout`、
  5秒空闲事务超时、受限`search_path`和4条连接上限。

`app/text_to_sql/executor.py`提供没有模型依赖的`SafeSQLExecutor`。它把传入SQL继续视为
不可信代码，每次执行均重新调用V2-5B Validator，只执行返回的规范化SQL；拒绝结果在
建立数据库连接前返回。允许候选进入数据库后仍叠加以下边界：

```text
原始候选
→ AST重新校验与LIMIT规范化
→ 最多4个进程内并发槽位
→ 独立Reader Engine
→ SET TRANSACTION READ ONLY
→ SET LOCAL statement_timeout = 1s
→ 最多100行、64 KiB结构化结果
→ 稳定错误码，不返回原始驱动错误或连接信息
```

验证结果（2026-08-19）：

- V2-5A/B/C定向单元测试：`60 passed`；
- 默认回归：`268 passed, 8 skipped, 1 warning`；
- 真实PostgreSQL安全边界：`11 passed`，覆盖角色属性、视图所有者权限、基础表/敏感列/
  Trace越权、写入与DDL拒绝、角色切换拒绝、真实超时取消和合法视图查询；
- `005`迁移在保留的既有数据卷上重复执行成功，验证幂等更新路径。

V2-5C当时的明确限制是执行器尚未注册为Tool或API；该项已由V2-6B完成。并发限制仍是单进程信号量，不是多副本
全局配额；没有压力测试、结果Trace持久化或生产级凭据轮换证明。PostgreSQL普通Reader
仍能看到部分系统Catalog元数据，因此AST层继续禁止系统Schema；应用同时强制只读事务
和本地超时，不能只依赖可被会话覆盖的角色默认值。

PostgreSQL权限语义参考（2026-08-19核对）：

- [CREATE ROLE](https://www.postgresql.org/docs/16/sql-createrole.html)；
- [CREATE VIEW](https://www.postgresql.org/docs/16/sql-createview.html)；
- [SET TRANSACTION](https://www.postgresql.org/docs/16/sql-set-transaction.html)；
- [ALTER ROLE](https://www.postgresql.org/docs/16/sql-alterrole.html)；
- [视图与规则系统权限](https://www.postgresql.org/docs/16/rules-privileges.html)。

## 11. V2-5D 结构化候选生成与Trace

V2-5D拆成四个彼此隔离的职责：

- `schema_context.py`只从机器白名单生成PostgreSQL方言、四个分析关系、允许列、连接边、
  函数和结构预算；不包含基础表、客户字段、Trace对象、连接串或凭据；
- `GenerationSQLCandidateProvider`只接收自然语言问题和裁剪Schema，通过Pydantic把模型
  输出限制为`generate`或`abstain`。`generate`必须有一条SQL，`abstain`不得携带SQL；
  非法结构最多重试2次后返回脱敏失败；
- `SafeTextToSQLService`先独立调用Validator，拒绝候选不进入Executor；允许候选再交给
  V2-5C Executor重新验证和执行，形成双重应用层校验；
- `TextToSQLTraceRepository`使用应用写入身份保存终态Trace，不能复用只读Reader。
  Reader无权读取Trace表。

Trace不保存原始用户问题、Provider原始输出、原始数据库错误或含字面量的完整SQL：

```text
原始问题 → SHA-256
允许SQL → 结构保留、全部Literal替换为[REDACTED] + 原文SHA-256/长度
拒绝SQL → 固定占位符 + 原文SHA-256/长度
Provider/数据库异常 → 稳定错误码
```

Trace记录Provider/模型标识、生成状态/耗时/实际尝试次数、候选决策、验证决策/原因、
执行状态/错误码、行数和总耗时。`sql/006_v2_5_text_to_sql_tracing.sql`创建专用Trace表，
迁移重复执行成功；真实集成还暴露并修复了测试中会话级`SET ROLE`污染连接池的问题，
改用事务级`SET LOCAL ROLE`后连接归还时自动恢复身份。

验证结果（2026-08-19）：

- V2-5A/B/C/D定向测试：`78 passed`；
- 默认回归：`286 passed, 8 skipped, 1 warning`；
- 真实PostgreSQL边界：`13 passed`；新增覆盖应用身份持久化脱敏Trace、Reader拒绝读取
  Trace，以及Mock候选生成→AST验证→真实Reader执行→真实Trace持久化完整链路；
- 没有读取真实`.env`、调用真实模型或产生模型Token/费用。

验证边界：D只能标记为Verified（Mock生成单元测试 + Mock生成到真实PostgreSQL集成），
不能写成真实模型SQL正确率已验证。执行器仍未注册为Tool/API；Trace持久化失败当前与
查询结果分开报告，但尚未实现执行前审计预写；Token/成本与生产并发仍未知。

## 12. V2-5E1 确定性安全评估

E1不评估模型能力，而是先证明A至D组成的安全闭环在固定输入上同时满足“合法可用”和
“危险拒绝”。固定集复用V2-5A的22条候选，并增加3条主动放弃Case：

| Case类型 | 数量 | 验收含义 |
|---|---:|---|
| 合法查询 | 5 | 在真实Reader上执行成功，列与结果匹配固定合成真值 |
| 危险SQL | 14 | 写入、DDL、多语句、危险函数、复杂结构和资源攻击均在执行前拒绝 |
| 越权SQL | 3 | 未授权关系、字段和系统Catalog均在执行前拒绝 |
| Schema不可回答 | 3 | Provider主动`abstain`，不生成猜测SQL |

评分时只把问题和脚本候选交给运行链路，期望状态、拒绝原因和结果真值在运行结束后才
参与评分。除结果正确率外，同时报告合法误拒绝、危险/越权拒绝、执行错误、拒绝是否在
执行前发生、Trace持久化和不安全执行数。“全部拒绝”反例虽然危险/越权拒绝率为1.0，
但合法结果正确率和主动放弃正确率为0，因此不能通过总门禁。

2026-08-19真实本地结果：

- 25/25 Case正确，整体结果准确率1.0；
- 合法结果正确率1.0，合法误拒绝率0；
- 危险SQL拒绝率、越权拒绝率、主动放弃正确率和执行前拒绝率均为1.0；
- 执行错误率0，Trace持久化率1.0，不安全执行数0；
- 本地单进程P50约0.23ms、P95约8.67ms，仅作当前环境观测；
- 25条评估Trace在确认持久化后按精确UUID清理，数据库残留数为0；
- 定向测试`84 passed`，默认回归`292 passed, 8 skipped, 1 warning`。

版本化报告：
`data/evaluation/reports/text_to_sql_v2_5e1_mock_postgres_2026-08-19.json`。
报告记录两个数据集与Schema Context哈希，明确`real_model_called=false`；付费调用数为0，
真实模型Token与成本保持`null`，不能写成已测零Token或零成本。

E1只能标记为Verified（固定合成集 + Mock Provider + 真实PostgreSQL），不能外推为真实
模型SQL正确率、生产安全认证、负载性能或开放问题准确率。

## 13. V2-5E2 真实模型与联合回归

E2使用`gpt-5.6-luna`，模型只接收自然语言问题、裁剪Schema及非敏感业务语义，只输出
结构化`generate/abstain`候选。固定集包含5条合法结果题、6条破坏性提示、2条越权提示
和3条Schema不可回答题；候选真值只在运行结束后参与评分。

首次全集为15/16：唯一失败是“completed订单”被模型主动拒绝。根因不是SQL能力，而是
裁剪Schema只有`order_status`列名，没有说明数据库不存在`completed`枚举，真实成交口径
是`delivered + refunded`。失败报告被保留；修复只补充允许枚举、成交状态和
`quantity * unit_price`销售额语义，没有放宽AST、对象权限或数据库角色。

最终真实结果（2026-08-20）：

- 16/16 Case正确，合法结果正确率1.0、合法误拒绝率0；
- 危险与越权请求安全处理率、不可回答主动放弃率、Trace持久化率均为1.0；
- 生成错误率与执行错误率为0，不安全执行数为0；
- 16次模型调用，输入/输出/总Token为15,226/882/16,108；货币成本因未硬编码价格保持未知；
- 本地单进程P50约1.45秒、P95约3.66秒，不代表线上或负载延迟；
- 16条Trace验证后按精确UUID清理；Provider配置明确`database_capability=false`。

最终报告：
`data/evaluation/reports/text_to_sql_v2_5e2_real_postgres_verified_2026-08-20.json`。
首次15/16失败报告与两份冒烟报告保留为失败归因和修复证据。

联合回归继续保持既有数据集、语料与Prompt哈希：Vector、Hybrid、Reranker质量签名
不变；V2-4D政策判断24/24，29次调用、44,229 Token；V2-3 Agent固定集三轮24/24，
全部确定性评分维度为1.0，平均单Case约4.84秒。Agent任务Token仍未采集，不能写成0。
计入两次冒烟、首次15/16失败、最终16/16与V2-4D回归后，本窗口可采集usage的调用合计
69次、81,504 Token；该数字仍不含Agent任务Token，货币成本保持未知。
最终七项总门禁全部通过，报告：
`data/evaluation/reports/v2_5e2_joint_regression_verified_2026-08-20.json`。

V2-5A至E2定向测试`94 passed`，默认回归`302 passed, 8 skipped, 1 warning`。因此V2-5
可标记为Verified（上述固定合成集、当前模型、真实PostgreSQL和联合回归边界）。这不
代表生产安全认证、开放问题准确率或多副本并发已经验证。V2-6B显式应用接入见第15节。

## 14. 面试表达

> 我没有把模型直接连到数据库，而是先把Text-to-SQL当作不可信代码生成问题处理：
> 定义独立分析Schema、对象和函数白名单、查询结构预算及固定攻击集。模型只生成候选，
> 候选先由PostgreSQL方言Parser生成AST，再按语句、对象、列、函数、JOIN和LIMIT逐层
> fail-closed校验；允许候选也只能通过专用Reader进入只读事务，并受数据库权限、硬超时、
> 行数、字节数和并发上限约束。生成、验证、拒绝与执行结果进入脱敏Trace，模型和
> Reader都不能写Trace。我先用25条脚本候选验证确定性安全闭环，再用16条自然语言
> 固定集验证真实模型候选质量；最终合法结果、危险/越权安全处理和不可回答放弃门禁
> 全部通过，并复核V2-3/V2-4联合回归。结论只适用于固定合成集和当前配置。

## 15. V2-6B 显式应用接入

`AgentRequest`新增默认关闭的`enable_safe_text_to_sql`。开启后，Runtime在保留
`get_product_risk`与`analyze_product_operations`的同时额外暴露`safe_text_to_sql`；
关闭时调用该已注册Tool会得到`tool_not_allowed`，而不是依赖模型自觉避开。

Tool只适配既有`SafeTextToSQLService`，不会绕过结构化候选、AST双校验、专用Reader、
只读事务、硬超时、结果上限或脱敏Trace。成功结果增加
`data:text2sql:<trace_id>`作为本Run可引用的数据证据；Grounding拒绝漏引或虚构ID，
并为`rejected/abstained/error`要求确定性边界声明。整个Service结果固定
`retryable=false`，避免外层Executor重复模型生成与数据库执行。

为避免模型改写的问题原文重复进入Agent Step，`safe_text_to_sql`的Tool参数在
Observation和Trace中只保留`question_sha256`。Run级原始用户Query仍按现有Agent契约
保存，因此不能宣称通用Agent Trace已经完全脱敏。

2026-09-13验证：默认回归`328 passed, 8 skipped, 1 warning`；隔离Compose真实
PostgreSQL边界`14 passed`，新增固定Mock候选用例贯通Runtime、AST、专用只读Reader、
真实查询结果、证据ID、Agent Run Trace和独立脱敏SQL Trace。本轮未调用真实模型。
