# Olist 严格防泄露评测报告（DeepSeek 30 题）

> 本报告只把**新增 10 题**作为正式成绩；历史 20 题题源记录不完整，仅作诊断参考。

## 协议

| 项目 | 内容 |
|---|---|
| 模型 | `deepseek-chat`（OpenAI 兼容 API） |
| 题目 | 冻结清单 `eval/olist_30_freeze.json` |
| 参考 SQL | 冒烟 30/30 通过后冻结，SHA256 校验 |
| 模型可见内容 | 问题 + 表名/字段/类型/表关系 |
| 不注入 | 指标口径、规则、模板、示例、参考 SQL |
| 缓存 | 每次请求 `skip_cache=true`，不读取也不写入 |
| 判定 | DuckDB 执行结果与参考 SQL 比对，数值容差 0.5% |
| 污染风险 | Olist 为公开数据，无法排除训练集污染 |

## 题源与题型分布

| 来源 | 题量 | 说明 |
|---|---:|---|
| 新增手工题 | 10 | 本地 Agent 对照 schema 手工编写；未调用 LLM 出题或写参考 SQL |
| 历史仓库题 | 20 | 仓库原有评测集；逐题作者/来源记录不完整，不计入严格正式成绩 |

| 题型 | 全部 | 新增 10 题 |
|---|---:|---:|
| 标量聚合 | 14 | 2 |
| 分组多行 | 2 | 1 |
| TopN / 分组排序 | 14 | 7 |

## 成绩

```text
严格正式成绩（新增 10 题）：6 / 10 = 60.0%
历史 20 题（诊断，不计入正式）：13 / 20
全部 30 题（诊断）：19 / 30 = 63.3%
```

## 失败分类（全部 30 题）

| 分类 | 数量 |
|---|---:|
| 选错表 | 0 |
| 口径错 | 7 |
| 聚合错 | 2 |
| 时间范围错 | 2 |
| 语法或执行失败 | 0 |

新增 10 题失败 4 道：`monthly_2018`（时间范围错）、`top_states_2018h1`（口径错）、`state_avg_order`（聚合错）、`low_review_payment`（口径错）。

## 新增题真实失败案例

### monthly_2018

问题：2018 年各月的有效订单数和销售额分别是多少？

错误：返回 1000 行，期望 10 行

分类：时间范围错

```sql
SELECT CAST(o."order_purchase_timestamp" AS TEXT) AS "month", COUNT(DISTINCT o."order_id") AS "valid_order_count", SUM(oi."price") AS "sales_amount" FROM orders AS o JOIN order_items AS oi ON o."order_id" = oi."order_id" WHERE o."order_status" = 'delivered' AND o."order_purchase_timestamp" >= '2018-01-01' AND o."order_purchase_timestamp" < '2019-01-01' GROUP BY CAST(o."order_purchase_timestamp" AS TEXT) ORDER BY "month"
```

### top_states_2018h1

问题：2018 年上半年销售额最高的 5 个州是哪些？

错误：期望 sp / 2547649.7600，实际 {'customer_state': 'SP', 'total_sales': 2252679.5499997083} / 2252679.5500

分类：口径错

```sql
SELECT c."customer_state", SUM(oi."price") AS total_sales FROM orders AS o JOIN customers AS c ON o."customer_id" = c."customer_id" JOIN order_items AS oi ON o."order_id" = oi."order_id" WHERE o."order_purchase_timestamp" >= '2018-01-01' AND o."order_purchase_timestamp" < '2018-07-01' GROUP BY c."customer_state" ORDER BY total_sales DESC LIMIT 5
```

### state_avg_order

问题：各州客户的平均订单金额是多少？

错误：期望 pb / 264.6300，实际 {'customer_state': 'PB', 'avg_order_amount': 248.3258245614034} / 248.3258

分类：聚合错

```sql
SELECT "customers"."customer_state", AVG("order_payments"."payment_value") AS "avg_order_amount" FROM "customers" JOIN "orders" ON "customers"."customer_id" = "orders"."customer_id" JOIN "order_payments" ON "orders"."order_id" = "order_payments"."order_id" GROUP BY "customers"."customer_state"
```

### low_review_payment

问题：评价分最低的 10 个订单，平均支付金额是多少？

错误：期望 136.5700，实际 235.2160

分类：口径错

```sql
SELECT AVG("order_payments"."payment_value") FROM "order_reviews" JOIN "order_payments" ON "order_reviews"."order_id" = "order_payments"."order_id" WHERE "order_reviews"."order_id" IN (SELECT "order_id" FROM "order_reviews" ORDER BY "review_score" ASC LIMIT 10)
```

## 结论

```text
严格模式下，新增题正式成绩为 6/10，不能使用此前 28/30 作为正式防泄露成绩。
28/30 是非严格 RAG 提示词下的内部诊断结果，仅保留作对比。
```
