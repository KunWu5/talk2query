"""可插拔 LLM 适配器。

默认使用 RuleBasedAdapter（无需 API Key，便于本地演示与评测）。
设置 LLM_PROVIDER=openai 并配置 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL 后，
切换为 OpenAI 兼容接口。
"""
from __future__ import annotations

import json
import os
import re
from typing import Dict, List

from .env import load_env
from .knowledge import SCHEMA
from .schema_loader import build_sql_system_prompt, templates

load_env()
SQL_SYSTEM = build_sql_system_prompt()

SUMMARY_SYSTEM = (
    "你是数据分析师。用 2-3 句简洁中文总结查询结果，不要逐行复述所有数据。"
    "只引用查询结果中出现的行名、字段名和数值，不得改名、合并、拆分或新增分类。"
    "重点说明：最高/最低项、差距、集中度、异常或空值。"
    "不要输出结果中不存在的数字，不要用「约」改写精确数字。"
    "如果数据不足以判断趋势，就只说事实。"
)


def build_sql_prompt(question: str, docs: List[Dict[str, str]]) -> str:
    refs = "\n".join(f"[{d['type']}] {d['title']}: {d['text']}" for d in docs)
    return f"用户问题：{question}\n\n检索到的资料：\n{refs}\n\n{SCHEMA}\n\n请输出 SQL："


class RuleBasedAdapter:
    """规则版：覆盖常见问法，保证项目零配置可运行。"""

    def generate_sql(self, question: str, docs: List[Dict[str, str]] = None) -> str:
        for item in templates():
            if re.search(item["pattern"], question, flags=re.I):
                return item["sql"].strip()
        raise ValueError("规则版未匹配到模板，请在 backend/schema.yaml 的 templates 中补充")

    def generate_summary(self, question: str, sql: str, rows: List[Dict]) -> str:
        return (
            f"共返回 {len(rows)} 行结果。查询已通过只读 SQL 校验并在服务端执行。"
            "如 SQL 中包含区域去空格合并，统计口径已将「西 区」并入「西区」。"
        )


class OpenAICompatibleAdapter:
    """OpenAI 兼容接口适配器，用于接入自己的模型服务。"""

    def __init__(self) -> None:
        import httpx  # 延迟导入，规则版无需该依赖
        self.base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.credential = os.getenv("LLM_API_KEY", "")
        self.model = os.getenv("LLM_MODEL", "gpt-4o-mini")
        trust_env = os.getenv("LLM_TRUST_ENV", "true").lower() not in ("0", "false", "no")
        self.client = httpx.Client(timeout=60, trust_env=trust_env)

    def _chat(self, system: str, user: str, temperature: float = 0.2) -> str:
        resp = self.client.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.credential}"},
            json={
                "model": self.model,
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}],
                "temperature": temperature,
            },
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"].strip()

    def generate_sql(self, question: str, docs: List[Dict[str, str]] = None) -> str:
        return self._chat(SQL_SYSTEM, build_sql_prompt(question, docs or []))

    def generate_summary(self, question: str, sql: str, rows: List[Dict]) -> str:
        sample_rows = rows[:50]
        lines = []
        for i, row in enumerate(sample_rows, 1):
            pairs = ", ".join(f"{k}={v}" for k, v in row.items())
            lines.append(f"{i}. {pairs}")
        sample = "\n".join(lines)
        truncated = "" if len(rows) <= len(sample_rows) else f"（仅展示前 {len(sample_rows)} 行）"
        user = (
            f"用户问题：{question}\nSQL：{sql}\n"
            f"查询结果共 {len(rows)} 行{truncated}：\n{sample}\n\n"
            "请用 2-3 句话总结趋势、差距和异常，不要逐行复述所有数据："
        )
        return self._chat(SUMMARY_SYSTEM, user, temperature=0.0)


def create_adapter():
    provider = os.getenv("LLM_PROVIDER", "rule").lower()
    if provider == "openai":
        return OpenAICompatibleAdapter()
    return RuleBasedAdapter()
