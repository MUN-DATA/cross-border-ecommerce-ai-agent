# V2-4 政策检索评估契约

> 当前状态：V2-4A/B/C Verified（确定性单元测试 + 固定合成集真实本地模型）
> 当前策略：纯向量、BM25 + Vector + RRF、Hybrid + Cross-Encoder Reranker
> 不包含：证据充分性门控、查询改写、Agentic RAG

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
