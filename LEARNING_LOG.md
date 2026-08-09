# 学习与开发记录

## Day 1：开发环境与后端入口

### 已完成

- 创建并激活 `ecommerce-agent` Conda 环境；
- 配置 Cursor 使用正确的 Python 解释器；
- 使用 FastAPI 和 Uvicorn 启动本地服务；
- 实现 `/`、`/health` 和 `/reviews/analyze`；
- 使用 Pydantic校验请求和响应；
- 初始化 PostgreSQL，并创建 `agent_bi` 数据库。

### 核心理解

- Conda用于隔离项目的Python版本和第三方依赖；
- Uvicorn是运行中的Web服务器，负责监听端口和传递HTTP消息；
- FastAPI根据HTTP方法和路径匹配路由，并组织请求处理流程；
- Pydantic负责具体的数据转换和字段校验；
- 当前评论接口是规则基线，不是真正的AI分析。

## Day 2：关系型数据库与业务查询

### 已完成

- 创建8张业务表：商品、客户、订单、订单明细、评论、退款、物流和客服工单；
- 设置主键、外键、数据约束和常用索引；
- 导入一套具有明确业务信号的模拟数据；
- 使用`JOIN`连接客户、订单、订单明细和商品；
- 使用`GROUP BY`、`SUM`和`COUNT`进行聚合；
- 使用CTE分别统计销量、评论和退款指标；
- 完成第一版商品经营风险查询。

### 核心理解

- 主键唯一标识本表中的一条记录；
- 外键引用另一张表的主键或唯一字段，用于建立关系；
- `orders.customer_id`引用`customers.customer_id`；
- `JOIN ... ON ...`按照连接条件匹配记录，不会修改原表；
- `ORDER BY`只改变查询结果的显示顺序，不会重新编号；
- `GROUP BY`先按照指定维度分组，再对每组执行聚合计算；
- CTE是当前查询中的临时命名结果，不是永久数据表。

### 项目中的业务结论

- 模拟数据中，`SKU-002`便携榨汁杯同时存在差评、质量问题、物流延迟和退款；
- `SKU-004`智能体脂秤存在测量不稳定和退款；
- 这些数据只用于验证分析流程，不能声称来自真实企业。

### 仍需继续强化

- 独立书写多表`JOIN`；
- 区分`INNER JOIN`与`LEFT JOIN`；
- 理解索引和查询性能；
- 理解事务、回滚和数据库连接；
- 能够不看代码解释风险汇总查询的数据流。

### 下一步

- 使用SQLAlchemy连接FastAPI与PostgreSQL；
- 实现数据库健康检查；
- 将商品风险查询封装为API；
- 为正常请求、商品不存在和数据库异常编写测试。

## Day 3：API连接数据库与自动化测试

### 今日主目标

让FastAPI不再只返回写死的数据，而是通过独立的数据访问层读取PostgreSQL，
并使用自动化测试验证正常路径和数据库故障路径。

### 已完成

- 使用SQLAlchemy创建数据库连接引擎；
- 使用psycopg作为SQLAlchemy与PostgreSQL之间的数据库驱动；
- 实现`/health/database`数据库健康检查接口；
- 实现`/products`商品查询接口；
- 将商品SQL从API路由中移到`app/repositories/products.py`；
- 使用`.env`保存本地数据库连接配置，并提供安全的`.env.example`模板；
- 使用pytest和FastAPI TestClient编写5个API测试；
- 测试正常响应以及数据库异常时的503响应；
- 生成`requirements.txt`记录项目依赖版本。

### 核心理解

- FastAPI路由负责接收请求、调用业务组件并组织HTTP响应；
- Repository（数据访问层）集中保存数据库查询逻辑，避免路由直接堆放SQL；
- SQLAlchemy提供统一的Python数据库操作接口和连接管理；
- psycopg负责把SQLAlchemy的数据库操作真正传递给PostgreSQL；
- `.env`保存本机配置和敏感信息，不应提交到Git；
- `.env.example`只展示配置格式，可以提交给其他开发者参考；
- 自动化测试可以重复验证接口行为，不必每次都在Swagger中手动点击；
- 数据库不可用属于服务暂时不可用，接口返回503，而不是伪装成正常结果。

### 自动化测试结果

- 5项测试全部通过；
- 覆盖`/health`正常响应；
- 覆盖数据库健康检查成功和失败；
- 覆盖商品列表成功和数据库异常；
- 测试使用替代函数模拟数据库结果，不依赖真实数据库持续运行。

### 尚未完成

- 将Day 2商品风险汇总查询封装为正式API；
- 为商品不存在等业务情况设计404响应；
- 编写直接验证Repository与测试数据库交互的集成测试；
- 增加统一配置类、日志和更清晰的项目分层。

### 下一步

- 定义商品风险响应模型；
- 将`002_product_risk_summary.sql`迁移到数据访问层；
- 实现`GET /products/{product_id}/risk`；
- 测试正常结果、商品不存在和数据库异常三条路径。

## Day 4：商品经营风险查询API

### 今日主目标

将Day 2的商品销量、评论和退款聚合查询封装为参数化API，
为后续SQL分析工具提供一个可测试、可复用的业务查询能力。

### 已完成

- 新增`ProductRiskRecord`数据访问结果类型；
- 新增参数化商品风险查询`fetch_product_risk()`；
- 新增`ProductRiskResponse`响应模型；
- 实现`GET /products/{product_id}/risk`；
- 商品存在时返回销量、销售额、评论、低评分和退款指标；
- 商品不存在时返回404；
- 数据库异常时返回503；
- 非整数`product_id`由FastAPI自动校验并返回422；
- 增加4项测试，测试总数达到9项。

### 核心理解

- `{product_id}`是路径参数，FastAPI会将它转换为函数参数；
- `product_id: int`会触发类型校验，无法转换为整数时返回422；
- SQL中的`:product_id`是绑定参数，不应使用字符串拼接用户输入；
- `one_or_none()`表示查询最多返回一行，没有结果时返回`None`；
- 404表示目标商品不存在，503表示数据库依赖暂时不可用；
- CTE先分别聚合销量、评论和退款，再连接商品表，避免一对多表直接连接导致重复计数；
- API测试可以用monkeypatch分别模拟正常结果、空结果和数据库异常。

### 验收结果

- 9项自动化测试全部通过；
- 真实数据库查询`product_id=2`返回SKU-002的聚合指标；
- 查询`product_id=999`返回空结果，并由API转换成404；
- 非整数路径参数返回422；
- 数据库故障路径通过Mock验证为503。

### 当前限制

- 当前`refund_rate_percent`依据退款记录对应的订单明细数与销量计算；
- 退款表尚未保存明确的退款数量，后续需要确认退款率业务口径；
- 当前查询面向单个固定指标接口，还不是允许自然语言生成任意SQL的Text-to-SQL工具；
- 尚未编写连接独立测试数据库的Repository集成测试。

### 下一步

- 明确退款率、退款申请率与实际退款完成率的业务口径；
- 将风险查询进一步封装为受控SQL工具输入输出；
- 逐步建立统一Tool接口，但不提前搭建空的Agent框架。

## Day 5：第一个受控SQL工具

### 今日主目标

将商品风险查询从“只能被一个FastAPI路由调用的数据库函数”，升级为
API与未来Agent Runtime都能调用的结构化工具。

### 已完成

- 新增`ProductRiskToolInput`，要求`product_id`必须是大于0的整数；
- 新增`ProductRiskMetrics`，约束成功结果中的业务指标结构；
- 新增`ProductRiskToolResult`，统一表示成功、商品不存在和数据库故障；
- 新增`ProductRiskTool`，封装工具名称、描述、输入Schema、输出Schema和执行方法；
- 将`GET /products/{product_id}/risk`改为调用工具，而不是直接调用Repository；
- 将数据库异常转换为`database_unavailable`，并标记为可重试错误；
- 为工具增加成功、空结果、数据库异常和非法参数4类单元测试；
- 为API增加非正数路径参数测试，测试总数达到14项；
- 使用真实PostgreSQL数据验证`product_id=2`能够返回结构化成功结果。

### 当前调用链

```text
HTTP请求
→ FastAPI路由
→ ProductRiskToolInput参数校验
→ ProductRiskTool
→ Repository
→ SQLAlchemy
→ psycopg
→ PostgreSQL
→ ProductRiskToolResult
→ FastAPI转换为HTTP响应
```

未来Agent不需要经过HTTP路由，可以直接从Agent Runtime调用同一个工具：

```text
Agent Runtime
→ ProductRiskToolInput参数校验
→ ProductRiskTool
→ Repository
→ PostgreSQL
→ ProductRiskToolResult
→ Agent决定继续、重试或结束
```

### 核心理解

- Tool不是普通函数换一个名字，而是具有稳定名称、用途说明、输入格式、
  输出格式和错误约定的可调用能力；
- Repository只负责数据库访问，Tool负责把数据库结果转换成Agent能够理解的
  统一状态；
- `retryable=True`表示数据库暂时不可用时，未来Agent可以在有限策略内重试；
- 商品不存在属于正常业务结果，不应该伪装成数据库异常，也不应该重试；
- 受控SQL工具只执行开发者预先定义的只读查询，比允许模型生成并执行任意SQL更安全；
- FastAPI与未来Agent共用同一个工具，可避免两套业务逻辑逐渐不一致。

### 测试与排错

- 在`base`环境运行测试会因缺少FastAPI而失败；
- 使用项目环境运行：

```bash
conda run -n ecommerce-agent python -m pytest -q
```

- 验收结果：14项测试全部通过；
- 当前存在一个来自测试依赖的弃用警告，不影响测试通过，后续升级依赖时处理。

### 当前限制

- 目前只有一个具体工具，还没有Tool Registry；
- 工具仍是同步执行，尚未加入超时、有限重试和Trace；
- 当前数据库错误统一归类为`database_unavailable`，后续需要更细的错误分类；
- 当前SQL是固定模板，不是自然语言Text-to-SQL。

### 下一步

- 提炼所有工具都应遵守的统一协议；
- 实现最小Tool Registry并注册`get_product_risk`；
- 通过工具名称查找和调用工具；
- 测试重复注册、未知工具和参数校验失败等路径。

## Day 5（继续）：最小Tool Registry

### 本次增量目标

让系统不再依赖代码直接持有某一个具体工具，而是可以通过稳定名称发现并调用
已注册工具，为后续Agent动态选择工具建立统一入口。

### 已完成

- 新增泛型`BaseTool`，统一规定工具名称、描述、输入Schema、输出Schema和执行方法；
- 新增`invoke()`，负责把原始字典参数交给Pydantic校验并验证工具输出；
- 新增`ToolDefinition`，将工具说明和输入输出JSON Schema变成机器可读数据；
- 新增`ToolRegistry`，支持注册、查找、列出和按名称调用工具；
- 重复注册同名工具时抛出`ToolAlreadyRegisteredError`；
- 调用未知工具时抛出`ToolNotFoundError`；
- 让`ProductRiskTool`继承统一的`BaseTool`；
- 商品风险API现在通过Registry中的`get_product_risk`名称调用工具；
- 新增`GET /tools`，可以查看当前已注册工具及其Schema；
- 新增5项测试，测试总数达到19项；
- 使用真实PostgreSQL验证Registry能按名称调用商品风险工具。

### 当前调用链

```text
FastAPI或未来Agent Runtime
→ ToolRegistry.invoke("get_product_risk", 原始参数)
→ 根据名称找到ProductRiskTool
→ ProductRiskToolInput校验参数
→ ProductRiskTool.run()
→ Repository与PostgreSQL
→ ProductRiskToolResult校验输出
→ 返回调用方
```

### 为什么需要Registry

- 调用方只依赖稳定工具名称，不需要了解具体Python类存放在哪里；
- 所有工具通过统一入口完成输入和输出校验；
- 新增工具时主要是实现统一协议并注册，不需要在Agent核心代码中增加大量
  工具专用`if/else`；
- Agent可以读取工具名称、描述和JSON Schema，判断工具用途并生成合法参数；
- 重复名称和未知名称会明确失败，避免静默调用错误工具。

### 验收结果

- 19项自动化测试全部通过；
- `GET /tools`能够返回`get_product_risk`及其输入输出Schema；
- Registry通过名称调用真实数据库成功；
- 重复注册、未知工具和非法参数路径均有测试覆盖。

### 当前限制

- 目前Registry只有一个真实业务工具；
- 尚未加入工具调用超时、重试执行、Trace和权限等级；
- Agent Runtime尚未实现，当前工具选择仍由程序固定指定；
- 下一步应先增加第二个具有真实业务价值的工具，验证Registry的扩展能力。

## Day 6：真实PostgreSQL集成验证

### 今日主目标

证明商品风险工具不仅能在Mock数据下通过，还能通过Tool Registry连接真实
`agent_bi`数据库、执行受控只读SQL并返回结构化结果。

### 已完成

- 新增真实PostgreSQL集成测试目录与测试文件；
- 通过`RUN_POSTGRES_INTEGRATION=1`显式开启真实数据库测试；
- 验证Registry能够按名称调用`get_product_risk`；
- 验证真实商品`product_id=2`返回`success`和`SKU-002`；
- 验证不存在的商品返回`not_found`，且不会被误判为数据库故障；
- 保持默认测试不依赖PostgreSQL运行，集成测试默认跳过。
- 将商品风险工具输入配置为拒绝未声明字段；
- 验证额外`sql`参数会在调用Repository之前被Pydantic拒绝。

### 测试结果

默认测试：

```bash
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider
```

结果：

```text
20 passed, 1 skipped, 1 warning
```

真实PostgreSQL集成测试：

```bash
RUN_POSTGRES_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_postgres_product_risk.py
```

结果：

```text
2 passed
```

### 核心理解

- Mock测试会临时替换数据库访问函数，适合快速验证Tool自己的判断逻辑；
- 集成测试不替换Repository，会真实经过Registry、Tool、Repository、
  SQLAlchemy、psycopg和PostgreSQL；
- 默认跳过集成测试，避免数据库未启动时破坏快速单元测试反馈；
- 环境变量开关表示调用者明确知道本次测试需要外部数据库；
- 受控SQL工具只接受声明过的`product_id`，不会接收调用方提供的任意SQL；
- `extra="forbid"`能把拼错或多余的参数变成明确错误，而不是静默忽略；
- 当前验证边界是商品风险受控SQL工具的真实只读数据库链路，
  不等于FastAPI、Agent Loop或完整系统端到端验证。

### 下一步

- 梳理商品风险工具的输入、输出、安全边界和面试表达；
- 确认当前受控SQL工具阶段完成后，再进入普通RAG政策检索工具。

## Day 7：普通RAG第一步——政策文档与Chunk

### 本次增量目标

先把政策知识整理成稳定、可校验、可引用的Chunk，为后续Embedding和Top-K检索
提供输入。本步骤属于RAG的数据预处理，不代表普通RAG已经完整实现。

### 已完成

- 新增一份明确标注为合成数据的跨境电商售后政策示例；
- 使用`PolicyDocument`和`PolicySection`校验文档、章节与来源字段；
- 使用`PolicyChunk`定义未来检索器返回的最小证据单元；
- 采用“一节一块”的最小分块策略；
- 通过`document_id#section_id`生成稳定的`chunk_id`；
- 拒绝空章节内容和同一文档内重复的章节ID；
- 新增3项文档加载与分块测试。

### 当前数据流

```text
合成政策JSON
→ PolicyDocument输入校验
→ 按政策章节分块
→ PolicyChunk
→ 后续Embedding与检索索引
```

### 验收结果

新增测试：

```text
3 passed
```

默认全量测试：

```text
23 passed, 1 skipped, 1 warning
```

### 当前边界

- 当前只完成政策语料加载和确定性分块；
- 尚未生成Embedding；
- 尚未建立向量索引或执行Top-K检索；
- 尚未实现`search_policy` Tool；
- 尚未调用LLM生成答案，因此不能宣称完整普通RAG已经实现；
- 当前每个章节较短，所以采用“一节一块”；长文档需要增加长度上限和重叠策略。

### 下一步

- 接入一个真实Embedding实现，验证中文政策语义检索；
- 将Embedding配置与索引初始化集中到独立组装位置；
- 检索层稳定后再封装`search_policy` Tool。

### 第二个增量：可替换Embedding接口与内存向量索引

已完成：

- 新增`EmbeddingProvider`协议，检索层不绑定具体模型或外部API；
- 新增`InMemoryPolicyIndex`，在内存中保存Policy Chunk及其向量；
- 使用余弦相似度比较查询向量与政策Chunk向量；
- 支持`top_k`和`min_score`过滤；
- 检索结果返回完整Policy Chunk及相似度分数；
- 拒绝空查询、非法`top_k`、非法阈值、空向量、全零向量和维度不一致；
- 使用确定性假Embedding测试相关结果、无有效匹配和非法参数。

当前检索数据流：

```text
PolicyChunk
→ EmbeddingProvider
→ 内存向量索引

用户query
→ EmbeddingProvider
→ 查询向量
→ 与Chunk向量计算余弦相似度
→ min_score过滤
→ Top-K PolicySearchMatch
```

验证结果：

```text
新增向量检索测试：3 passed
默认全量测试：26 passed, 1 skipped, 1 warning
```

验证边界：

- 余弦相似度、排序、阈值和Top-K逻辑已在确定性假Embedding下验证；
- 当前假Embedding只为隔离测试提供预设向量，不理解中文语义；
- 尚未接入真实Embedding模型或服务；
- 尚未验证真实政策问题的检索质量；
- 当前不能报告Recall@K，也不能宣称普通RAG Tool已经完成。

## Day 8：真实中文Embedding与语义检索

### 本次增量目标

将上一阶段的假Embedding替换为可本地运行的真实中文Embedding模型，验证不同
措辞的用户问题能否把正确政策Chunk排在Top-1。

### 已完成

- 选择`BAAI/bge-small-zh-v1.5`作为第一版中文Embedding模型；
- 使用FastEmbed和ONNX Runtime在本地执行模型推理；
- 新增`FastEmbedProvider`，实现现有`EmbeddingProvider`协议；
- 将模型输出的NumPy向量转换为项目统一使用的`list[float]`；
- 拒绝空白Embedding输入；
- 新增2项Provider隔离单元测试；
- 新增显式开启的真实中文Embedding集成测试；
- 使用真实模型验证商品质量、物流延迟和无理由退货限制三个查询。

### 当前数据流

```text
Policy Chunk文本
→ FastEmbedProvider
→ bge-small-zh-v1.5
→ 512维Chunk向量
→ InMemoryPolicyIndex

用户中文query
→ 同一个Embedding模型
→ 512维query向量
→ 余弦相似度排序
→ Top-1 Policy Chunk
```

### 验收结果

默认隔离测试：

```text
28 passed, 2 skipped, 1 warning
```

真实中文Embedding集成测试：

```bash
RUN_EMBEDDING_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_policy_embedding_retrieval.py
```

结果：

```text
3 passed
```

三个固定问题分别将“商品质量问题”“物流延迟”和“不支持无理由退货的情况”
排在Top-1。

### 当前验证边界

- Verified（真实本地Embedding集成）：当前3个合成政策Chunk和3个固定中文查询；
- 当前证据只证明这三个查询的Top-1排序正确；
- 尚未建立包含正例、难负例和无答案问题的正式检索评估集；
- 尚未测量Recall@K或确定可靠的`min_score`；
- 当前索引只保存在内存，程序重启后需要重新生成；
- 尚未封装`search_policy` Tool，也未接入Tool Registry；
- 尚未调用LLM生成带引用答案，因此普通RAG完整链路仍未完成。

### 下一步

- 定义`search_policy` Tool的输入、输出和错误状态；
- 将真实Embedding Provider与政策索引放到独立组装位置；
- 通过Tool Registry调用政策检索；
- 测试成功、无有效证据、非法参数和Embedding故障。

## Day 9：最小`search_policy` Tool

### 本次增量目标

将已验证的政策向量检索封装成符合现有`BaseTool`协议的结构化工具，
使未来FastAPI和Agent Runtime都能通过稳定工具名称获取带引用的政策证据。

### 已完成

- 新增`PolicySearchToolInput`，校验和清理`query`，并限制`top_k`为1至10；
- 拒绝空白查询、非法`top_k`和未声明字段；
- 新增`PolicyEvidence`，保留Chunk正文、文档、章节、来源和相似度；
- 新增`PolicySearchToolResult`，区分`success`、`no_results`和`error`；
- 无证据属于不可重试业务结果；
- 检索层故障归一为`retrieval_unavailable`并标记可重试；
- 新增5项Tool隔离单元测试；
- 真实Embedding集成测试改为通过`ToolRegistry.invoke()`调用`search_policy`。

### 当前调用链

```text
ToolRegistry.invoke("search_policy", arguments)
→ PolicySearchToolInput校验
→ PolicySearchTool
→ PolicySearchBackend / InMemoryPolicyIndex
→ FastEmbedProvider
→ BGE中文模型
→ PolicySearchMatch
→ PolicySearchToolResult
```

### 验收结果

默认隔离测试：

```text
33 passed, 2 skipped, 1 warning
```

`search_policy` Tool单元测试：

```text
5 passed
```

真实Registry到BGE政策检索链路：

```text
3 passed
```

### 当前验证边界

- Verified（单元测试）：Tool输入校验、成功、无结果、检索故障和引用映射；
- Verified（真实本地Embedding集成）：Registry到Tool、索引和BGE模型的3个固定查询；
- 当前Tool尚未在FastAPI应用启动时正式组装和注册；
- 尚未建立可靠的无答案阈值，`no_results`状态只在可控隔离测试中验证；
- 尚未完成LLM基于证据的带引用回答；
- 尚未实现Agent Loop，不是Agentic RAG。

### 下一步

- 增加独立的应用组装函数，加载政策、Embedding Provider和索引；
- 考虑模型加载时机，避免测试导入FastAPI时重复初始化模型；
- 在组装边界清晰后将`search_policy`注册到应用Registry。

## Day 10：应用注册与延迟初始化政策索引

### 本次增量目标

将`search_policy`正式注册到FastAPI应用使用的`ToolRegistry`，同时避免仅导入
应用或查看工具Schema时就加载BGE模型。

### 已完成

- 新增`LazyPolicySearchBackend`；
- 应用导入时只创建延迟后端，不加载Embedding模型；
- 第一次搜索时加载政策、生成Chunk、创建Provider和内存索引；
- 后续搜索复用同一个缓存索引；
- 使用`Lock`防止并发首次请求重复初始化模型；
- FastAPI应用Registry现在同时注册`get_product_risk`和`search_policy`；
- `/tools`隔离测试验证两个工具的Schema；
- 真实Embedding测试直接调用`app.main.tool_registry`，验证应用实际注册链路。

### 当前调用链

```text
FastAPI导入
→ 注册search_policy的名称和Schema
→ 不加载BGE

首次ToolRegistry.invoke("search_policy", ...)
→ PolicySearchTool
→ LazyPolicySearchBackend
→ 加载政策与BGE
→ 创建并缓存InMemoryPolicyIndex
→ 执行检索

后续调用
→ 复用已缓存索引
```

### 验收结果

```text
延迟初始化、API和Tool相关测试：17 passed
默认全量测试：34 passed, 2 skipped, 1 warning
应用Registry到真实BGE检索：3 passed
```

### 当前边界

- `search_policy`已在应用Registry正式注册；
- 默认测试不会加载真实模型；
- 首次真实搜索存在模型冷启动延迟；
- 索引仍只存在当前Python进程内；
- 尚未评估无答案阈值和Recall@K；
- 尚未生成LLM带引用回答，普通RAG仍为In Progress。

## Day 11：政策检索评估基线与候选阈值

### 本次增量目标

使用固定问题集测量正确Policy Chunk是否进入Top-K，并比较可回答与无答案
问题的Top-1分数分布，不再凭感觉设置`min_score`。

### 已完成

- 新增9题固定政策检索评估集：6个可回答问题、3个无答案问题；
- 每个可回答问题明确标注预期`chunk_id`；
- 新增可重复的政策检索评估函数；
- 计算Recall@K、可回答最低Top-1分数、无答案最高Top-1分数和分数间隔；
- 新增可独立运行的评估脚本；
- 根据当前数据选择`0.64`作为第一版候选阈值；
- 真实验证可回答查询返回`success`，无答案查询返回`no_results`。

### 实测指标

```text
评估题数：9
可回答：6
无答案：3
Recall@1：1.0（6/6）
可回答最低Top-1：0.6722
无答案最高Top-1：0.6117
分数间隔：0.0605
第一版候选阈值：0.64
```

### 验证命令

```bash
conda run -n ecommerce-agent \
python -m scripts.evaluate_policy_retrieval
```

### 当前边界

- 评估集很小，而且政策与问题都是合成数据；
- Recall@1为1.0只能说明当前6个可回答问题全部命中；
- `0.64`不是BGE的通用阈值，政策、模型或评估集变化后必须重新校准；
- 当前只是RAG专项检索评估，不等于完整Agent Evaluation Harness；
- 尚未评估最终答案的引用准确性和有依据性。

### 下一步

- 定义普通RAG回答输入、证据Context和引用输出；
- 增加可替换的文本生成Provider；
- 实现“检索一次→基于证据回答→返回引用”的普通RAG链路。

## Day 12：固定RAG回答、引用校验与OpenAI Provider

### 本次增量目标

在已验证的`search_policy`之上增加一条固定的普通RAG回答链路，只允许模型
根据检索证据回答，并验证引用ID确实来自本次检索结果。

### 已完成

- 新增`TextGenerationProvider`协议；
- 新增`PolicyRAGService`，固定执行一次检索和一次生成；
- 无检索证据时返回`no_evidence`，不调用生成模型；
- 将检索证据组装为只包含Chunk正文、文档和章节的受控Context；
- 要求答案使用方括号引用精确`chunk_id`；
- 拒绝未在本次检索证据中的伪造引用；
- 新增`OpenAIResponsesProvider`，使用Responses API并延迟创建客户端；
- 新增`POST /policies/answer`；
- 生成或检索技术故障返回结构化错误，API状态为503；
- 新增显式开启的真实OpenAI集成测试入口。

### 当前数据流

```text
POST /policies/answer
→ PolicyRAGRequest
→ ToolRegistry.invoke("search_policy")
→ PolicyEvidence
→ 受控证据Context
→ OpenAIResponsesProvider
→ 答案文本
→ 引用chunk_id校验
→ PolicyRAGResult(answer + citations)
```

### 验收结果

```text
Provider、RAG服务和API相关隔离测试：19 passed
默认全量测试：43 passed, 4 skipped, 1 warning
真实OpenAI固定政策RAG集成：1 passed
依赖检查：无冲突
```

### 当前验证边界

- Verified（隔离测试）：检索后生成、无证据跳过生成、生成故障和引用校验；
- Verified（API隔离测试）：成功响应和生成故障503；
- Verified（真实OpenAI集成）：一条固定商品破损问题完成检索、生成和引用校验；
- 尚未完成大规模生成质量评估或真实HTTP端到端验证；
- 当前仍是固定Workflow，不是Agent Loop或Agentic RAG。

### 真实集成验证命令

```bash
RUN_OPENAI_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_openai_policy_rag.py
```

## Day 13：Agent决策与内存Run State契约

### 本次增量目标

在实现真正Agent Loop前，先固定用户请求、两种下一步决策、Tool
Observation和运行状态的结构，防止Runtime依赖不受控的自由文本。

### 已完成

- 新增`AgentRequest`，校验启动一次Agent Run的用户问题；
- 新增`AgentToolCall`，表示工具名和结构化参数；
- 新增`AgentFinalAnswer`，表示结束循环的最终回答；
- 新增`AgentObservation`，保存一次Tool执行后供下一轮规划使用的结果；
- 新增`AgentRunState`与`AgentRunStatus`，表示单次运行的当前快照；
- 新增`AgentDecisionProvider`协议，使未来的真实模型和测试假实现共用同一决策接口。

### 当前数据流

```text
AgentRequest
→ AgentRunState(RECEIVED)
→ 未来AgentDecisionProvider.decide(...)
→ AgentToolCall / AgentFinalAnswer
```

### 验收结果

```text
Agent契约目标测试：5 passed
默认全量测试：48 passed, 4 skipped, 1 warning
```

### 当前边界

- Verified（单元测试）：Agent请求、工具决策、最终回答和默认Run State契约；
- Agent Loop / Harness仍为In Progress；
- 尚未实现循环、Tool Executor、最大步数、重复调用检测或真实LLM决策；
- 当前State仅在内存中，尚未持久化到PostgreSQL。

## Day 14：最小Agent Runtime循环

### 本次增量目标

将“Provider只负责决策、Registry只负责路由与执行、Runtime负责循环调度”
变成可运行的最小代码。

### 已完成

- 新增`AgentRuntime`，创建并维护单次`AgentRunState`；
- 每轮调用`AgentDecisionProvider.decide(state, tools)`；
- `AgentToolCall`通过`ToolRegistry.invoke()`执行；
- Tool Result被转换为`AgentObservation`并追加到State；
- `AgentFinalAnswer`将运行标记为`COMPLETED`并结束循环；
- 超过`max_steps`时返回`max_steps_exceeded`；
- 未知Tool或参数/执行故障统一转换为`tool_execution_failed`。

### 当前数据流

```text
AgentRuntime
→ provider.decide(state, tools)
→ AgentToolCall
→ registry.invoke(...)
→ AgentObservation
→ 更新state并再次decide
→ AgentFinalAnswer / FAILED
```

### 验收结果

```text
Agent契约与Runtime目标测试：8 passed
默认全量测试：51 passed, 4 skipped, 1 warning
```

### 当前边界

- Verified（单元测试）：脚本Provider + 假Tool的单Tool循环、Observation回传和最终回答；
- Verified（单元测试）：最大步数终止与未知Tool失败归一化；
- 尚未使用真实OpenAI Tool Calling作出Agent决策；
- 尚未验证真实SQL + RAG联合路径；
- 尚未增加Tool Executor、超时、重试、重复调用检测或Trace。

## Day 15：OpenAI决策Provider与Agent API装配

### 本次增量目标

将OpenAI Tool Calling适配为项目统一Agent决策，并把决策Provider、Runtime、
Tool Registry、受控SQL Tool和普通RAG Tool装配为可通过FastAPI调用的基础链路。

### 已完成

- 新增`OpenAIAgentDecisionProvider`，将State、Observation和Tool Definition转换为
  OpenAI Responses API输入；
- 将OpenAI `function_call`参数从JSON字符串解析为`AgentToolCall`；
- 将模型文本结果转换为`AgentFinalAnswer`；
- 限制每轮只返回一个Tool Call，维持当前顺序执行语义；
- 延迟创建并复用OpenAI Client；
- 将Provider、AgentRuntime与已注册的`get_product_risk`、`search_policy`装配；
- 新增`POST /agent/runs`；
- Provider或Tool暂时不可用时，API返回结构化失败State和HTTP 503；
- 新增SQL + RAG联合路径API隔离测试，以及决策不可用和请求校验失败路径。

### 当前数据流

```text
POST /agent/runs
→ AgentRequest
→ AgentRuntime
→ OpenAIAgentDecisionProvider.decide(state, tools)
→ AgentToolCall / AgentFinalAnswer
→ ToolRegistry.invoke(...)
→ get_product_risk / search_policy
→ AgentObservation
→ 下一轮决策或COMPLETED
```

### 验收结果

```text
Agent API、Runtime和Provider目标测试：22 passed, 1 warning
默认全量测试：57 passed, 4 skipped, 1 warning
```

### 当前验证边界

- Verified（单元测试）：OpenAI响应格式到项目Agent决策类型的适配；
- Verified（API隔离测试）：FastAPI、Runtime、Registry和两个注册Tool的联合数据流；
- 测试中的模型决策、SQL查询和向量检索均为替代实现，不消耗OpenAI余额；
- Agent Loop / Harness总体仍为In Progress；
- 尚未验证真实OpenAI、真实PostgreSQL和真实Embedding同时参与的端到端链路；
- 尚未实现独立Tool Executor、单Tool超时、有限重试、重复调用检测和Trace。

## Day 16：真实Agent冒烟测试与输出完整性修复

### 真实运行发现

通过Swagger手动运行`POST /agent/runs`，真实经过OpenAI决策、PostgreSQL商品
风险查询和本地Embedding政策检索。Agent先调用`get_product_risk`，再调用
`search_policy`，最后生成回答。该次RAG查询包含多个混合主题而未达到检索阈值，
且最终回答达到原有500 Token上限后被截断，但旧代码仍将其标记为`completed`。

### 已修复

- 检查Responses API的顶层`status`，只有`completed`才接受为有效决策；
- `incomplete`、`failed`等状态转换为决策不可用，不再返回假完成结果；
- 在错误中保留`incomplete_details.reason`，覆盖`max_output_tokens`路径；
- 输出上限由500提高到800，并使用低verbosity和500中文字符以内的回答约束；
- 要求`search_policy`使用简短、单主题且不含商品名称的政策问题；
- Swagger显式展示Agent接口的500和503响应；
- 增加未完成响应拒绝测试和OpenAPI错误响应文档测试。

### 验收结果

```text
相关目标测试：26 passed, 1 warning
默认全量测试：59 passed, 4 skipped, 1 warning
```

### 当前边界

- Verified（隔离测试）：截断响应不会再被标记为成功；
- Verified（OpenAPI测试）：Agent接口声明200、422、500和503；
- 真实联合链路目前只有一次手动冒烟记录，不等于自动化端到端Verified；
- 提示词约束是否能稳定提高政策命中率，仍需再次真实运行和固定评估集验证。

## Day 17：Agent最终答案政策引用校验

### 本次增量目标

解决真实Agent回答虽然使用政策内容、但没有输出可验证`chunk_id`的问题。Prompt
负责要求模型引用，Runtime负责白名单验证，避免只依赖模型自觉遵守。

### 已完成

- 新增Agent Grounding校验模块，从`search_policy` Observation收集允许引用的
  `chunk_id`；
- 从最终答案中提取`[document#section]`格式的引用；
- RAG有证据但答案漏引时返回`invalid_final_answer`；
- 答案引用未检索ID时返回`invalid_final_answer`；
- RAG无结果且答案明确不做政策结论时允许降级完成；
- OpenAI Agent指令要求政策结论携带精确`chunk_id`；
- 新增默认跳过的真实OpenAI + PostgreSQL + Embedding Agent集成测试入口。

### 验收结果

```text
Grounding、Runtime、Provider和API目标测试：29 passed, 1 warning
默认全量测试：64 passed, 5 skipped, 1 warning
```

### 当前边界

- Verified（单元/API隔离测试）：政策引用存在性与白名单校验；
- 真实Agent集成测试文件已实现但本轮未显式运行，默认测试中保持跳过；
- 当前校验能证明引用ID来自检索结果，尚不等于逐句验证每个政策主张都被证据支持；
- 独立Tool Executor、超时、重试、重复调用检测和Trace仍未实现。

### 真实集成测试命令

```bash
RUN_AGENT_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_openai_agent_run.py
```

## Day 18：重复Tool调用检测

### 本次增量目标

防止模型在同一个Agent Run中反复调用完全相同的Tool和参数，浪费决策步数、
数据库/检索资源与API费用，并避免无进展循环。

### 已完成

- AgentRuntime在执行Tool前比较当前`AgentToolCall`与已有Observation；
- `tool_name`和`arguments`都相同时返回`duplicate_tool_call`；
- 重复调用在进入Registry前终止，第二次Tool不会实际执行；
- 同一个Tool使用不同参数时仍然允许执行；
- 增加重复调用失败和不同参数成功两类单元测试。

### 当前规则

```text
search_policy({"query": "质量问题"})
→ search_policy({"query": "质量问题"})
→ FAILED: duplicate_tool_call

search_policy({"query": "质量问题"})
→ search_policy({"query": "运输破损"})
→ 允许执行
```

### 验收结果

```text
Runtime与API目标测试：23 passed, 1 warning
默认全量测试：66 passed, 5 skipped, 1 warning
```

### 当前边界

- Verified（单元测试）：完全相同Tool名称与参数的重复执行被阻止；
- 当前所有完全重复调用都会被阻止，包括模型自行尝试的相同参数重试；
- 后续有限重试应由Tool Executor根据结构化`retryable`状态统一授权和计数，
  不应通过模型无约束重复调用实现；
- 单Tool超时、有限重试、Trace和成本预算仍未实现。

## Day 19：最小ToolExecutor与单Tool等待超时

### 本次增量目标

避免某个数据库查询、检索或未来外部Tool长期不返回时阻塞整个Agent Run，并将
执行时限从Runtime循环逻辑中拆到独立ToolExecutor。

### 已完成

- 新增`ToolExecutor`，统一接收Tool名称和原始参数；
- 实际查找、输入校验、执行与输出校验继续复用`ToolRegistry.invoke()`，没有建立
  第二套Tool协议；
- 默认单Tool等待上限为30秒；
- 超过等待时间时抛出`ToolTimeoutError`；
- AgentRuntime改为通过ToolExecutor执行Tool；
- Runtime将超时归一化为`tool_timeout`，FastAPI映射为HTTP 503；
- 增加Executor正常完成、超时、非法配置以及Runtime超时归一化测试。

### 当前数据流

```text
AgentRuntime
→ ToolExecutor.execute(name, arguments)
→ ToolRegistry.invoke(name, arguments)
→ BaseTool.invoke()
→ 具体Tool.run()
→ 正常Result / ToolTimeoutError
```

### 验收结果

```text
Executor、Runtime与API目标测试：28 passed, 1 warning
默认全量测试：71 passed, 5 skipped, 1 warning
```

### 当前边界

- Verified（单元测试）：Runtime在配置时间后停止等待并返回`tool_timeout`；
- Python线程无法安全强制杀死已经开始的底层调用，超时后任务可能在后台继续到
  自然结束；
- PostgreSQL statement timeout、HTTP client timeout等驱动级硬边界尚未配置；
- 第一版每次调用创建一个单工作线程池，适合当前同步MVP，不代表高并发最终设计；
- 有限重试、Trace、持久化State和成本预算仍未实现。

## Day 20：普通RAG v1收尾与主动提取复习

### 收尾目标

用可重复真实集成测试补齐SQL + RAG Agent联合验证，并把普通RAG完成边界、面试
知识和间隔复习方式固定到仓库，结束只看代码的被动输入阶段。

### 真实联合验证

```bash
RUN_AGENT_INTEGRATION=1 \
conda run -n ecommerce-agent \
python -m pytest -q -p no:cacheprovider \
tests/integration/test_openai_agent_run.py
```

结果：`1 passed in 10.71s`。

测试真实经过：

```text
OpenAI Agent决策
→ PostgreSQL get_product_risk
→ Agent Observation
→ 本地中文Embedding search_policy
→ Policy Evidence
→ OpenAI最终回答
→ chunk_id引用白名单校验
```

### 普通RAG v1收尾结论

- Verified（检索评估）：当前9题合成集Recall@1为1.0；
- Verified（隔离测试）：Tool成功/无结果/故障、固定生成与引用校验；
- Verified（真实OpenAI固定RAG集成）：固定政策问题生成并引用；
- Verified（真实联合集成）：一个固定Agent任务通过真实OpenAI、PostgreSQL和
  Embedding链路；
- 普通RAG v1正式收尾；BM25、Reranker、pgvector和完整Agentic RAG后续按评估与
  JD价值选择，不属于本次完成标准。

### 主动复习材料

新增`docs/RAG_INTERVIEW_REVIEW.zh-CN.md`，包含：

- 离线建库与在线检索闭卷数据流；
- 项目名称、职责与代码位置映射；
- 15道第一轮闭卷题及答题关键词；
- 20道面试官连续追问；
- 项目代码讲解题、常见错误表达和面试陈述；
- 今天、1天后、3天后和7天后的主动提取安排。

### 当前边界

- 真实联合集成只有一个固定任务，不能外推为Agent任务完成率；
- 政策、评估问题和业务数据均为Portfolio合成数据；
- 引用白名单证明引用来自检索，不等于逐句主张支持验证；
- 下一主线回到Harness有限重试与Trace，不继续堆RAG增强模块。

## Day 21：Agent Runtime最小基础Trace

### 本次增量目标

让一次Agent Run不只返回最终答案，还能回答“每一步做了什么、花了多久、在哪一步
失败”，为后续错误恢复、持久化和任务评估提供结构化数据。

### 已完成

- `AgentRunState`新增UTC开始/结束时间、总耗时和`trace_steps`；
- 每个Trace Step记录决策类型、Tool名称与参数、结果、决策耗时、Tool耗时、状态和
  错误码；
- 正常Tool调用、最终回答、Provider异常、非法决策、重复调用、Tool执行失败和超时
  都会留下结构化轨迹；
- `/agent/runs`直接返回Trace，不增加另一套API协议；
- 补充Runtime正常/超时路径与API SQL+RAG路径断言。

### 当前数据流

```text
AgentRuntime创建Run计时
→ 计时Provider决策
→ 若调用Tool，计时ToolExecutor
→ 写入AgentObservation与AgentTraceStep
→ 最终完成或失败
→ 写入Run结束时间、总耗时与最终状态
→ /agent/runs返回结构化State和Trace
```

### 验收结果

```text
Trace相关Runtime与API目标测试：30 passed, 1 warning
默认全量测试：71 passed, 5 skipped, 1 warning
```

### 当前边界

- Verified（Runtime单元测试 + API隔离测试）：基础Trace正常与超时失败路径；
- Trace当前只随内存State返回，进程重启后不会保留；
- 当前保存完整Tool参数与结果，尚未实现生产环境需要的敏感字段脱敏与结果摘要；
- 尚未记录Token、成本、重试次数或跨服务Trace ID；
- 下一步应实现有限重试与错误恢复，并让Trace真实记录每次attempt，再进入Run持久化。

## Day 22：显式可重试结果、有限重试与Attempt Trace

### 本次增量目标

让数据库或检索服务发生明确的临时故障时，Harness可以在不让模型重复决策的情况下
有限重试，并把每次执行尝试记录到基础Trace。

### 已完成

- `ToolExecutor`新增`max_retries`，默认最多额外重试1次；
- 两次Attempt之间增加可配置的固定等待，默认0.1秒；测试通过注入假`sleeper`验证，
  不产生真实等待；
- 只对Tool结构化结果中明确声明`retryable=true`的故障重试；
- Executor返回最终Tool结果及全部`ToolExecutionAttempt`元数据；
- `AgentTraceStep`新增`attempts`，每次Attempt记录序号、耗时、状态和错误码；
- 同一Tool决策重试时保持相同`step_number`，不会增加Provider决策次数；
- 重试恢复后只生成一条最终成功Observation；
- 验证临时失败后成功、重试耗尽、不可重试结果、非法配置和Runtime Trace路径。

### 当前数据流

```text
Step 1：Provider决定调用Tool
→ Attempt 1：Tool返回retryable=true临时错误
→ Attempt 2：使用相同Tool和参数再次执行
→ 成功Result
→ 保存一条Observation
→ Trace Step保存两个Attempt
→ 进入Step 2的Provider决策
```

### 验收结果

```text
Executor、Runtime与API目标测试：35 passed, 1 warning
默认全量测试：78 passed, 5 skipped, 1 warning
```

### 当前边界

- Verified（单元测试）：结构化临时错误的有限重试与Attempt Trace；
- 未知Tool、参数错误、`not_found`、`no_results`和线程等待超时不会自动重试；
- 当前只有固定0.1秒等待，没有指数退避、随机抖动或服务级差异化策略；
- 当前“错误恢复”只覆盖相同Tool和参数的有限重试，尚未覆盖换Tool、改参数、降级、
  追问或恢复后持久化；
- 下一步可先复习Step与Attempt数据流，再决定继续补最小降级终止还是进入Run持久化。

## Day 23：Agent Run持久化表结构地基

### 本次增量目标

把内存中的Run、Step和Attempt三层Trace映射成可持久化的关系型结构，先明确数据模型，
暂不把Runtime直接绑定到PostgreSQL。

### 已完成

- 新增`sql/003_agent_run_tracing.sql`编号迁移；
- `agent_runs`保存一次任务的查询、最终状态、起止时间、总耗时、答案和错误；
- `agent_trace_steps`通过`(run_id, step_number)`保存一次Run内的决策步骤；
- `agent_trace_attempts`通过`(run_id, step_number, attempt_number)`保存Tool执行尝试；
- 使用外键和`ON DELETE CASCADE`维护Run、Step、Attempt生命周期一致性；
- 为Run状态/开始时间和Tool名称增加查询索引。
- 新增`AgentRunRepository.save()`，将一个终态State拆分写入Run、Step和Attempt；
- 三层记录使用同一个`engine.begin()`事务，全部成功才提交，任一写入异常则回滚；
- 在数据库写入前拒绝`planning`等非终态State以及缺少结束时间的State；
- 隔离测试验证中文JSON参数映射、三层写入数量、事务提交和中途失败回滚。
- 新增`AgentRunStore`协议，让Runtime依赖持久化能力而不是具体PostgreSQL类；
- `AgentRunState`将Agent执行状态与`persistence_status`分开；
- Runtime在终态统一调用Store，成功标记`persisted`，失败保留原Agent结果并标记
  `persistence_status=failed`；
- API在持久化失败时返回503，同时响应体仍准确保留Agent自身的完成或失败状态；
- 在本地PostgreSQL执行`003_agent_run_tracing.sql`迁移；
- 默认应用已注入真实`AgentRunRepository`，`POST /agent/runs`终态自动持久化；
- 新增显式真实集成测试，验证1个Run、2个Step、2个Attempt的真实写入、JSONB回读
  和`ON DELETE CASCADE`测试清理；
- 真实OpenAI Agent集成测试同步验证`persistence_status=persisted`并在结束后清理Run。

### 数据关系

```text
agent_runs 1
└── N agent_trace_steps 1
    └── N agent_trace_attempts
```

### 验收结果

```text
Repository、Runtime与API持久化目标测试：33 passed, 1 warning
默认全量测试：85 passed, 6 skipped, 1 warning
真实PostgreSQL持久化集成：1 passed in 0.22s
```

### 当前边界

- Verified（隔离测试 + 真实PostgreSQL集成）：三层映射、事务回滚、Runtime/API
  状态语义、真实JSONB写入回读和外键级联清理；
- 当前Schema允许保存完整query、arguments、result和final_answer，生产使用前需要确定
  脱敏、截断和保留期限；
- 下一阶段进入Agent任务Evaluation；历史Run查询API、脱敏和保留策略作为持久化增强。

## Day 24：Agent任务Evaluation v1确定性评分地基

### 本次增量目标

从“Agent能运行”推进到“可以用固定标准判断Agent是否按预期完成任务”，先建立不依赖
LLM主观裁判的Trace评分与批量执行结构。

### 已完成

- 新增3条固定Agent任务，覆盖SQL、RAG和SQL+RAG联合Tool选择；
- `ExpectedToolCall`声明期望Tool及必须匹配的参数和值或必须存在的参数名；
- 默认将独立Tool按集合评分，不强制SQL/RAG顺序；Case可用`tool_order_matters`显式
  声明真实顺序依赖，避免把合理轨迹误判为失败；
- `evaluate_agent_run()`读取Trace并评分Run完成、Tool选择、Tool参数和政策引用；
- `build_agent_evaluation_report()`按Case聚合任务通过率、完成率、Tool选择准确率、
  参数准确率和引用准确率；
- `AgentRunner`协议隔离批量评估与具体Runtime，`run_agent_evaluation()`逐题执行并汇总；
- 新增显式真实运行脚本，默认测试不调用OpenAI、不产生费用；
- 测试覆盖全部通过、参数/引用失败、指标聚合、固定数据加载、空输入和逐题执行。

### 当前数据流

```text
固定AgentEvaluationCase
→ AgentRunner.run(query)
→ AgentRunState + Trace
→ 确定性评分器比较期望与实际
→ AgentEvaluationCaseResult
→ 聚合AgentEvaluationReport
```

### 验收结果

```text
Agent Evaluation目标测试：9 passed
默认全量测试：94 passed, 6 skipped, 1 warning
```

### 当前边界

- Verified（单元测试）：固定任务加载、Trace评分、失败定位与批量聚合；
- In Progress：真实OpenAI固定任务基线尚未运行，因此没有任务通过率实测值；
- 当前Tool选择/参数/引用准确率均按Case计算，不是按单个Tool Call加权；
- 当前只判断要求的`chunk_id`是否出现，不判断每句话是否被引用证据支持；
- 下一步应先审查3条Case是否公平稳定，再显式运行真实基线并保存报告。

### 真实基线（2026-08-09）

修正脚本入口为模块方式后运行：

```bash
conda run -n ecommerce-agent python -m scripts.evaluate_agent_tasks
```

结果：

```text
3/3 Case通过
task_pass_rate=1.0
run_completion_rate=1.0
tool_selection_accuracy=1.0
tool_argument_accuracy=1.0
policy_citation_accuracy=1.0
```

三个真实Run均成功持久化，单题耗时约5.36秒、5.31秒和7.25秒。版本化原始报告保存
为`data/evaluation/reports/agent_task_baseline_2026-08-09.json`。

准确结论：Verified（单元测试 + 3题真实固定基线）。所有1.0指标只适用于当前3条
合成任务、当前模型与Prompt配置，不能表述为真实Agent准确率100%。尚未测量重复运行
方差、答案逐句有依据性、大规模任务或真实用户质量。
