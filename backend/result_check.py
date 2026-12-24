"""查询结果自检：用规则识别疑似口径/粒度/时间范围问题。

只标注、不阻断：返回 ``{"status": "ok" | "suspect", "reasons": [...]}``。
运行期没有标准答案，无法判定"答案对不对"，这里只覆盖能从问题与 SQL
的形态上确定的疑点（例如问标量却返回多行、问 2018 年却没有时间过滤）。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

# 问句是"要一个数"的结尾特征（去掉标点后匹配）。
SCALAR_SUFFIXES = (
    "是多少", "有多少", "几个", "是多少呢",
    "的平均值", "的总和", "的总数", "的总金额", "的占比", "的比例",
    "的差评率", "的取消率", "的平均分", "的平均支付金额", "的平均支付", "的准时交付率",
)
# 出现这些词说明问题本身在要分组/多行结果，不算标量题。
GROUP_WORDS = (
    "各", "每", "分别", "排行", "排名", "列表", "分布", "趋势",
    "谁", "哪个", "哪些", "列出", "前 ", "top ",
)
AGG_WORDS = (
    "平均", "均值", "占比", "比例", "百分比", "总和", "合计", "总计", "求和",
    "总数", "总额", "总量", "笔数", "件数", "人数", "差评率", "取消率",
    "准时交付率", "转化率", "复购率", "率是多少",
)
AGG_SQL_RE = re.compile(
    r"\b(sum|avg|count|min|max|stddev|median|quantile|percentile|approx_count_distinct)\s*\(",
    re.I,
)
YEAR_RE = re.compile(r"(20\d{2})\s*年")
TIME_SQL_RE = re.compile(
    r"timestamp|date_trunc|strftime|extract\s*\(|year\s*\(|month\s*\(|"
    r"between|order_purchase|order_delivered|order_approved|review_creation|"
    r"review_answer|shipping_limit|date|\d{4}-\d{2}-\d{2}",
    re.I,
)
# "按 products.product_category_name 统计" 这类写法表示按字段分组，不算标量题。
GROUP_BY_FIELD_RE = re.compile(r"按\s*[A-Za-z_][\w.]*\s*统计")
TOPN_RE = re.compile(
    r"(前\s*\d+|前\s*[一二三四五六七八九十]+|top\s*\d+|最高的?\s*\d+|最低的?\s*\d+|最大的?\s*\d+|最小的?\s*\d+)",
    re.I,
)
SORT_WORDS = ("排行", "排名", "最高", "最低", "最多", "最少", "top", "降序", "升序")
# 维度词 -> 在 SQL 中应当出现的字段/表名片段（任一命中即可）。
DIMENSIONS = [
    ("品类", ("品类", "类别", "category")),
    ("卖家", ("卖家", "商家", "seller")),
    ("州", ("州", "state")),
    ("支付方式", ("支付方式", "支付类型", "payment_type")),
    ("评价", ("评价", "评分", "review")),
    ("客户", ("客户", "顾客", "customer")),
    ("商品", ("商品", "产品", "product", "order_items", "item")),
    ("运费", ("运费", "freight")),
]


def _norm(text: str) -> str:
    return re.sub(r"[\s。？！?!.]+$", "", str(text or "").strip())


def _is_scalar(question: str) -> bool:
    q = _norm(question)
    if any(w in q for w in GROUP_WORDS) or GROUP_BY_FIELD_RE.search(q):
        return False
    return any(q.endswith(s) for s in SCALAR_SUFFIXES) or "是多少" in q or "有多少" in q


def check_result(question: str, sql: str, row_count: int) -> Dict[str, Any]:
    q = str(question or "").strip()
    s = str(sql or "")
    s_low = s.lower()
    reasons: List[Dict[str, str]] = []

    def add(rule: str, message: str) -> None:
        reasons.append({"rule": rule, "message": message})

    if row_count == 0:
        add("empty_result", "查询返回 0 行，请确认过滤条件或时间范围")

    if row_count > 1 and _is_scalar(q):
        add("scalar_multi_row", f"问题是在问一个数，但返回了 {row_count} 行，请确认聚合粒度")

    year = YEAR_RE.search(q)
    if year and not TIME_SQL_RE.search(s):
        add("time_filter_missing", f"问题提到 {year.group(1)} 年，但 SQL 没有时间过滤")

    if any(w in q for w in AGG_WORDS) and not AGG_SQL_RE.search(s):
        add("aggregation_missing", "问题含聚合意图（平均/占比/总和等），但 SQL 没有聚合函数")

    q_low = q.lower()
    for name, tokens in DIMENSIONS:
        # 问题里明确说"不含/不包含/排除"的维度不算缺失。
        if any(neg in q for neg in (f"不含{name}", f"不包含{name}", f"排除{name}", f"除去{name}", f"不算{name}")):
            continue
        if any(t in q_low for t in tokens) and not any(t in s_low for t in tokens):
            add("dimension_missing", f"问题提到“{name}”，但 SQL 没有使用对应字段")
            break

    if TOPN_RE.search(q) and "limit" not in s_low:
        add("topn_limit_missing", "问题要求前 N 条，但 SQL 没有 LIMIT")

    if any(w in q_low for w in SORT_WORDS) and "order by" not in s_low:
        add("order_missing", "问题含排序意图，但 SQL 没有 ORDER BY")

    return {"status": "suspect" if reasons else "ok", "reasons": reasons}
