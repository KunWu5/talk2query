"""数据源 profile：保存导入后的 schema 与 DuckDB，并记录当前激活项。"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Dict, List

import yaml

ROOT = Path(__file__).resolve().parents[1]
PROFILES_DIR = ROOT / "data" / "profiles"
ACTIVE_FILE = ROOT / "data" / "active_profile.json"


def slugify(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "_", (name or "").strip()).strip("_")
    s = re.sub(r"[\u4e00-\u9fff]+", "", s).strip("_")
    return (s or "dataset")[:40]


def profile_dir(name: str) -> Path:
    return PROFILES_DIR / slugify(name)


def schema_path(name: str) -> Path:
    return profile_dir(name) / "schema.yaml"


def db_path(name: str) -> Path:
    return profile_dir(name) / "data.duckdb"


def get_active() -> str | None:
    if not ACTIVE_FILE.exists():
        return None
    try:
        data = json.loads(ACTIVE_FILE.read_text(encoding="utf-8"))
        return data.get("name")
    except Exception:
        return None


def active_schema_path() -> Path | None:
    name = get_active()
    if not name:
        return None
    p = schema_path(name)
    return p if p.exists() else None


def set_active(name: str) -> Path:
    p = schema_path(name)
    if not p.exists():
        raise FileNotFoundError(f"profile 不存在：{p}")
    ACTIVE_FILE.parent.mkdir(parents=True, exist_ok=True)
    ACTIVE_FILE.write_text(
        json.dumps({"name": name, "schema": str(p)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    from .schema_loader import set_runtime_schema
    set_runtime_schema(p)
    return p


def clear_active() -> None:
    if ACTIVE_FILE.exists():
        ACTIVE_FILE.unlink()
    from .schema_loader import set_runtime_schema
    set_runtime_schema(None)


def delete_profile(name: str) -> None:
    d = profile_dir(name)
    if not d.exists():
        raise FileNotFoundError(f"profile 不存在：{name}")
    if get_active() == d.name:
        clear_active()
    shutil.rmtree(d)


def profile_summary(d: Path) -> Dict:
    schema = {}
    try:
        schema = yaml.safe_load((d / "schema.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        pass
    db = d / "data.duckdb"
    return {
        "name": d.name,
        "schema": str(d / "schema.yaml"),
        "active": d.name == get_active(),
        "tables": len(schema.get("tables") or []),
        "db_size": db.stat().st_size if db.exists() else 0,
    }


def list_profiles() -> List[Dict]:
    out: List[Dict] = []
    if not PROFILES_DIR.exists():
        return out
    for d in sorted(PROFILES_DIR.iterdir()):
        if d.is_dir() and (d / "schema.yaml").exists():
            out.append(profile_summary(d))
    return out
