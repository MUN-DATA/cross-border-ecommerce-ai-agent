# Day 2：导入第一批测试数据

## 为什么需要测试数据

数据库结构只规定“数据应该怎样保存”。八张空表本身无法回答业务问题。

导入测试数据以后，我们才能练习：

- 查询商品和订单；
- 使用主键、外键和 JOIN 连接多张表；
- 计算平均评分和退款率；
- 分析差评是否与物流或质量问题相关；
- 为后续 Text-to-SQL 准备可验证的正确答案。

## 这批数据包含什么

`sql/002_seed_data.sql` 会导入：

| 数据 | 数量 |
|---|---:|
| 商品 | 6 |
| 客户 | 5 |
| 订单 | 8 |
| 订单明细 | 10 |
| 评论 | 6 |
| 退款 | 3 |
| 物流记录 | 7 |
| 客服工单 | 4 |

这批数据不是随机堆放的。它故意包含了一些可以分析的业务信号：

- `SKU-002` 便携榨汁杯存在漏水、电机故障和物流延迟；
- `SKU-004` 智能体脂秤存在测量不稳定和退款；
- 其他商品包含较正常的评分，可用于对比。

这些都是模拟数据，不能在简历中声称来自真实企业。

## 如何执行

在 DBeaver 中确认当前数据库：

```sql
SELECT current_database();
```

必须返回：

```text
agent_bi
```

然后执行完整脚本：

```text
sql/002_seed_data.sql
```

## 如何验证

执行：

```sql
SELECT 'products' AS table_name, COUNT(*) AS row_count FROM products
UNION ALL
SELECT 'customers', COUNT(*) FROM customers
UNION ALL
SELECT 'orders', COUNT(*) FROM orders
UNION ALL
SELECT 'order_items', COUNT(*) FROM order_items
UNION ALL
SELECT 'reviews', COUNT(*) FROM reviews
UNION ALL
SELECT 'refunds', COUNT(*) FROM refunds
UNION ALL
SELECT 'shipments', COUNT(*) FROM shipments
UNION ALL
SELECT 'support_tickets', COUNT(*) FROM support_tickets
ORDER BY table_name;
```

预期数量：

```text
customers          5
order_items       10
orders              8
products            6
refunds             3
reviews             6
shipments           7
support_tickets     4
```

## 为什么测试数据也放在 SQL 文件中

将测试数据保存成版本化脚本，能够：

- 在数据库被重建后重新生成相同的数据；
- 让测试和业务查询具有稳定、可重复的结果；
- 让 GitHub 访问者了解项目使用的数据；
- 明确区分模拟数据和真实企业数据。
