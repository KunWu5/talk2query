"""可插拔 LLM 适配器。

默认使用 RuleBasedAdapter（无需 API Key，便于本地演示与评测）。
设置 LLM_PROVIDER=openai 并配置 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL 后，
切换为 OpenAI 兼容接口。
"""
from __future__ import annotations

import json
import os
import re
import threading
from typing import Dict, List

from .env import load_env
from .schema_loader import build_sql_system_prompt, build_schema_prompt, templates

load_env()

SUMMARY_SYSTEM = (
    "你是数据分析师。请基于查询结果输出简洁、可核验的中文解读，严格使用以下三段格式：\n"
    "事实：指出最高/最低项、差距、集中度、异常或空值，必须引用结果中的字段名和数值；"
    "不要逐行复述所有数据，不要输出结果中不存在的数字，不要用「约」改写精确数字。\n"
    "业务发现：不要复述事实，也不要把最高/最低项换个说法。必须基于结果指出至少一个"
    "对业务有决策意义的发现，例如收入/客户/供给高度集中、结构差异、异常、效率差异或风险信号；"
    "说明它意味着什么、应该优先关注哪个对象或哪类问题；"
    "只能使用结果中的字段和指标，不得编造外部原因、行业背景或未提供的指标；"
    "使用「说明/可能/建议进一步验证」等措辞；如果结果只够陈述事实，明确说"
    "「仅凭当前结果只能判断……」，不要硬编业务结论。\n"
    "验证建议：指出还需要补充哪些数据、指标或分析来确认判断；如果结果不足以支持业务判断，"
    "明确说明缺少什么，不要强行解释。\n"
    "如果查询结果只有 1 行，直接陈述该行的维度和指标值，不要说最高/最低、差距或占比。\n"
    "不要输出三段以外的内容。"
)


def build_sql_prompt(question: str, docs: List[Dict[str, str]],
                     context: List[Dict[str, str]] | None = None,
                     strict: bool = False) -> str:
    refs = "\n".join(f"[{d['type']}] {d['title']}: {d['text']}" for d in docs)
    history = ""
    if context:
        parts = []
        for i, turn in enumerate(context[-3:], 1):
            parts.append(
                f"第{i}轮问题：{turn.get('question', '')}\n"
                f"第{i}轮 SQL：{turn.get('sql', '')}"
            )
        history = (
            "\n\n对话历史（越靠后越新）：\n" + "\n\n".join(parts) +
            "\n\n请把当前问题当作追问来理解：如果当前问题省略了维度、筛选条件或时间范围，"
            "要结合上一轮 SQL 补全；如果当前问题是明确的新问题，则不要强行沿用上一轮的限制。"
            "只输出当前这一问对应的完整 SELECT。"
        )
    return f"用户问题：{question}{history}\n\n检索到的资料：\n{refs}\n\n{build_schema_prompt(strict=strict)}\n\n请输出 SQL："


class RuleBasedAdapter:
    """规则版：覆盖常见问法，保证项目零配置可运行。"""

    def reset_usage(self) -> None:
        self._usage = {"prompt_tokens": 0, "completion_tokens": 0, "estimated": True}

    def get_usage(self) -> Dict[str, object]:
        return dict(getattr(self, "_usage", {"prompt_tokens": 0, "completion_tokens": 0, "estimated": True}))

    def generate_sql(self, question: str, docs: List[Dict[str, str]] = None,
                     context: List[Dict[str, str]] | None = None,
                     strict: bool = False) -> str:
        for item in templates():
            if re.search(item["pattern"], question, flags=re.I):
                return item["sql"].strip()
        raise ValueError("规则版未匹配到模板，请在 backend/schema.yaml 的 templates 中补充")

    def generate_summary(self, question: str, sql: str, rows: List[Dict]) -> str:
        return (
            f"事实：共返回 {len(rows)} 行结果，查询已通过只读 SQL 校验并在服务端执行。"
            "\n业务含义：当前为规则版摘要，暂不推断业务原因。"
            "\n验证建议：核对空值、异常值和指标口径；切换到 LLM 适配器后可生成业务解读。"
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
        # 每次提问会调用两次模型（SQL + 解读），这里按线程累计 usage，避免并发串号。
        self._local = threading.local()

    def reset_usage(self) -> None:
        self._local.usage = {"prompt_tokens": 0, "completion_tokens": 0, "estimated": False}

    def get_usage(self) -> Dict[str, object]:
        usage = getattr(self._local, "usage", None)
        if usage is None:
            return {"prompt_tokens": 0, "completion_tokens": 0, "estimated": True}
        return dict(usage)

    def _record_usage(self, usage: Dict[str, object] | None) -> None:
        current = getattr(self._local, "usage", None)
        if current is None:
            current = {"prompt_tokens": 0, "completion_tokens": 0, "estimated": False}
            self._local.usage = current
        prompt = (usage or {}).get("prompt_tokens")
        completion = (usage or {}).get("completion_tokens")
        if isinstance(prompt, int) and isinstance(completion, int):
            current["prompt_tokens"] += prompt
            current["completion_tokens"] += completion
        else:
            # 接口未返回 usage，交由上层退回字符估算
            current["estimated"] = True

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
        data = resp.json()
        self._record_usage(data.get("usage"))
        return data["choices"][0]["message"]["content"].strip()

    def generate_sql(self, question: str, docs: List[Dict[str, str]] = None,
                     context: List[Dict[str, str]] | None = None,
                     strict: bool = False) -> str:
        return self._chat(
            build_sql_system_prompt(strict=strict),
            build_sql_prompt(question, docs or [], context or [], strict=strict),
        )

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
            "请严格按「事实：」「业务发现：」「验证建议：」三段输出；业务发现不要复述事实，要说明对业务决策意味着什么："
        )
        return self._chat(SUMMARY_SYSTEM, user, temperature=0.0)


def create_adapter():
    provider = os.getenv("LLM_PROVIDER", "rule").lower()
    if provider == "openai":
        return OpenAICompatibleAdapter()
    return RuleBasedAdapter()
