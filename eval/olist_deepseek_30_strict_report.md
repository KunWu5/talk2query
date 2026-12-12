# Olist 严格防泄露评测报告（DeepSeek 30 题）

> 严格正式成绩只统计新增 10 题；历史 20 题题源记录不完整，仅作诊断参考。

## 协议

| 项目 | 内容 |
|---|---|
| 模型 | `deepseek-chat`（OpenAI 兼容 API） |
| 题目 | 冻结清单 `eval/olist_30_freeze.json` |
| 参考 SQL | 冒烟 30/30 后冻结，SHA256 校验 |
| 模型可见内容 | 问题 + 表名/字段/类型/表关系 |
| 不注入 | 指标口径、业务规则、模板、示例、参考 SQL |
| 缓存 | 每次请求 `skip_cache=true` |
| 判定 | DuckDB 执行结果与参考 SQL 比对，数值容差 0.5% |
| 污染风险 | Olist 为公开数据，无法排除训练集污染 |

## 题源与题型分布

| 来源 | 题量 | 说明 |
|---|---:|---|
| 新增手工题 | 10 | 本地 Agent 对照 schema 手工编写；自包含，不依赖隐藏业务规则；未调用 LLM 出题或写参考 SQL |
| 历史仓库题 | 20 | 仓库原有评测集；逐题来源不完整，不计入正式成绩 |

| 题型 | 全部 | 新增 10 题 |
|---|---:|---:|
| 标量聚合 | 14 | 2 |
| 分组多行 | 2 | 1 |
| TopN / 分组排序 | 14 | 7 |

## 成绩

```text
严格正式成绩（新增 10 题）：9 / 10 = 90.0%
历史 20 题（诊断，不计入正式）：14 / 20
全部 30 题（诊断）：23 / 30 = 76.7%
```

## 失败分类（全部 30 题）

| 分类 | 数量 |
|---|---:|
| 选错表 | 0 |
| 口径错 | 3 |
| 聚合错 | 3 |
| 时间范围错 | 1 |
| 语法或执行失败 | 0 |

新增 10 题只失败 1 道：`low_review_payment`（聚合错）。

## 新增题失败案例

### low_review_payment

问题：取平均 review_score 最低的 10 个订单，按支付记录统计 order_payments.payment_value 的平均值。

错误：期望 280.1900，实际 1.0000

分类：聚合错

```sql
SELECT o."order_id", AVG(r."review_score") AS avg_review_score, AVG(p."payment_value") AS avg_payment_value FROM orders AS o JOIN order_reviews AS r ON o."order_id" = r."order_id" JOIN order_payments AS p ON o."order_id" = p."order_id" GROUP BY o."order_id" ORDER BY avg_review_score ASC LIMIT 10
```

## 说明

- 新增 10 题已改写为自包含问题，期望结果不依赖未提供的业务口径；
- 历史 20 题仍有部分依赖隐藏规则，因此只作诊断；
- 本次不是 28/30；28/30 是非严格 RAG 诊断版；
- 公开数据训练污染无法排除。
## 调优记录

```text
v3（当前正式）：新增 9/10，全部 23/30
v4 尝试：在严格提示词中追加“标量单行 / TopN 外层聚合 / 一对多先聚合”规则
结果：新增 8/10，全部 21/30，并出现 customers、monthly_2018 回归
处理：回退 v4，保留 v3 作为正式结果
```

结论：额外规则没有稳定收益，不能为了 10/10 继续加提示词；剩余失败保留为真实案例。
