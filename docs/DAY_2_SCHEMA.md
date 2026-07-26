# Day 2：第一版业务数据库设计

## 今天的目标

建立一套关系型业务数据模型，为后续的数据分析、Text-to-SQL、
RAG 和 Agent 工具调用提供数据基础。

这套数据库以后可以支持以下问题：

- 哪些商品的退款率最高？
- 低评分是否与物流延迟有关？
- 哪类问题产生的客服工单最多？
- 最近退款量上升主要由哪些商品贡献？

## 八张核心业务表

| 表名 | 作用 |
|---|---|
| `products` | 保存商品名称、SKU、类别和当前价格 |
| `customers` | 保存客户资料 |
| `orders` | 保存订单整体信息 |
| `order_items` | 保存一个订单中包含的具体商品 |
| `reviews` | 保存已购商品的评分和评论 |
| `refunds` | 保存某件已购商品的退款申请 |
| `shipments` | 保存订单的物流状态 |
| `support_tickets` | 保存客户提交的客服工单 |

## 表之间的关系

```text
customers 1 ──< orders 1 ──< order_items >── 1 products
    │               │              │
    │               │              ├──< reviews
    │               │              └──< refunds
    │               ├── 0..1 shipments
    └──< support_tickets >── 0..1 orders
```

其中：

- `1 ──<` 表示左边的一条记录可以对应右边的多条记录；
- `0..1` 表示可能没有对应记录，也可能最多有一条对应记录。

例如：

- 一个客户可以创建多个订单；
- 一个订单可以包含多个商品；
- 一个已购商品可以产生评论或退款记录；
- 一个订单可能还没有物流记录，也可能有一条物流记录。

## 需要理解的概念

### 主键 Primary Key

主键用于唯一标识表中的一条记录。

例如：

```text
products.product_id
```

每件商品都有不同的 `product_id`。

### 外键 Foreign Key

外键用于连接两张表。

例如：

```text
orders.customer_id
```

它指向 `customers.customer_id`，表示这个订单属于哪位客户。

### 约束 Constraint

约束用于阻止不合理或不合法的数据进入数据库。

例如：

```text
rating BETWEEN 1 AND 5
```

保证评分只能是 1 到 5。

### 索引 Index

索引可以帮助 PostgreSQL 更快地查找数据。

例如，我们以后经常按照下单时间查询订单，所以为：

```text
orders.order_date
```

建立了索引。

索引可以提高读取速度，但也会占用空间，并增加写入数据时的维护成本，
所以不是每个字段都需要索引。

### Migration 迁移文件

Migration 是按照版本保存的数据库变更脚本。

本项目的第一份迁移文件是：

```text
sql/001_init_schema.sql
```

它用于创建第一版数据库表、约束和索引。将 SQL 保存到项目中，可以：

- 在其他电脑上重新建立相同的数据库结构；
- 清楚记录数据库是如何逐步变化的；
- 将数据库设计与代码一起提交到 Git；
- 方便团队协作和问题排查。

## 为什么分成 `orders` 和 `order_items`

一个订单可能包含多个商品。

例如：

```text
订单 1001
├── 手机 × 1
├── 充电器 × 1
└── 手机壳 × 2
```

`orders` 保存订单层面的信息：

- 哪位客户下单；
- 下单时间；
- 订单状态；
- 订单总金额。

`order_items` 保存订单内每件商品的信息：

- 属于哪个订单；
- 购买了什么商品；
- 数量是多少；
- 成交单价是多少。

这样可以避免把多个商品硬塞进 `orders` 的一个字段中，也方便进行多表
JOIN 和商品级分析。

## 为什么 `order_items` 还要保存价格

`products.unit_price` 表示商品当前的目录价格。

`order_items.unit_price` 表示客户下单时实际支付的单价。

假设一件商品购买时是 100 元，后来涨价到 120 元。如果订单只读取
`products.unit_price`，历史订单金额也会错误地变成 120 元。

因此，订单明细必须保存交易发生时的实际价格。

## 如何执行建表脚本

在 DBeaver 中确认当前连接的是：

```text
agent_bi
```

然后执行：

```text
sql/001_init_schema.sql
```

## 如何验证建表结果

执行：

```sql
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
ORDER BY table_name;
```

预期看到以下八张业务表：

```text
customers
order_items
orders
products
refunds
reviews
shipments
support_tickets
```

如果能看到这八张表，就说明第一版数据库结构已经创建成功。
