# Olist 严格防泄露评测报告（Qwen-Plus 50 题）

> 交叉模型复跑，不是第三方独立盲测；严格正式成绩只统计新增 30 题。

## 基本信息

| 项目 | 内容 |
|---|---|
| 模型 | `qwen-plus`（阿里云百炼 / DashScope OpenAI 兼容 API） |
| 评测时间 | 2026-12-15 |
| 题目 | `eval/olist_50_freeze.json` 同一份冻结题集 |
| 模型可见内容 | 问题 + 表名/字段/类型/表关系 |
| 不注入 | 指标口径、业务规则、模板、示例、参考 SQL |
| 缓存 | 每次请求 `skip_cache=true` |
| 判定 | DuckDB 执行结果与参考 SQL 比对，数值容差 0.5% |
| 污染风险 | Olist 为公开数据，无法排除训练集污染 |

## 成绩

```text
严格正式成绩（新增 30 题）：27 / 30 = 90.0%
历史 20 题（诊断，不计入正式）：6 / 20
全部 50 题（诊断）：33 / 50 = 66.0%
```

## 失败分类（全部 50 题）

| 分类 | 数量 |
|---|---:|
| 选错表 | 0 |
| 口径错 | 7 |
| 聚合错 | 9 |
| 时间范围错 | 1 |
| 语法或执行失败 | 0 |

其中正式 30 题失败 3 道，均为结果没有返回数值指标：`top_orders`、`state_avg_order`、`top_products_items`。

## 正式题失败案例

### top_orders

问题：按订单汇总 order_payments.payment_value，列出支付金额最高的 10 个订单。

错误：答案没有数值

分类：聚合错

```sql
SELECT "order_id" FROM "order_payments" GROUP BY "order_id" ORDER BY SUM("payment_value") DESC LIMIT 10
```

### state_avg_order

问题：按客户州统计每个订单支付金额的平均值：先按 order_id 汇总 order_payments.payment_value，再按州求平均，列出平均值最高的州。

错误：答案没有数值

分类：聚合错

```sql
SELECT "customer_state" FROM (SELECT c."customer_state", AVG(op."payment_value") AS avg_payment FROM customers AS c JOIN orders AS o ON c."customer_id" = o."customer_id" JOIN order_payments AS op ON o."order_id" = op."order_id" GROUP BY c."customer_state" ORDER BY avg_payment DESC LIMIT 1)
```

### top_products_items

问题：按 order_items 行数统计，列出前 10 个 product_id。

错误：答案没有数值

分类：聚合错

```sql
SELECT "product_id" FROM "order_items" GROUP BY "product_id" ORDER BY COUNT(*) DESC LIMIT 10
```

## 与 DeepSeek 的差异

- DeepSeek 正式成绩 29/30；Qwen-Plus 正式成绩 27/30。
- DeepSeek 在 `low_review_payment` 失败；Qwen-Plus 通过该题，但在 3 道结果形态题上失败。
- 两套结果均来自同一冻结题集、同一严格提示词模式、关闭缓存。

## 说明

- 这是交叉模型复跑，不是第三方独立盲测；执行方仍可接触参考答案；
- 公开数据训练污染无法排除；
- 本次没有覆盖 DeepSeek 报告，也没有修改冻结题和参考 SQL。
