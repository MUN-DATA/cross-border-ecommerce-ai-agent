# V2 电商运营风险调查任务契约

> 状态：Verified（数据真值、受控Tool、双Grounding与固定合成集真实模型回归边界）
> 适用阶段：V2-0 至 V2-3
> 最后更新：2026-09-13

## 1. 契约目的

本契约把 V2 主任务的业务含义、输入输出、证据和失败语义固定下来，使合成数据、
Repository SQL、受控 SQL Tool、Agent Prompt、Grounding 和 Evaluation 使用同一套
口径。当前实现与验证边界以项目总纲和版本化评估报告为准；本契约本身仍是设计约束，
不能单独作为功能完成证据。

V2 唯一主任务：

> 分析 SKU-001 最近 30 天退款率上升的原因，结合差评内容和当前有效的平台售后政策给出可验证的运营建议。

任务目标不是生成一段看似合理的文本，而是回答以下五个可验证问题：

1. 当前窗口退款申请率是多少；
2. 相比前一窗口变化多少；
3. 哪些退款原因和差评主题与异常同时出现；
4. 分析日期当天有哪些有效政策可以支持处理建议；
5. 哪些结论证据充分，哪些只能作为待调查线索。

## 2. 当前能力与 V2 规划边界

当前已经验证：

- `get_product_risk` 返回商品累计销售、评分和退款指标；
- `search_policy` 返回带 `chunk_id` 的普通 RAG 检索证据；
- Runtime 可选择 Tool、有限重试、阻止重复调用并验证政策引用；
- Evaluation v1 可检查 Tool、关键参数和政策 `chunk_id`。

V2 尚未实现：

- 两个 30 天窗口的趋势比较；
- 按 SKU 查询退款原因和差评证据；
- 数据证据 ID 与数据引用校验；
- 政策生效时间过滤；
- 业务指标正确性、证据覆盖率和拒答正确性评估。

V2 新工具仍是开发者预定义语义和 SQL 的 Controlled SQL Analytics Tool，不生成任意
SQL，不得称为 Safe Text-to-SQL。

## 3. 名词与时间口径

### 3.1 分析日期与时区

- 业务时区固定为 `Asia/Shanghai`；当前 Demo 不支持用户自由指定时区；
- `as_of_date` 是分析所依据的业务日期，格式为 `YYYY-MM-DD`；
- Runtime 每次 Run 只解析一次分析日期，后续所有 Tool 使用同一个显式值；
- 离线 Evaluation 必须在 Case 中固定 `as_of_date`，不能使用运行机器的当天日期；
- 若 API 未传分析日期，未来实现可在 Run 创建时解析业务当天，但必须把解析结果写入
  State 和 Trace，不能让不同 Tool 各自调用系统时间。

### 3.2 当前窗口与对照窗口

设 `as_of_date = D`、`window_days = N`，日期边界统一转换为业务时区零点，并使用左闭
右开区间：

```text
current_window  = [D-(N-1) 00:00, D+1 00:00)
previous_window = [D-(2N-1) 00:00, D-(N-1) 00:00)
```

当 `N=30` 时，两个窗口各包含 30 个完整业务日。SQL 不使用数据库服务器的隐式
`CURRENT_DATE`，避免测试结果随运行日期漂移。

### 3.3 退款率

V2 使用以下运营口径：

```text
refund_request_line_rate_percent
= 100 × 当期发生退款申请的去重商品行数 / 当期成交商品行数
```

具体规则：

- 分母按 `orders.order_date` 落入窗口统计 `order_items`；
- 只纳入 `order_status IN ('delivered', 'refunded')` 的订单；
- 一个 `order_item_id` 计一个商品行，不按 `quantity` 展开；
- 分子是分母商品行中、`refunds.requested_at` 也落入同一窗口且至少出现一次退款申请的
  去重 `order_item_id`；因此同一商品行的多次申请不会重复增加趋势分子；
- 所有退款申请状态都计入风险信号；这是“退款申请率”，不是“成功退款率”；
- 结果保留两位小数；分母为零时不返回 `0%`，而是标记数据不足；
- 该指标不是退款金额率，也不是严格订单 Cohort 退款率。两种扩展口径应另设字段，
  不得混用同一个名称。

这一口径适合当前运营监控 Demo，但会漏掉下单窗口结束后才提交的跨期退款，且最新
窗口可能尚未充分成熟。最终答案必须把它表述为运营风险指标，不能把它解释为严格
因果概率。

### 3.4 趋势变化

```text
rate_change_percentage_points = current_rate - previous_rate
```

- 大于 `0`：`increased`；
- 等于 `0`：`unchanged`；
- 小于 `0`：`decreased`；
- 使用“上升 X 个百分点”，不能把百分点误写成百分比涨幅；
- 当前窗口和对照窗口的成交商品行数都至少为 `10`，才允许判断趋势；该阈值是合成
  Portfolio 数据的最小保护线，不代表真实生产统计标准。

### 3.5 原因与关联信号

V2 不执行因果推断。退款原因分布和低评分评论只能支持：

- “主要退款申请原因是……”；
- “差评中同时出现……信号”；
- “两类证据共同指向需要优先调查……”；

不能仅凭同期数据写“某缺陷导致退款率上升”。若需要因果结论，应另行设计实验、
Cohort、对照组或统计模型，不属于 V2 MVP。

## 4. V2 受控 SQL Tool 契约

当前工具名：`analyze_product_operations`

职责：一次返回完成运营风险调查所需的结构化业务数据，不检索政策、不生成自然语言
建议、不执行任意 SQL。

### 4.1 输入

```json
{
  "sku": "SKU-001",
  "window_days": 30,
  "as_of_date": "2026-08-14"
}
```

约束：

- `sku`：去除首尾空格后长度 1–50，按产品表唯一 SKU 精确匹配；
- `window_days`：第一版默认并只允许 `30`；形成稳定基线后再评估是否开放 7–90；
- `as_of_date`：必填 ISO 日期，不能晚于 Runtime 解析出的业务当天；
- 拒绝所有未声明字段。

### 4.2 输出状态

```text
success            数据足以比较趋势并返回证据
insufficient_data  找到 SKU，但至少一个窗口分母不足
not_found          SKU 不存在
error              数据库依赖不可用或结果不符合契约
```

`database_unavailable` 可以有限重试；`product_not_found`、`insufficient_history` 和参数
错误不可自动重试。

成功结果同时返回 `evidence_quality`：`sufficient` 表示趋势以及至少一种原因/评论信号
可引用，`partial` 表示趋势可计算但原因证据不足。它不改变 Tool 的成功状态，只约束
最终答案必须披露的限制。

### 4.3 成功输出的最小字段

```json
{
  "status": "success",
  "evidence_quality": "sufficient",
  "scope": {
    "sku": "SKU-001",
    "product_name": "无线蓝牙耳机",
    "timezone": "Asia/Shanghai",
    "as_of_date": "2026-08-14",
    "window_days": 30
  },
  "current_period": {
    "start_date": "2026-07-16",
    "end_date": "2026-08-14",
    "eligible_order_line_count": 10,
    "refund_request_line_count": 4,
    "refund_request_line_rate_percent": "40.00"
  },
  "previous_period": {
    "start_date": "2026-06-16",
    "end_date": "2026-07-15",
    "eligible_order_line_count": 10,
    "refund_request_line_count": 1,
    "refund_request_line_rate_percent": "10.00"
  },
  "trend": {
    "direction": "increased",
    "rate_change_percentage_points": "30.00"
  },
  "refund_reason_breakdown": [],
  "negative_review_evidence": [],
  "evidence": [
    {
      "evidence_id": "data:product-operations:SKU-001:2026-08-14:trend",
      "evidence_type": "metric",
      "source": "synthetic-postgresql"
    }
  ]
}
```

上例的窗口指标与当前固定合成真值一致；完整原因、评论顺序和排除项仍以版本化真值集
`data/evaluation/product_operations_truth_cases.json` 为准。

退款原因至少包含 `reason`、`refund_record_count`、`share_percent`；这里按退款申请记录
统计占比，与趋势指标的去重商品行分子严格区分。结果按数量降序、原因编码升序形成
稳定顺序。差评证据只返回当前窗口内目标 SKU、`rating <= 2` 的必要字段，
包括 `review_id`、评分、文本和日期；默认最多 5 条，按评分升序、日期降序、ID 升序。

## 5. 证据契约

### 5.1 数据证据 ID

数据证据 ID 必须由确定性字段构造，重复运行不能随机变化：

```text
data:product-operations:{SKU}:{as_of_date}:trend
data:product-operations:{SKU}:{as_of_date}:refund-reason:{reason}
data:review:{review_id}
```

每条证据包含：

- `evidence_id`；
- `evidence_type`：`metric`、`refund_reason` 或 `review`；
- 支持该证据的结构化字段；
- 数据窗口或事件时间；
- `source="synthetic-postgresql"`。

最终回答的数据结论使用 `[data:...]` 引用。Grounding Validator 只允许引用本次
Observation 返回的 ID。

### 5.2 政策证据

政策文档当前已增加：

- `platform`；
- `policy_version`；
- `effective_from`；
- `effective_to`，长期有效时允许为 `null`；
- `source` 和合成数据声明。

政策只有在以下条件成立时才可作为当前证据：

```text
effective_from <= as_of_date
and (effective_to is null or as_of_date <= effective_to)
```

政策引用继续使用检索返回的精确 `chunk_id`，例如
`[marketplace-after-sales-v1#quality-defect]`。政策有效性过滤应发生在候选证据进入
Agent Context 之前，不能只靠 Prompt 提醒模型。

### 5.3 最小证据覆盖

一份完整回答至少需要：

- 趋势结论引用 1 条趋势数据证据；
- 每个主要风险信号引用相应退款原因或评论证据；
- 每个政策主张引用至少 1 条当前有效政策证据；
- 没有证据的建议必须明确标注为“建议进一步核查”，不能包装成已证实事实。

## 6. 最终答案契约

最终答案使用固定五段结构，第一版允许仍以文本返回，暂不强制重写整个
`AgentFinalAnswer` 数据模型：

1. `结论`：是否上升、上升多少个百分点；
2. `主要信号`：退款原因和差评中的一致/不一致信号；
3. `政策依据`：仅引用分析日期有效的政策；
4. `运营建议`：按证据强弱给出可执行动作；
5. `限制`：样本不足、跨期退款、政策缺失或只能说明相关性等边界。

禁止：

- 编造 SQL 数字、评论或政策；
- 把“百分点”写成“百分比增长”；
- 把退款申请率写成成功退款率；
- 把同期关联直接写成因果关系；
- 引用其他 Run、过期政策或未进入 Observation 的证据。

## 7. 拒答、降级与错误语义

| 条件 | Tool/Runtime 行为 | 最终回答边界 |
|---|---|---|
| SKU 不存在 | `not_found/product_not_found`，不重试 | 不生成商品风险结论 |
| 任一窗口成交商品行少于 10 | `insufficient_data/insufficient_history`，不重试 | 可报告已有数据，但不得判断趋势和原因 |
| 趋势可算但无退款原因或差评 | `success` + `evidence_quality=partial` | 报告趋势，明确原因证据不足 |
| 无当前有效政策 | RAG `no_results`，允许一次有界改写 | 不给具体政策结论，保留数据分析和人工核查建议 |
| 引用了未知/过期证据 | Grounding 失败 | Run 不得标记为正常完成 |
| PostgreSQL 不可用 | 有限重试后 `error` | 核心数据任务失败，不由模型猜测 |
| 检索服务不可用 | 有限重试后记录依赖失败 | 可返回带限制的数据分析，但不得生成政策主张 |
| 模型不可用 | `decision_unavailable` | 失败并保留完整 Trace |

“没有证据”和“依赖发生故障”必须使用不同错误码，前者是正常业务结果，后者是系统
可靠性问题。

## 8. Evaluation v2 验收映射

固定 Case 至少覆盖：

1. 退款申请率明确上升，原因和政策证据充分；
2. 退款申请率下降或不变；
3. SKU 不存在；
4. 当前窗口样本不足；
5. 前一窗口样本不足；
6. 有趋势但无原因证据；
7. 有数据但没有当前有效政策；
8. 模型漏引数据证据；
9. 模型伪造数据或政策引用；
10. Tool 参数中的 SKU、窗口或分析日期错误；
11. PostgreSQL 临时错误后恢复和达到重试上限；
12. 相同任务多次真实模型运行的稳定性。

核心评分：

- Tool 选择与参数正确率；
- 当前/对照窗口及退款申请率的精确值正确率；
- 趋势方向和百分点差正确率；
- 数据证据引用合法率与核心结论覆盖率；
- 当前有效政策引用准确率；
- 证据不足拒答正确率；
- 任务完成率、重试恢复率、延迟和成本；
- 多次运行通过率与失败类型分布。

## 9. 最小实现顺序

```text
固定合成数据与手算真值
→ Repository SQL
→ analyze_product_operations Tool Schema
→ Mock 单元测试
→ 真实 PostgreSQL 集成测试
→ 数据证据引用校验
→ 政策有效期过滤
→ Agent 联合任务
→ Evaluation v2
```

不得先让模型自由总结大量数据库行，再反向补指标口径；业务真值必须先于生成层。

## 10. 面试表达

当前实现边界：

> V2 已完成运营风险调查任务契约、固定数据真值、受控 SQL Repository、
> `analyze_product_operations` Tool 及数据/政策 Grounding。Tool 已注册到应用 Agent，
> 稳定数据证据、政策生效期过滤、同一分析日期和固定答案结构均在单元/API 隔离及
> Compose 隔离集成边界内验证。Evaluation v2 的确定性评分、首批正常/拒答固定Case
> 和重复运行报告入口已实现并通过单元测试；8条固定Case已覆盖上升联合任务、下降、
> 不变、原因证据不足、前/当前窗口样本不足、SKU不存在和无有效政策，依赖失败由确定性
> 故障夹具覆盖。Grounding已强制对应拒答/降级表述。新增SKU-007至SKU-010已通过隔离
> 应用Registry→Tool→真实PostgreSQL验证且种子重复执行幂等；8条固定Case已使用真实
> OpenAI、PostgreSQL与Embedding重复3轮，24/24 case-run通过，平均单案例约4.04秒。
> 该结果只适用于固定合成集且尚未采集Token/成本；V2-3在此边界内为Verified。

验证后：

> 我把累计商品风险查询升级为两个 30 天窗口的受控 SQL 调查 Tool，用确定性数据证据
> ID 和有效政策引用约束 Agent 输出，并通过固定真值集评估数字、Tool、引用和拒答。
