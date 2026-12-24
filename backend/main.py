"""FastAPI 服务：RAG + SQL 校验 + 服务端执行 + 审计。"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Dict, List, Optional

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .audit import (
    finish_query, get_logs, history_page, init_audit, list_history, set_favorite, start_query,
)
from .build_db import build as build_database
from .cache import cache, make_key
from .cleaning import normalize_options, preview_csv
from .query_context import build_source_info
from .strict_sql_guard import check_strict_sql
from .query_guard import check_question
from .result_check import check_result
from .vector_retrieval import status as retrieval_status
from .data_quality import run_quality
from .export import content_disposition, csv_stream, prepare_export
from .executor import execute
from .import_profile import (
    cleanup_imports, delete_import, load_import, save_upload, save_upload_bytes,
    suggest_draft, slugify as table_slug,
)
from .knowledge import clear_cache as clear_knowledge_cache
from .knowledge import knowledge, retrieve, schema_text
from .llm_adapter import create_adapter
from .profile_store import (
    get_active, profile_dir, schema_path, set_active, list_profiles,
    slugify as profile_slug_name,
)
from .schema_draft import refine as refine_schema, refine_multi as refine_multi_schema
from .schema_loader import current_schema_path, get_schema as load_schema_config, table_names
from .schema_validate import validate_schema
from .sql_guard import validate_sql

ROOT = Path(__file__).resolve().parents[1]

app = FastAPI(title="语询 Talk2Query API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
adapter = create_adapter()


@app.middleware("http")
async def no_cache_frontend(request: Request, call_next):
    response = await call_next(request)
    if request.url.path in ("/", "/index.html") or request.url.path.startswith("/src/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


@app.on_event("startup")
def startup() -> None:
    validate_schema(check_db=True)
    init_audit()
    cleanup_imports()


class AskRequest(BaseModel):
    question: str
    context: Optional[List[Dict[str, str]]] = None
    strict_schema: bool = False
    skip_cache: bool = False


class ImportAnalyzeRequest(BaseModel):
    filename: str
    content_base64: str
    sheet: Optional[str] = None


class ImportDraftRequest(BaseModel):
    import_id: str


class FavoriteRequest(BaseModel):
    favorite: bool


class ExportRequest(BaseModel):
    sql: str
    filename: str = "query_result"


class ImportConfirmRequest(BaseModel):
    import_id: str
    profile_name: str
    table_name: str = ""
    columns: List[Dict] = []
    metrics: List[Dict] = []
    rules: List[Dict] = []
    examples: List[str] = []
    tables: Optional[List[Dict]] = None
    relationships: Optional[List[str]] = None
    cleaning: Dict[str, bool] = {}


class CleanPreviewRequest(BaseModel):
    import_id: str
    table_name: str = ""
    options: Dict[str, bool] = {}


@app.get("/health")
def health() -> Dict:
    return {
        "status": "ok",
        "adapter": type(adapter).__name__,
        "tables": table_names(),
        "retrieval": retrieval_status(),
        "cache": cache.status(),
    }


@app.get("/api/schema")
def api_schema() -> Dict:
    return {
        "schema": schema_text(),
        "knowledge": knowledge(),
        "allowed_tables": table_names(),
        "config": load_schema_config(),
    }


@app.get("/api/logs")
def api_logs(limit: int = 50, offset: int = 0, status: str = "", q: str = "") -> Dict:
    return get_logs(limit, offset=offset, status=status, q=q)


@app.get("/api/history")
def api_history(limit: int = 10, favorites: bool = False, offset: int = 0,
                status: str = "", q: str = "") -> Dict:
    profile = get_active() or ""
    if not profile:
        return {"status": "ok", "profile": "", "history": [], "total": 0,
                "limit": limit, "offset": offset}
    page = history_page(profile, limit=limit, offset=offset,
                        favorites_only=favorites, status=status, q=q)
    return {
        "status": "ok",
        "profile": profile,
        "history": page["items"],
        "total": page["total"],
        "limit": page["limit"],
        "offset": page["offset"],
    }


@app.post("/api/history/{log_id}/favorite")
def api_history_favorite(log_id: int, req: FavoriteRequest) -> Dict:
    profile = get_active() or ""
    if not profile:
        return {"status": "error", "error": "没有激活的数据源"}
    if not set_favorite(log_id, req.favorite, profile):
        return {"status": "error", "error": "记录不存在或不属于当前数据源"}
    return {"status": "ok"}


@app.get("/dashboard", response_class=FileResponse)
def dashboard() -> FileResponse:
    path = Path(__file__).resolve().parent / "dashboard.html"
    return FileResponse(path)


@app.get("/api/selftest")
def selftest() -> Dict:
    """不调用模型的链路自检：对第一张白名单表执行 LIMIT 10。"""
    tables = table_names()
    if not tables:
        return {"status": "error", "error": "schema 中没有配置任何表"}
    sql = f'SELECT * FROM "{tables[0]}" LIMIT 10'
    t0 = time.monotonic()
    log_id = start_query("后端自检", sql, profile="system")
    try:
        rows = execute(sql)
        finish_query(log_id, "后端自检", sql, "success", rows=len(rows),
                     profile="system", duration_ms=int((time.monotonic() - t0) * 1000))
        return {
            "status": "ok",
            "sql": sql,
            "row_count": len(rows),
            "rows": rows,
            "summary": f"后端自检完成：SQL 校验通过，DuckDB 返回 {len(rows)} 行。",
        }
    except Exception as exc:
        finish_query(log_id, "后端自检", sql, "error", error=str(exc),
                     profile="system", duration_ms=int((time.monotonic() - t0) * 1000))
        return {"status": "error", "sql": sql, "error": str(exc)}


@app.post("/api/import/upload")
async def import_upload(filename: str, request: Request) -> Dict:
    """原始二进制上传，适合 ZIP；避免 base64 把 130MB 变成 170MB。"""
    try:
        raw = await request.body()
        meta = save_upload_bytes(filename, raw)
        return {"status": "ok", **meta}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


@app.post("/api/import/clean-preview")
def import_clean_preview(req: CleanPreviewRequest) -> Dict:
    try:
        meta = load_import(req.import_id)
        tables = meta.get("tables") or []
        table = None
        if tables:
            table = next((t for t in tables if t.get("table_name") == req.table_name), tables[0])
        else:
            table = {
                "table_name": meta.get("table_name"),
                "source_file": meta.get("source_file"),
                "columns": meta.get("columns") or [],
            }
        if not table or not table.get("source_file"):
            raise ValueError("找不到可预览的数据文件")
        path = Path(table["source_file"])
        if path.suffix.lower() not in (".csv", ".tsv", ".txt"):
            raise ValueError("当前预览支持 CSV / TSV；Excel 导入仍会按规则建库")
        result = preview_csv(path, table.get("columns") or [], req.options)
        return {"status": "ok", "table": table.get("table_name"), "preview": result}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


@app.delete("/api/import/{import_id}")
def import_delete(import_id: str) -> Dict:
    try:
        delete_import(import_id)
        return {"status": "ok"}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


@app.post("/api/import/analyze")
def import_analyze(req: ImportAnalyzeRequest) -> Dict:
    try:
        meta = save_upload(req.filename, req.content_base64, req.sheet)
        return {"status": "ok", **meta}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


@app.post("/api/import/draft")
def import_draft(req: ImportDraftRequest) -> Dict:
    try:
        meta = load_import(req.import_id)
        if meta.get("kind") == "multi":
            result = refine_multi_schema(meta, meta["draft"])
        else:
            result = refine_schema(meta, meta["draft"])
        return {"status": "ok", "import_id": req.import_id, **result}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


@app.post("/api/profiles/{name}/quality")
def api_profile_quality(name: str) -> Dict:
    try:
        slug = profile_slug_name(name)
        p = schema_path(slug)
        if not p.exists():
            raise FileNotFoundError(f"profile 不存在：{name}")
        cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        db = profile_dir(slug) / "data.duckdb"
        if not db.exists():
            raise FileNotFoundError("profile 数据库不存在")
        report = run_quality(db, cfg.get("tables") or [], cfg.get("relationships") or [])
        return {"status": "ok", "profile": slug, "report": report}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


@app.post("/api/export")
def api_export(req: ExportRequest) -> StreamingResponse:
    try:
        sql, count = prepare_export(req.sql)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return StreamingResponse(
        csv_stream(sql, count, req.filename),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": content_disposition(req.filename),
            "X-Export-Rows": str(count),
        },
    )


@app.get("/api/profiles")
def api_profiles() -> Dict:
    return {"status": "ok", "profiles": list_profiles()}


@app.get("/api/profiles/{name}")
def api_profile_detail(name: str) -> Dict:
    try:
        from .profile_store import get_active
        slug = profile_slug_name(name)
        p = schema_path(slug)
        if not p.exists():
            raise FileNotFoundError(f"profile 不存在：{name}")
        cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        db = profile_dir(slug) / "data.duckdb"
        tables = []
        for t in cfg.get("tables") or []:
            desc = t.get("description") or ""
            m = re.search(r"共\s*(\d+)\s*行", desc)
            tables.append({
                "name": t.get("name"),
                "label": t.get("label") or t.get("name"),
                "description": desc,
                "row_count": int(m.group(1)) if m else None,
                "columns": t.get("columns") or [],
            })
        return {
            "status": "ok",
            "profile": {
                "name": slug,
                "active": get_active() == slug,
                "db_size": db.stat().st_size if db.exists() else 0,
                "tables": tables,
                "relationships": cfg.get("relationships") or [],
                "quality": cfg.get("quality") or [],
                "metrics": cfg.get("metrics") or [],
                "rules": cfg.get("rules") or [],
                "examples": cfg.get("examples") or [],
            },
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


@app.post("/api/profiles/{name}/activate")
def api_profile_activate(name: str) -> Dict:
    try:
        set_active(name)
        clear_knowledge_cache()
        return {
            "status": "ok",
            "profile": profile_slug_name(name),
            "tables": table_names(),
            "config": load_schema_config(),
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


@app.delete("/api/profiles/{name}")
def api_profile_delete(name: str) -> Dict:
    try:
        from .profile_store import delete_profile
        delete_profile(name)
        clear_knowledge_cache()
        return {"status": "ok", "profiles": list_profiles()}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


@app.post("/api/import/confirm")
def import_confirm(req: ImportConfirmRequest) -> Dict:
    try:
        meta = load_import(req.import_id)
        multi = bool(req.tables)
        first_name = (
            str(req.tables[0].get("name", "")) if multi and req.tables else req.table_name
        )
        profile_slug = profile_slug_name(req.profile_name or first_name)
        folder = profile_dir(profile_slug)
        folder.mkdir(parents=True, exist_ok=True)
        db = folder / "data.duckdb"
        sp = schema_path(profile_slug)

        if multi:
            base = copy.deepcopy(meta["draft"])
            meta_tables = {t["table_name"]: t for t in meta.get("tables", [])}
            built = []
            for item in req.tables or []:
                name = table_slug(str(item.get("name", "")))
                if name not in meta_tables:
                    raise ValueError(f"未知表：{name}")
                mt = meta_tables[name]
                allowed = {c["name"]: c for c in mt["columns"]}
                columns = []
                for c in item.get("columns") or []:
                    col_name = str(c.get("name", ""))
                    typ = str(c.get("type", "text")).lower()
                    if col_name not in allowed:
                        raise ValueError(f"表 {name} 不允许新增列：{col_name}")
                    if typ not in {"text", "string", "number", "float", "integer", "int", "date", "timestamp"}:
                        raise ValueError(f"不支持的字段类型：{typ}")
                    columns.append({"name": col_name, "type": typ})
                if not columns:
                    raise ValueError(f"表 {name} 至少保留一列")
                src = Path(mt["source_file"])
                target = folder / f"source_{name}{src.suffix}"
                shutil.copy2(src, target)
                built.append({
                    "name": name,
                    "label": name,
                    "description": f"导入的数据表，共 {mt['row_count']} 行",
                    "columns": columns,
                    "source": {
                        "file": target.relative_to(ROOT).as_posix(),
                        "sheet": mt.get("sheet") or "",
                    },
                })
            base["tables"] = built
            rels = req.relationships or base.get("relationships", [])
            by_table = {t["name"]: {c["name"] for c in t["columns"]} for t in built}
            for rel in rels:
                parts = [p.strip() for p in str(rel).split("=")]
                if len(parts) != 2:
                    raise ValueError(f"关系格式错误：{rel}")
                for side in parts:
                    bits = side.split(".", 1)
                    if len(bits) != 2 or bits[0] not in by_table or bits[1] not in by_table[bits[0]]:
                        raise ValueError(f"关系字段不存在：{side}")
            base["relationships"] = rels
            base["quality"] = meta.get("quality", [])
            row_count = sum(int(t["row_count"]) for t in meta.get("tables", []))
        else:
            table = table_slug(req.table_name or meta["table_name"])
            allowed = {c["name"]: c for c in meta["columns"]}
            columns = []
            for c in req.columns:
                name = str(c.get("name", ""))
                typ = str(c.get("type", "text")).lower()
                if name not in allowed:
                    raise ValueError(f"不允许新增列：{name}")
                if typ not in {"text", "string", "number", "float", "integer", "int", "date", "timestamp"}:
                    raise ValueError(f"不支持的字段类型：{typ}")
                columns.append({"name": name, "type": typ})
            if not columns:
                raise ValueError("至少保留一列")

            base = suggest_draft(table, columns, int(meta.get("row_count", 0)))
            suffix = Path(meta["source_file"]).suffix
            source = folder / f"source{suffix}"
            shutil.copy2(meta["source_file"], source)
            base["tables"][0]["source"] = {
                "file": source.relative_to(ROOT).as_posix(),
                "sheet": meta.get("sheet") or "",
            }
            row_count = int(meta.get("row_count", 0))

        base.setdefault("quality", meta.get("quality", []))
        base["metrics"] = (req.metrics or base.get("metrics") or [])[:20]
        base["rules"] = (req.rules or base.get("rules") or [])[:12]
        base["examples"] = [str(x)[:80] for x in (req.examples or base.get("examples") or [])[:10]]
        base["database"] = {"path": db.relative_to(ROOT).as_posix()}

        counts = build_database(base, db, cleaning=normalize_options(req.cleaning))
        if counts:
            row_count = sum(counts.values())
            for t in base.get("tables", []):
                if t.get("name") in counts:
                    t["description"] = f"导入的数据表，共 {counts[t['name']]} 行"
        sp.write_text(yaml.safe_dump(base, allow_unicode=True, sort_keys=False), encoding="utf-8")
        validate_schema(str(sp), check_db=True)
        set_active(profile_slug)
        clear_knowledge_cache()
        try:
            delete_import(req.import_id)
        except Exception:
            pass
        return {
            "status": "ok",
            "profile": profile_slug,
            "table": first_name or (base["tables"][0]["name"] if base["tables"] else ""),
            "tables": len(base["tables"]),
            "row_count": row_count,
            "schema_path": str(sp),
            "database_path": str(db),
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def _context(req: AskRequest) -> List[Dict[str, str]]:
    context = []
    for turn in (req.context or [])[-3:]:
        q = str(turn.get("question", "")).strip()[:500]
        s = str(turn.get("sql", "")).strip()[:4000]
        if q and s:
            context.append({"question": q, "sql": s})
    return context


def _cache_key(question: str, context: List[Dict[str, str]], profile: str) -> str:
    try:
        schema = current_schema_path()
        sig = f"{schema}:{schema.stat().st_mtime_ns}"
    except Exception:
        sig = "unknown"
    return make_key(question, context, profile, sig)


def _price(name: str) -> float:
    try:
        return float(os.getenv(name, "0") or 0)
    except ValueError:
        return 0.0


def _usage_stats(*fallback_texts: str) -> Dict[str, object]:
    """优先使用接口返回的 usage；缺失时退回字符数估算（estimated=True）。"""
    usage: Dict[str, object] = {}
    getter = getattr(adapter, "get_usage", None)
    if callable(getter):
        try:
            usage = getter() or {}
        except Exception:
            usage = {}
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    estimated = bool(usage.get("estimated", False))
    if prompt == 0 and completion == 0:
        # 规则版或接口未返回 usage：按字符数 ÷ 4 估算，仅作趋势参考，不作为账单依据。
        prompt = max(1, sum(len(str(t or "")) for t in fallback_texts) // 4)
        estimated = True
    tokens = prompt + completion
    cost = round(
        prompt / 1_000_000 * _price("LLM_PRICE_IN")
        + completion / 1_000_000 * _price("LLM_PRICE_OUT"),
        6,
    )
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "tokens": tokens,
        "cost": cost,
        "estimated": estimated,
    }


def _check_fields(check: Optional[Dict]) -> Dict[str, str]:
    """把结果自检结果转成审计字段。"""
    check = check or {}
    reasons = check.get("reasons") or []
    return {
        "check_status": str(check.get("status") or ""),
        "check_reasons": json.dumps(reasons, ensure_ascii=False) if reasons else "",
    }


def _sse(event: str, payload: Dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"


@app.post("/api/ask")
def ask(req: AskRequest) -> Dict:
    question = req.question.strip()
    if not question:
        return {"status": "error", "error": "问题不能为空"}
    unsupported = check_question(question)
    if unsupported:
        profile = get_active() or ""
        log_id = start_query(question, None, profile=profile)
        finish_query(log_id, question, None, "error", error=unsupported["message"],
                     profile=profile)
        return {
            "status": "error",
            "question": question,
            "error": unsupported["message"],
            "unsupported": unsupported,
        }
    context = _context(req)
    profile = get_active() or ""
    key = _cache_key(question, context, profile)
    t0 = time.monotonic()
    log_id = start_query(question, None, profile=profile)

    cached = None if req.skip_cache else cache.get(key)
    if cached:
        cached_check = cached.get("check") or check_result(
            question, cached.get("sql") or "", len(cached.get("rows") or []))
        finish_query(log_id, question, cached.get("sql"), "success",
                     rows=len(cached.get("rows") or []), profile=profile,
                     duration_ms=int((time.monotonic() - t0) * 1000),
                     cache_hit=1, **_check_fields(cached_check))
        return {**cached, "check": cached_check, "cached": True}

    docs = [] if req.strict_schema else retrieve(question)
    sql = None
    raw_sql = None
    try:
        if hasattr(adapter, "reset_usage"):
            adapter.reset_usage()
        raw_sql = adapter.generate_sql(question, docs, context, strict=req.strict_schema)
        sql = validate_sql(raw_sql)
        if req.strict_schema:
            check_strict_sql(sql)
        rows: List[Dict] = execute(sql)
        check = check_result(question, sql, len(rows))
        summary = adapter.generate_summary(question, sql, rows)
        usage = _usage_stats(question, " ".join(d.get("text", "") for d in docs), sql, summary)
        payload = {
            "status": "ok",
            "question": question,
            "docs": docs,
            "sql": sql,
            "row_count": len(rows),
            "rows": rows,
            "summary": summary,
            "source_info": build_source_info(sql, docs),
            "check": check,
            "usage": usage,
        }
        if not req.skip_cache:
            cache.set(key, {k: v for k, v in payload.items() if k != "usage"})
        finish_query(log_id, question, sql, "success", rows=len(rows),
                     profile=profile, duration_ms=int((time.monotonic() - t0) * 1000),
                     tokens=usage["tokens"], cost=usage["cost"],
                     prompt_tokens=usage["prompt_tokens"],
                     completion_tokens=usage["completion_tokens"],
                     **_check_fields(check))
        return payload
    except Exception as exc:
        finish_query(log_id, question, sql or raw_sql, "error", error=str(exc),
                     profile=profile, duration_ms=int((time.monotonic() - t0) * 1000))
        return {
            "status": "error",
            "question": question,
            "docs": docs,
            "sql": sql,
            "error": str(exc),
        }


@app.post("/api/ask/stream")
async def ask_stream(req: AskRequest):
    question = req.question.strip()
    if not question:
        return {"status": "error", "error": "问题不能为空"}
    context = _context(req)
    profile = get_active() or ""
    key = _cache_key(question, context, profile)

    async def event_stream():
        unsupported = check_question(question)
        if unsupported:
            log_id = start_query(question, None, profile=profile)
            finish_query(log_id, question, None, "error", error=unsupported["message"],
                         profile=profile)
            yield _sse("error", {"status": "error", "question": question,
                                 "error": unsupported["message"],
                                 "unsupported": unsupported})
            return
        t0 = time.monotonic()
        log_id = start_query(question, None, profile=profile)
        cached = None if req.skip_cache else cache.get(key)
        if cached:
            cached_check = cached.get("check") or check_result(
                question, cached.get("sql") or "", len(cached.get("rows") or []))
            finish_query(log_id, question, cached.get("sql"), "success",
                         rows=len(cached.get("rows") or []), profile=profile,
                         duration_ms=int((time.monotonic() - t0) * 1000),
                         cache_hit=1, **_check_fields(cached_check))
            yield _sse("status", {"step": 1, "label": "命中缓存"})
            yield _sse("result", {**cached, "check": cached_check, "cached": True})
            yield _sse("done", {"cached": True})
            return

        docs = []
        sql = None
        first_token_ms = 0
        try:
            yield _sse("status", {"step": 1, "label": "RAG 检索"})
            docs = [] if req.strict_schema else retrieve(question)
            yield _sse("docs", {"docs": docs})

            yield _sse("status", {"step": 2, "label": "拼接提示词"})
            yield _sse("status", {"step": 3, "label": "生成 SQL"})
            if hasattr(adapter, "reset_usage"):
                adapter.reset_usage()
            raw_sql = adapter.generate_sql(question, docs, context, strict=req.strict_schema)

            yield _sse("status", {"step": 4, "label": "SQL 校验"})
            sql = validate_sql(raw_sql)
            if req.strict_schema:
                check_strict_sql(sql)
            yield _sse("sql", {"sql": sql})

            yield _sse("status", {"step": 5, "label": "DuckDB 执行"})
            rows: List[Dict] = execute(sql)
            check = check_result(question, sql, len(rows))

            yield _sse("status", {"step": 6, "label": "生成结果解读"})
            summary = adapter.generate_summary(question, sql, rows)

            # 当前适配器返回完整摘要；按句切块推送，保证前端能看到渐进式结果。
            chunks = re.findall(r"[^。！？\n]+[。！？\n]?", summary) or [summary]
            for chunk in chunks:
                if not chunk:
                    continue
                if first_token_ms == 0:
                    first_token_ms = int((time.monotonic() - t0) * 1000)
                yield _sse("summary_delta", {"text": chunk})
            usage = _usage_stats(question, " ".join(d.get("text", "") for d in docs), sql, summary)
            payload = {
                "status": "ok",
                "question": question,
                "docs": docs,
                "sql": sql,
                "row_count": len(rows),
                "rows": rows,
                "summary": summary,
                "source_info": build_source_info(sql, docs),
                "check": check,
                "usage": usage,
                "cached": False,
            }
            if not req.skip_cache:
                cache.set(key, {k: v for k, v in payload.items() if k not in ("cached", "usage")})
            finish_query(log_id, question, sql, "success", rows=len(rows),
                         profile=profile, duration_ms=int((time.monotonic() - t0) * 1000),
                         first_token_ms=first_token_ms, tokens=usage["tokens"], cost=usage["cost"],
                         prompt_tokens=usage["prompt_tokens"],
                         completion_tokens=usage["completion_tokens"],
                         **_check_fields(check))
            yield _sse("result", payload)
            yield _sse("done", {"cached": False, "first_token_ms": first_token_ms})
        except Exception as exc:
            finish_query(log_id, question, sql or None, "error", error=str(exc),
                         profile=profile, duration_ms=int((time.monotonic() - t0) * 1000),
                         first_token_ms=first_token_ms)
            yield _sse("error", {"status": "error", "question": question,
                                 "docs": docs, "sql": sql, "error": str(exc)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/", response_class=FileResponse)
def index() -> FileResponse:
    return FileResponse(ROOT / "index.html")


app.mount("/src", StaticFiles(directory=str(ROOT / "src")), name="src")
