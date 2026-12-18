# V2-4 政策检索评估契约

> 当前状态：V2-4A/B/C/D/E Verified（各自限定验证边界）
> 当前策略：纯向量、BM25 + Vector + RRF、Hybrid + Cross-Encoder Reranker
> V2-4D当前边界：Verified（单元测试 + 固定合成集真实判断模型单轮全量评估 + V2-6A API隔离接入）

## 1. 目标与业务价值

V2-4A先建立能够暴露纯向量检索缺陷的固定困难集，再决定是否加入更复杂的检索策略。
它解决的不是“让一个简单数据集继续满分”，而是让新旧政策、适用范围、例外条款、
多证据问题和近领域无答案问题都能被可重复测量。

当前语料与指标只用于自主Portfolio Project中的合成回归，不代表任何真实平台政策、
生产检索准确率或用户效果。

## 2. 输入、输出与数据流

```text
7份合成政策JSON / 24个Chunk
→ 按Case的as_of_date过滤生效范围
→ BAAI/bge-small-zh-v1.5向量检索
→ 无阈值Top-1/3/5排名评估
→ 使用当前0.64阈值再次检索
→ 评估可回答接受与无答案拒答
→ 保存带数据集/语料哈希的JSON报告
```

困难集包含24个固定Case：20个可回答、4个无答案。每个Case声明：

- `query_types`：困难类型标签；
- `as_of_date`：决定政策版本是否生效；
- `expected_chunk_ids`：回答该问题所需的相关证据；
- `excluded_chunk_ids`：过期、范围不符或容易造成错误结论的证据；
- `expected_tool_status`：当前阈值下期望`success`或`no_results`。

## 3. 为什么分两次检索

排名评估使用`min_score=-1.0`，避免阈值先把候选删掉，用于回答“相关证据排在第几”。
拒答评估使用当前Tool阈值`0.64`，用于回答“系统是否应该返回证据”。两者不能混合：
一个Chunk可以排名第一，但分数仍然低到应该拒答；也可能无答案问题得到很高的相似度。

## 4. 指标口径

- `Recall@K`：每个可回答Case在Top-K中找回的相关Chunk比例，再做宏平均；
- `MRR@5`：第一个相关Chunk排名倒数的宏平均；
- `nDCG@K`：使用二元相关性衡量相关Chunk的整体排序位置；
- `answerable_acceptance_rate`：阈值结果中至少包含一个相关Chunk的可回答Case比例；
- `no_answer_rejection_rate`：阈值结果为空的无答案Case比例；
- `no_answer_false_positive_rate`：无答案Case被错误返回证据的比例；
- `excluded_chunk_violation_rate`：Top-5包含Case显式排除Chunk的Case比例；
- 冷启动延迟：第一次搜索，包含本地模型/索引初始化；
- 热检索延迟：排除第一次搜索后的单进程墙钟时间，不代表并发或生产P95。

## 5. 2026-08-17纯向量基线

配置：本地FastEmbed `BAAI/bge-small-zh-v1.5`、24个固定合成Case、当前阈值`0.64`。
没有调用付费模型，API成本为0。

| 指标 | 结果 |
|---|---:|
| Recall@1 | 0.875 |
| Recall@3 | 0.975 |
| Recall@5 | 0.975 |
| MRR@5 | 0.975 |
| nDCG@1 | 0.950 |
| nDCG@3 / @5 | 0.9622 |
| 可回答接受率 | 1.000 |
| 无答案拒答率 | 0.250 |
| 无答案假阳性率 | 0.750 |
| 阈值结果准确率 | 0.875 |
| Top-5排除Chunk出现率 | 0.5417 |
| 最低可回答Top-1分数 | 0.6848 |
| 最高无答案Top-1分数 | 0.7567 |
| Top-1正负分数间隔 | -0.0719 |
| 冷启动延迟 | 168.19 ms |
| 热检索平均 / P50 / P95 | 3.95 / 3.97 / 5.11 ms |

负分数间隔说明当前正负样本分布重叠，不能仅通过上调或下调统一向量阈值同时解决全部
可回答与无答案问题。主要失败包括否定/例外排序、多证据召回不完整和近领域无答案强行
返回相似Chunk。这些结果为V2-4B比较BM25 + Vector + RRF提供基线，不证明Hybrid一定
会改善所有指标。

版本化报告：
`data/evaluation/reports/policy_vector_v2_4a_baseline_2026-08-17.json`。

## 6. 验证边界与下一阶段门槛

已验证：

- 多文档加载、全局文档/Chunk ID唯一性；
- Case Schema、日期有效性和相关/排除证据引用；
- Recall、MRR、nDCG、拒答和延迟统计；
- 真实本地中文Embedding运行与版本化报告。

尚未验证：

- 真实平台政策、PDF解析、大规模索引或并发性能；
- Agent查询改写、再次检索或证据充分性判断。

V2-4B/C已经复用相同语料、Case、指标口径和报告哈希边界完成质量与延迟比较，且没有
通过删掉失败Case或改变真值制造收益。

## 7. V2-4B Hybrid Search设计

Hybrid使用两路候选：

```text
Query
├── BGE向量召回Top-10
└── 中文字符二元组BM25召回Top-10
        ↓
RRF按两路排名融合
        ↓
最终Top-K
```

BM25将中文连续文本切成字符二元组，英文、数字和连字符标识保持为完整词元，因此
`SVC-24`等精确标识不会被拆散。该最小分词策略确定、无新增依赖，适合当前合成语料；
它不等于面向任意中文生产语料的成熟分词方案。

RRF不直接相加余弦相似度和BM25原始分数，而按每路排名累计：

```text
RRF(document) = Σ 1 / (60 + rank)
```

项目为满足现有`PolicySearchMatch.score`的`[-1, 1]`契约，将RRF分数除以“两路都排
第一”的理论最大值。该归一化保持排名不变，但结果表示两路排名一致程度，不再是余弦
相似度。因此Hybrid下沿用`0.64`只属于诊断，不是与Vector相同语义的已校准拒答阈值。

## 8. 2026-08-17 Vector与Hybrid对比

质量比较使用同一语料、24个Case和相同真值。延迟取同一环境下背靠背运行的配对报告；
仍然只是本地单进程样本，不代表生产性能。

| 指标 | Vector | Hybrid |
|---|---:|---:|
| Recall@1 | 0.875 | 0.875 |
| Recall@3 / @5 | 0.975 | 1.000 |
| MRR@5 | 0.975 | 0.975 |
| nDCG@3 / @5 | 0.9622 | 0.9815 |
| Top-5排除Chunk出现率 | 0.5417 | 0.4167 |
| 无答案拒答率（诊断） | 0.250 | 0.000 |
| 热检索平均延迟 | 2.37 ms | 2.69 ms |
| 热检索P50 | 1.84 ms | 2.98 ms |
| 热检索P95 | 2.87 ms | 3.62 ms |
| 冷启动 | 91.89 ms | 96.98 ms |

Hybrid补齐了原先Top-5仍缺失的质量资格+举证多证据Case，并将包含显式排除Chunk的
Case从13个降到10个，因此在固定集排名质量上有可测收益，保留该实现。它没有改善
`no-reason-used-exclusion`的否定/例外Top-1错误，也没有形成可靠无答案拒答；归一化
RRF分数下所有4个无答案Case均超过诊断阈值。这一结果成为V2-4C验证否定/例外排序的
输入，同时明确不能把RRF分数当作已经校准的证据充分性概率。

报告：

- `data/evaluation/reports/policy_vector_v2_4b_paired_2026-08-17.json`
- `data/evaluation/reports/policy_hybrid_v2_4b_baseline_2026-08-17.json`

## 9. V2-4C Reranker设计与结果

Reranker位于RRF之后、最终Top-K截断之前：

```text
Vector Top-10 + BM25 Top-10
→ RRF融合
→ RRF候选Top-10
→ BAAI/bge-reranker-base Cross-Encoder逐对评分
→ 最终Top-1/3/5
```

Cross-Encoder同时读取Query与Chunk的`section + content`，输出原始logit。项目用Sigmoid
将其单调映射到`[0, 1]`以满足现有分数Schema；该映射不改变排序，但结果不是已校准的
答案正确概率，因此`0.64`仍只作拒答诊断。单元测试使用可注入的确定性Reranker，真实
固定集使用FastEmbed提供的本地ONNX模型，不调用付费API。

三种策略复用完全相同的Case SHA-256与语料SHA-256：

| 指标 | Vector | Hybrid | Hybrid + Reranker |
|---|---:|---:|---:|
| Recall@1 | 0.875 | 0.875 | 0.925 |
| Recall@3 / @5 | 0.975 | 1.000 | 1.000 |
| MRR@5 | 0.975 | 0.975 | 1.000 |
| nDCG@5 | 0.9622 | 0.9815 | 0.9960 |
| Top-5排除Chunk出现率 | 0.5417 | 0.4167 | 0.5000 |
| 无答案假阳性率（诊断） | 0.750 | 1.000 | 1.000 |
| 热检索P95 | 2.87 ms | 3.62 ms | 164.57 ms |

Reranker修正了`no-reason-used-exclusion`中“通用规则压过使用痕迹例外”的Top-1错误，
并提升了MRR与nDCG，达到“有可测排序收益才保留”的门槛。但它从RRF Top-10中重新
选出的最终Top-5包含更多显式排除证据，且所有无答案Case仍被错误接受。这说明它改善
的是候选相对顺序，不是证据充分性与危险证据过滤。

缓存命中后的首次模型/索引初始化约1.75秒，热P95约164.57ms。第一次获取约1.04GB
模型的完整运行约263秒，其中绝大部分是下载，单独保留首次下载报告，不能称为线上
冷启动推理。报告：

- `data/evaluation/reports/policy_hybrid_reranked_v2_4c_baseline_2026-08-17.json`
  （首次模型下载运行）；
- `data/evaluation/reports/policy_hybrid_reranked_v2_4c_cached_baseline_2026-08-17.json`
  （缓存命中后的可比较基线）。

因此V2-4C在固定合成集真实本地模型边界内标记为Verified，但应用默认Backend继续
使用Vector。V2-4D将单独实现证据充分性判断、最多一次查询改写、最多两次检索和最终
拒答，不能把Reranker高分直接解释为“可以回答”。

## 10. V2-4D第一小步：证据判断与有界控制器

当前最小数据流：

```text
原始Query
→ search_policy（第1轮）
→ Evidence Assessment：answer / rewrite / abstain
   ├── answer：只返回判断器明确选中的本轮Chunk
   ├── rewrite：生成一次更聚焦Query并进入第2轮
   └── abstain：证据不足，停止并拒答
→ 第2轮仍不足：必须拒答，不允许继续改写
```

默认边界为最多2次检索、最多1次改写、总计5秒。判断结果是严格结构化对象，回答必须
至少选择一个支持Chunk，改写必须提供不同的新Query，拒答不得携带支持Chunk；任何
不存在于本轮候选中的引用都会被拒绝。每轮Trace保存Query、搜索状态、返回Chunk ID、
检索耗时、判断耗时、判断动作和理由。

当时的单元测试覆盖直接采用证据、改写后采用第二轮证据、改写后仍不足而拒答、首轮直接
拒答、虚构引用、超过改写预算、检索/判断依赖失败和总时间预算。这里的超时是调用边界
的协作式总预算检查，无法硬中断已阻塞的Backend或模型调用；在该第一小步检查点，
Trace也只随结果返回，尚未写入Agent Run/Step/Attempt。后续V2-6A接入见第15节。

因此在当时的第一小步检查点，本小模块标记为Verified（单元测试），V2-4D整体仍为
In Progress。后续步骤必须复用现有24个Case与真值，增加证据充分性判断评估字段，
同时报告无答案假阳性率、
有答案误拒答率、改写收益/伤害、检索轮数和端到端延迟；在这些证据产生前，不能声称
无答案问题已解决，也不能称完整Agentic RAG已验证。

## 11. V2-4D第二小步：真值隔离的离线评分

评分器复用原24个Case，但严格分离运行输入与离线真值：

```text
运行阶段：query + top_k + as_of_date → Bounded Retriever → Result + Trace
评分阶段：Result + Trace + expected/excluded truth → Case Score → Report
```

控制器不会收到`expected_chunk_ids`或`excluded_chunk_ids`，避免用答案指导证据选择或
Query改写。逐Case结果记录最终选择证据、各轮候选、状态、轮数、改写数和耗时；聚合
指标包括：

- 有答案接受率、证据完整且未选中排除Chunk的正确率、误拒答率；
- 无答案拒答率、假阳性率与系统错误率；
- 最终expected证据Recall和排除证据选中率；
- 改写触发率、改写收益率与改写伤害率；
- 平均检索/改写次数及端到端P50/P95。

固定24 Case的“全部拒答”反例用于验证指标制衡：无答案拒答率为1.0、假阳性率为0，
但20个有答案Case全部误拒答，整体正确率只有4/24。该结果不是候选策略基线，只证明
评分器能揭露单项指标投机。当前评分器为Verified（单元测试 + 固定集反例回归），尚未
调用真实判断Provider或保存V2-4D质量报告。

## 12. V2-4D第三小步：真实评估入口与安全门

真实评估入口已经串联：

```text
固定Case（全量或显式case-id子集）
→ Vector / Hybrid / Hybrid + Reranker Backend
→ search_policy（默认min_score=-1.0）
→ BoundedAgenticPolicyRetriever
→ Responses Evidence Assessment Provider
→ 真值隔离评分器
→ 版本化JSON报告
```

`min_score=-1.0`的目的是让充分性判断器看到本轮Top-K候选；Hybrid的RRF分数与
Reranker的Sigmoid logit都不是已校准答案概率，不能继续把`0.64`当作统一拒答门槛。

报告新增：Case数据集、政策语料与判断Prompt SHA-256；Embedding/Reranker/判断模型；
Top-K、候选数、RRF参数、检索/改写/时间预算；模型调用数与输入、输出和总Token；完整
逐Case评分与Trace。价格不硬编码，因此当前只采集Token，`cost_usd`保留为空并注明原因。

真实执行需要同时满足：

1. `RUN_AGENTIC_POLICY_EVALUATION=1`；
2. 命令行`--confirm-paid-model`；
3. 进程已注入`OPENAI_API_KEY`，其值不会进入报告。

`--case-id`可重复指定，用于在全量24 Case前运行少量有答案、多证据和无答案冒烟。
Mock端到端装配、筛选、未知Case前置失败、报告原子写入及三重安全门已经Verified
（单元测试）。

## 13. V2-4D真实固定集结果

最终报告为
`data/evaluation/reports/agentic_policy_vector_v2_4d_real_verified_2026-08-18.json`。
数据集、语料和Prompt均用SHA-256固定；检索策略为Vector，Top-K为5，最多检索2次、
改写1次，真实评估总预算30秒，判断输出最多生成2次以有界恢复无效JSON。

- 24/24 Case通过；20个有答案Case正确率1.0，4个无答案Case拒答率1.0；
- 无答案假阳性率、排除Chunk选择率、错误率和改写伤害率均为0；
- expected证据Recall为1.0；5个Case触发改写，1个产生可测收益；
- 共29次付费判断调用，输入42,379、输出1,845、合计44,224 Token；
- 端到端P50约1.66秒、P95约3.09秒；价格未硬编码，成本字段仍为空。

此前真实运行暴露并保留了时间语义误判、跨轮证据丢失、背景证据污染和JSON截断，最终
实现增加日期过滤保证、选择性证据携带与最终证据闭包、最小证据规则、简短结构化输出和
最多一次协议重试。历史失败报告属于诊断证据，不能与最终配置混算。多证据困难Case在
最终Prompt哈希下额外重复3次并3/3通过，但完整24题只运行一轮最终配置，因此不能宣称
多轮全量稳定性或生产准确率。V2-6A已将控制器接成显式可选API/Runtime复合Tool，
嵌套Trace可随Agent Step序列化到现有持久化结果，并以固定Mock控制器结果完成真实
PostgreSQL写入与回读，并在V2-6收口时通过真实模型应用冒烟；单次冒烟不证明重复稳定性，
总预算也不是驱动级硬超时。

## 14. V2-4E联合回归

V2-4E不增加第四种检索算法，而是把以下证据放进同一个可重复门禁：

1. 相同政策Case与语料SHA-256下，Vector、Hybrid和Hybrid + Reranker的质量签名与
   历史基线一致；延迟单独报告，不因机器环境变化做精确相等判断；
2. V2-4D最终报告保持24/24，无答案假阳性、排除证据选择、错误和改写伤害均为0；
3. Agent Evaluation v2的数据集和Prompt SHA-256与V2-3基线一致，8 Case重复3轮，
   24/24 case-run与三轮整轮通过率1.0，各确定性评分维度最低值均为1.0；
4. Token或价格缺失时保持未知，不把空值解释为零成本。

最终联合报告：
`data/evaluation/reports/v2_4e_joint_regression_2026-08-19.json`。五项门禁全部为真，
`overall_passed=true`。本轮检索热P95分别约为Vector 5.27ms、Hybrid 6.02ms、Reranked
461.29ms；Agent任务平均单Case约4.52秒。这些仅是本地单进程与固定合成集观测。

联合回归先后保留9/24与22/24两份失败诊断。前者定位到旧PostgreSQL持久卷没有自动
执行后来新增的004种子；后者定位到模型对真实已观察证据ID使用了非契约方括号格式。
最终Runtime只规范化本轮已观察ID的`[ id ]`与`[数据证据ID]id`语法，再执行原有
Grounding；虚构或未观察ID仍会失败。固定Case、真值和Agent Prompt均未修改。

## 15. V2-6A 显式应用接入

`POST /agent/runs`新增默认值为`standard`的`policy_retrieval_mode`。只有显式选择
`agentic`时，Runtime才向决策Provider暴露`search_policy_agentic`，并隐藏普通
`search_policy`；反向模式同样受Runtime白名单约束，不能依赖模型自觉遵守。

复合Tool内部继续由控制器负责最多2轮检索和1次语义改写；外层ToolExecutor只提供等待
超时，不重试整段复合Tool，避免重复检索和判断模型调用。逐轮Query、候选Chunk、携带
证据、判断动作、原因和耗时进入Tool结构化结果，再作为Agent Step结果返回与持久化。

2026-09-13验证：新增正常回答、两轮预算耗尽拒答、拒答措辞错误、虚构引用、依赖失败、
模式越权、分析日期不一致、外层等待超时、API链路和嵌套Trace Repository序列化测试；
默认全量为`316 passed, 8 skipped, 1 warning`，固定Mock控制器到真实PostgreSQL的Run/
Step/Attempt持久化测试为`2 passed`。本轮未调用真实模型，因此不能把V2-4D历史真实
评估直接说成新增应用链路的真实模型端到端验证。
