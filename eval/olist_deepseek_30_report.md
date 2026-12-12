> 诊断版（非严格防泄露）：本报告使用 RAG 提示词且未禁用缓存。  
> 严格正式成绩见 `eval/olist_deepseek_30_strict_report.md`；正式成绩只统计新增 10 题。

# Olist 真实模型评测报告（DeepSeek 30 题）

## 基本信息

| 项目 | 内容 |
|---|---|
| 模型 | `deepseek-chat` |
| 调用方式 | OpenAI 兼容 API（`https://api.deepseek.com/v1`） |
| 评测时间 | 2026-12-11 |
| 数据集 | Olist Brazilian E-Commerce |
| 题量 | 30 |
| 判定方式 | 生成 SQL 在 DuckDB 执行，与参考 SQL 执行结果比对 |
| 数值容差 | 0.5%（部分比例题按用例设置） |
| 参考 SQL 冒烟 | 30/30 通过 |

> 这是真实模型 API 的结果，不是规则适配器的模板匹配结果。  
> 规则适配器的 60 题成绩与本次评测口径不同，不能混用。

## 总体结果

```text
通过：28 / 30
执行准确率：93.33%
```

## 失败分类

| 分类 | 数量 |
|---|---:|
| 选错表 | 0 |
| 口径错 | 1 |
| 聚合错 | 0 |
| 时间范围错 | 1 |
| 语法或执行失败 | 0 |

## 失败案例

### 1. monthly_2018

问题：

```text
2018 年各月的有效订单数和销售额分别是多少？
```

错误：

```text
返回 9 行，期望 10 行
```

生成 SQL：

```sql
SELECT DATE_TRUNC('MONTH', o."order_purchase_timestamp") AS 月份,
       COUNT(DISTINCT o."order_id") AS 有效订单数,
       SUM(p.payment_value) AS 销售额
FROM orders AS o
JOIN order_payments AS p ON o."order_id" = p."order_id"
WHERE NOT o."order_status" IN ('canceled', 'unavailable')
  AND o."order_purchase_timestamp" >= '2018-01-01'
  AND o."order_purchase_timestamp" < '2019-01-01'
GROUP BY DATE_TRUNC('MONTH', o."order_purchase_timestamp")
ORDER BY 月份
```

归因：

```text
时间范围错：返回月份数量与参考结果不一致，少了一个月。
```

### 2. low_review_payment

问题：

```text
评价分最低的 10 个订单，平均支付金额是多少？
```

错误：

```text
期望 149.9300，实际 173.1120
```

生成 SQL：

```sql
WITH order_review_agg AS (
  SELECT "order_id", AVG("review_score") AS "平均评分"
  FROM "order_reviews"
  GROUP BY "order_id"
),
order_payment_agg AS (
  SELECT "order_id", SUM("payment_value") AS "支付金额"
  FROM "order_payments"
  GROUP BY "order_id"
),
lowest_orders AS (
  SELECT r."order_id", r."平均评分"
  FROM order_review_agg AS r
  JOIN "orders" AS o ON o."order_id" = r."order_id"
  WHERE NOT o."order_status" IN ('canceled', 'unavailable')
  ORDER BY r."平均评分" ASC
  LIMIT 10
)
SELECT AVG(p."支付金额") AS "平均支付金额"
FROM lowest_orders
```

归因：

```text
口径错：参考口径按支付记录计算平均支付金额；
生成 SQL 先按订单汇总支付金额，再对订单平均值求平均，口径不同。
```

## 证据文件

```text
eval/olist_deepseek_30_result.json
```

结果文件包含：

```text
题量、通过数、执行准确率
五类失败计数
每道题的 PASS / FAIL
生成的 SQL
期望值与实际值
```

## 说明

- 本次使用 DeepSeek API，属于真实模型评测，但不是本地开源模型。
- 任务书原要求为本地 Qwen2.5-Coder-7B；本机 6 GB 显存无法稳定运行，因此改用 DeepSeek API 先完成真实模型证据。
- 如果后续有 T4 环境，可用同一套 30 题和判定脚本复跑 Qwen 7B，并在报告中替换模型信息。
- 本次结果不包含规则适配器 60 题成绩。
