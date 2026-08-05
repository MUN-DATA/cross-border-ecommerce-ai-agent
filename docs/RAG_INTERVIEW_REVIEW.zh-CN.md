# 普通RAG v1面试复习与闭卷Q&A

> 状态：普通RAG v1收尾材料  
> 使用方式：先闭卷回答，再看答题要点；不要把“看懂答案”当成“已经掌握”。  
> 项目边界：跨境电商合成政策、中文Embedding、内存向量索引、OpenAI生成。

## 1. 本项目普通RAG v1完成定义

```text
政策JSON
→ PolicyDocument / PolicySection
→ PolicyChunk
→ FastEmbedProvider
→ InMemoryPolicyIndex
→ search_policy Tool
→ PolicyEvidence
→ LLM基于证据回答
→ chunk_id引用白名单校验
```

已验证：

- 文档读取、章节切分和Chunk元数据；
- 中文Embedding与统一`EmbeddingProvider`接口；
- 余弦相似度、Top-K排序和最低分数过滤；
- `search_policy`成功、无结果、故障和参数校验；
- 9题固定检索集，6题可回答、3题无答案，当前Recall@1为1.0；
- 固定普通RAG生成、无证据跳过生成和引用白名单校验；
- 一条真实OpenAI固定RAG集成；
- 一条真实OpenAI + PostgreSQL + Embedding Agent联合集成。

明确不属于v1完成范围：

- pgvector或其他持久化向量数据库；
- BM25 + 向量混合检索；
- Reranker；
- 大规模真实政策数据和线上质量指标；
- 完整Agentic RAG的证据自检、自动改写和有限再次检索。

## 2. 一页闭卷数据流

### 离线建库

```text
PolicyDocument
→ 按有业务语义的Section切分
→ PolicyChunk(content + chunk_id + source)
→ Embedding模型
→ Chunk Vector
→ 存入InMemoryPolicyIndex
```

### 在线检索与回答

```text
用户Query
→ Query Vector
→ 与Chunk Vector计算余弦相似度
→ 按分数排序
→ Top-K
→ min_score过滤
→ PolicyEvidence
→ 受控Context
→ LLM回答
→ 提取[chunk_id]
→ 验证引用来自本次Evidence
```

## 3. 名称与代码位置

| 名称 | 职责 | 仓库位置 |
|---|---|---|
| `PolicyDocument` | 表示一份原始政策及其章节 | `app/retrieval/policy_documents.py` |
| `PolicySection` | 表示政策中的一个业务章节 | `app/retrieval/policy_documents.py` |
| `PolicyChunk` | 最小检索单元，保留正文与来源 | `app/retrieval/policy_documents.py` |
| `EmbeddingProvider` | 项目统一文本转向量接口 | `app/retrieval/vector_index.py` |
| `FastEmbedProvider` | 将FastEmbed适配到统一接口 | `app/retrieval/embeddings.py` |
| `InMemoryPolicyIndex` | 保存向量并执行相似度搜索 | `app/retrieval/vector_index.py` |
| `LazyPolicySearchBackend` | 首次搜索时建索引，之后复用 | `app/retrieval/policy_backend.py` |
| `PolicySearchTool` | 将检索封装成可校验Tool | `app/tools/policy_search.py` |
| `PolicyRAGService` | 固定执行检索、生成和引用校验 | `app/rag/policy_answering.py` |
| Agent Grounding | 验证Agent答案引用本次检索ID | `app/agent/grounding.py` |

## 4. 第一轮闭卷题

先不看第5节。每题用自己的话回答30秒到2分钟。

1. 什么是RAG，它解决什么问题？
2. 为什么政策文档要切成Chunk，不能整篇直接Embedding？
3. `PolicyDocument`、`PolicySection`和`PolicyChunk`有什么区别？
4. Embedding模型负责什么，不负责什么？
5. FastEmbed与FastEmbedProvider为什么分开？
6. Query Vector和Chunk Vector怎样计算余弦相似度？
7. Top-K和`min_score`分别解决什么问题？
8. 为什么`top_k=3`不一定返回3条结果？
9. `no_results`与`retrieval_unavailable`有什么区别？
10. 为什么必须保留`chunk_id`、section和source？
11. Prompt要求引用以后，为什么还要在程序中验证引用？
12. Recall@1等于1.0能说明什么，不能说明什么？
13. 普通RAG和Agentic RAG有什么区别？
14. 当前为什么使用内存向量索引，什么时候需要pgvector？
15. 当前RAG最主要的三个验证边界是什么？

## 5. 第一轮参考回答（个人理解版）

这些答案来自第一轮闭卷复述后的修正。不要逐字背诵，重点记住因果关系、职责边界
和当前项目例子。

### 1. 什么是RAG，它解决什么问题？

RAG是检索增强生成。它先根据用户Query从外部知识库中检索相关证据，例如本项目的
`PolicyChunk`，再让LLM基于这些证据生成答案。它可以补充模型不知道的项目私有知识
或较新的知识，也能让回答带有可追溯依据。

但RAG不能保证模型天然正确：检索评估负责检查“有没有检索到、有没有检索正确”，
Grounding验证负责约束“LLM是否引用了本次检索证据”。即使引用ID正确，也不一定
代表每句话都忠实于原文，逐句主张是否被支持仍需要更强的答案评估。

### 2. 为什么政策文档要切成Chunk，不能整篇直接Embedding？

整篇政策通常包含多个主题，只生成一个向量会混合不同章节的语义，使向量表示不够
聚焦。当用户只询问某个细节时，相关内容可能被其他主题稀释，导致召回不准确。

另外，Embedding模型有输入长度限制，超长文档可能被截断；整篇文档作为Context交给
LLM也会带来更多无关信息和Token开销。切成Chunk后，可以用更细的语义单元参与
Embedding、排序和引用。不过Chunk不是越小越好：太小会丢失上下文，太大又会引入
噪声，需要结合业务章节和评估结果确定粒度。

### 3. `PolicyDocument`、`PolicySection`和`PolicyChunk`有什么区别？

- `PolicyDocument`：表示整份政策文档及文档级元数据；
- `PolicySection`：表示政策中的一个业务章节；
- `PolicyChunk`：真正参与Embedding和检索的最小单元，并保留正文、ID和来源信息。

### 4. Embedding模型负责什么，不负责什么？

Embedding模型只负责把Query和Chunk编码成同一向量空间中的语义表示。相似度计算、
Top-K排序和阈值过滤由向量索引或向量数据库负责；理解任务、组织Context和生成最终
答案由LLM负责；Agent下一步做什么由Agent决策与Runtime循环负责。

向量检索擅长语义相似，但政策编号、SKU和专有名词等精确匹配场景可能还需要BM25
或全文索引补充。BM25是后续增强，当前普通RAG v1尚未实现。

### 5. FastEmbed与FastEmbedProvider为什么分开？

- FastEmbed：第三方Python库，负责加载并运行Embedding模型，把文本转成向量；
- `FastEmbedProvider`：把FastEmbed适配成项目统一的`EmbeddingProvider`接口，隔离
  第三方API，方便测试以及以后替换模型实现；
- `PolicyIndex`：保存和比较向量，找出与Query最相关的`PolicyChunk`。

FastEmbed、FastAPI、Pydantic和SQLAlchemy都属于项目依赖的第三方Python库，而不是
本仓库自己实现的标准库模块。第三方库也不等于远程API：FastEmbed通常在本地运行
已下载的模型。

### 6. Query Vector和Chunk Vector怎样计算余弦相似度？

```text
cos(q, d) = (q · d) / (||q|| × ||d||)
```

先计算Query Vector和Chunk Vector的点积，再除以两个向量模长的乘积。余弦相似度
主要比较向量方向，可以减弱向量长度对结果的影响。分数越高通常表示语义越相近，
但具体分数仍然与Embedding模型和当前数据分布有关。

### 7. Top-K和`min_score`分别解决什么问题？

- Top-K控制结果数量：最多返回相似度排名靠前的K条；
- `min_score`控制最低相关性：过滤虽然进入排名、但分数仍然太低的结果。

一句话概括：Top-K控制数量，`min_score`控制最低质量。只有Top-K而没有阈值时，
无答案问题也可能被迫返回一条“最不差但仍不相关”的Chunk。

### 8. 为什么`top_k=3`不一定返回3条结果？

因为结果还需要经过`min_score`过滤。如果请求最多返回3条，但只有2条Chunk的相似度
超过最低分数，就只返回2条；如果一条都没有超过门槛，就返回`no_results`。

### 9. `no_results`与`retrieval_unavailable`有什么区别？

- `no_results`：检索流程正常运行，但没有找到超过阈值的证据，属于正常业务结果；
- `retrieval_unavailable`：检索系统本身无法正常工作，例如模型加载失败、索引初始化
  失败或依赖异常，属于技术故障，某些情况下可以重试或降级。

一句话概括：前者是“查了但没有”，后者是“根本没法查”。

### 10. 为什么必须保留`chunk_id`、section和source？

保留这些元数据是为了让检索结果可引用、可追踪、可验证，避免模型只给出一段无法
确认出处的答案。其中`chunk_id`唯一标识具体证据，便于程序精确校验；`section`
说明证据属于哪个业务章节；`source`说明政策的来源，便于回查和审计。

### 11. Prompt要求引用以后，为什么还要在程序中验证引用？

因为Prompt只是对LLM的文字要求，不是强制约束。LLM可能漏掉引用、写错`chunk_id`
或编造一个本次检索中不存在的引用。程序验证负责提取答案中的引用，并与本次RAG
Observation返回的`chunk_id`白名单比较，检查LLM是否真的遵守了要求。

一句话概括：Prompt是软要求，程序验证是确定性的硬检查。

### 12. Recall@1等于1.0能说明什么，不能说明什么？

Recall@1等于1.0，表示在当前评估集中，每个可回答问题所需要的证据都出现在检索结果
第一名。当前项目具体是6个可回答问题的预期Chunk全部排在第一。

它不能说明系统对所有真实问题都百分之百准确，也不能证明其他政策、不同用户问法、
无答案拒答和最终生成质量都达到100%。当前评估集总共只有9题，而且使用合成政策，
因此指标必须与这个验证范围一起说明。

### 13. 普通RAG和Agentic RAG有什么区别？

普通RAG执行相对固定的流程：

```text
Query → 一次向量检索 → 返回Top-K证据 → LLM生成答案
```

Agentic RAG中，Agent会参与并动态调整检索：

```text
Query → Agent分析问题 → 决定检索什么 → 检索 → 判断证据是否充分
→ 改写或拆分Query → 有限再次检索 → 结合多轮证据 → 生成或拒答
```

当前项目是“Agent动态调用普通RAG Tool”：Agent可以决定是否调用`search_policy`，
但Tool内部仍然执行固定的一次向量检索，因此不能称为完整Agentic RAG。

### 14. 当前为什么使用内存向量索引，什么时候需要pgvector？

当前使用内存向量索引，是因为它轻量、上手成本低，可以把Chunk向量直接保存在
Python进程的内存列表中，不需要额外实现向量表、向量写入和数据库检索逻辑，适合
开发阶段快速跑通普通RAG和Agent Loop。

当政策数据量增大，或者需要向量持久化、多实例共享、增量更新、并发检索和数据库
条件过滤时，就需要考虑PostgreSQL的pgvector。切换pgvector主要替换向量存储与检索
层，不会把普通RAG自动变成Agentic RAG。

### 15. 当前RAG最主要的三个验证边界是什么？

验证边界指当前实现和测试最多证明到了哪里，以及还有什么没有被证明。当前主要有：

1. 数据边界：目前主要使用少量合成政策，只证明流程能处理当前结构规整的示例数据，
   没有证明能稳定处理大量真实PDF、扫描件、表格和复杂政策；
2. 评估边界：当前只有9个固定问题，Recall@1为1.0只证明当前评估集中的检索结果，
   不能泛化为所有真实用户问法都准确；
3. 工程规模边界：当前使用单进程内存索引，只验证了本地小规模检索，没有验证大量
   Chunk、持久化、多实例共享和高并发场景。

代码负责实现能力，测试负责验证能力，而验证边界说明这些证据最多支持什么结论。
后续可以通过增加真实数据、扩大评估集和引入pgvector逐步扩大边界，但不能声称边界
被彻底消除。

## 6. 面试官连续追问

### 检索设计

1. Chunk大小如何选择？为什么不是越小越好？
2. 如果用户使用政策中没有出现的同义词，系统怎么召回？
3. 如果政策编号必须精确匹配，为什么向量检索可能不够？
4. 什么情况下加入BM25？混合检索结果怎样合并？
5. Reranker放在哪里，它与Embedding召回有什么区别？

### 评估

6. Recall@1、Recall@3分别代表什么？
7. 如何设计无答案问题？
8. 阈值为什么不能凭感觉设定？
9. 政策或Embedding模型变化后为什么要重跑评估？
10. 检索命中但最终答案错误，应该查哪一层？

### Grounding与可靠性

11. 引用ID正确是否代表每句话都被证据支持？
12. 模型使用了检索外知识应该怎样处理？
13. 检索无结果时应该返回什么？
14. 如何避免模型伪造政策条款？
15. Query过长、混入多个主题为什么会降低召回？

### 工程化

16. 为什么Embedding模型和索引要延迟加载？
17. 延迟加载怎样避免并发请求重复初始化？
18. 内存索引在多进程部署下有什么问题？
19. 如何给检索记录Trace？
20. 如何监控线上RAG质量和成本？

## 7. 高频追问的短答案框架

### Chunk大小如何选？

先按自然章节切分，保证单个Chunk语义完整；再用固定评估集比较不同粒度的Recall、
噪声和Context成本。不是只看字符数。

### 为什么加入BM25？

向量检索擅长语义，BM25擅长政策编号、SKU、专有名词和精确关键词。两者互补，
可以用RRF等方法融合排名。

### Reranker是什么？

第一阶段Embedding快速召回候选，第二阶段Reranker同时阅读Query和候选文本，进行
更精细但更昂贵的相关性排序。

### 如何减少幻觉？

限制Context、无证据拒答、要求精确引用、程序验证引用白名单、评估有依据性；
Prompt只能作为其中一层。

### 检索命中但回答错怎么办？

先区分层次：Evidence是否正确、Context是否完整、Prompt是否约束充分、模型是否
错误解释、引用验证是否只验证ID而没有验证主张。不要一上来只更换Embedding模型。

## 8. 项目代码讲解题

1. 从`POST /policies/answer`开始，按函数调用顺序讲完整链路。
2. 从`POST /agent/runs`开始，说明RAG Tool如何进入Agent Observation。
3. `LazyPolicySearchBackend`为什么既是延迟加载又是缓存？
4. `PolicySearchBackend`协议与`PolicySearchToolInput`为什么不是一回事？
5. `model_dump(mode="json")`在RAG Observation中解决什么问题？
6. 为什么`search_policy`返回结构化Evidence，而不是只返回拼接文本？
7. 为什么普通RAG引用校验和Agent Grounding校验位于不同层？
8. 怎样证明真实集成测试没有使用Mock数据库或Mock模型？

## 9. 常见错误表达

不要说：

- “Recall@1为1.0，所以RAG准确率是100%”；
- “用了Embedding就不会幻觉”；
- “Agent调用了RAG，所以已经是完整Agentic RAG”；
- “当前是Text-to-SQL”；
- “引用ID正确就说明所有结论都正确”；
- “0.64是BGE模型的通用阈值”。

应该说：

- 指标只针对固定小型合成评估集；
- 当前SQL是开发者预定义的受控分析Tool；
- 当前完成普通RAG和Agent动态调用RAG的基础路径；
- 引用白名单证明来源存在，但逐句主张支持仍需更强评估；
- 阈值来自当前正负样本分数分布，数据变化后要重新校准。

## 10. 1天、3天、7天复习计划

### 今天

- 不看代码画出离线建库与在线检索两条数据流；
- 回答第4节前5题；
- 每题按0至3分自评。

### 1天后

- 回答第4节全部15题；
- 只复习0至1分的问题；
- 用5分钟口述项目RAG链路。

### 3天后

- 完成第6节连续追问；
- 随机选择3个代码文件，从入口讲到输出；
- 对普通RAG、Agentic RAG和RAG Tool做边界比较。

### 7天后

- 进行20分钟模拟面试；
- 不看文档画架构图；
- 重新解释Recall、阈值、Grounding和失败路径。

评分标准：

```text
0分：完全想不起来
1分：知道关键词，但无法形成因果关系
2分：能讲清主流程和项目例子
3分：能回答追问、边界和设计取舍
```

第一轮达到1分很正常；目标是通过重复主动提取逐步稳定到2至3分。

## 11. 简历与面试准确表达

> 在跨境电商政策场景实现普通RAG链路：按业务章节切分并保留来源元数据，使用
> 中文Embedding与余弦相似度进行Top-K和阈值检索，通过固定数据集评估Recall，
> 并在生成阶段校验最终答案引用的chunk_id来自本次检索证据。当前真实OpenAI、
> PostgreSQL和Embedding联合链路已通过固定集成测试；数据规模、评估集和索引仍为
> Portfolio MVP边界。
