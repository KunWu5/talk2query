"""让大模型在确定性分析结果上补充指标、规则和示例。"""
from __future__ import annotations

import json
import re
from typing import Dict

from .llm_adapter import OpenAICompatibleAdapter, create_adapter

ALLOWED_TYPES = {"text", "string", "number", "float", "integer", "int", "date", "timestamp"}

SYSTEM = """你是数据建模助手。根据给定的字段画像，返回 JSON，不要输出 markdown、解释或代码块。
只允许修改列的中文业务标签、指标、规则和示例问题；不得新增或删除列，不得改变列名。
JSON 结构：
{"table_label":"中文表名","columns":[{"name":"原列名","type":"原类型或更合适类型"}],
 "metrics":[{"name":"指标名","description":"口径","sql":"聚合表达式"}],
 "rules":[{"title":"规则名","text":"规则说明"}],
 "examples":["示例问题"]}"""


def _extract_json(text: str) -> Dict:
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*```$", "", s)
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        s = s[start:end + 1]
    return json.loads(s)


def refine(profile: Dict, base_draft: Dict) -> Dict:
    adapter = create_adapter()
    if not isinstance(adapter, OpenAICompatibleAdapter):
        return {"draft": base_draft, "source": "rules", "warnings": ["当前使用规则适配器，未调用大模型"]}

    compact = {
        "filename": profile.get("filename"),
        "row_count": profile.get("row_count"),
        "columns": profile.get("columns"),
    }
    try:
        raw = adapter._chat(SYSTEM, json.dumps(compact, ensure_ascii=False), temperature=0.1)
        data = _extract_json(raw)
        draft = json.loads(json.dumps(base_draft, ensure_ascii=False))
        table = draft["tables"][0]
        table["label"] = str(data.get("table_label") or table["label"])[:40]
        by_name = {c["name"]: c for c in table["columns"]}
        for c in data.get("columns") or []:
            if c.get("name") in by_name and str(c.get("type", "")).lower() in ALLOWED_TYPES:
                by_name[c["name"]]["type"] = str(c["type"]).lower()
        for key in ("metrics", "rules"):
            items = data.get(key)
            if isinstance(items, list):
                cleaned = []
                for it in items[:12]:
                    if isinstance(it, dict) and (it.get("name") or it.get("title")):
                        cleaned.append({k: str(v)[:300] for k, v in it.items() if isinstance(v, (str, int, float))})
                if cleaned:
                    draft[key] = cleaned
        examples = data.get("examples")
        if isinstance(examples, list):
            cleaned = [str(x)[:80] for x in examples if str(x).strip()][:8]
            if cleaned:
                draft["examples"] = cleaned
        return {"draft": draft, "source": "llm", "warnings": []}
    except Exception as exc:
        return {"draft": base_draft, "source": "rules", "warnings": [f"大模型建议失败，已使用规则草稿：{exc}"]}
