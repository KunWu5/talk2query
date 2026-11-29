"""FastAPI 服务：RAG + SQL 校验 + 服务端执行 + 审计。"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .audit import get_logs, init_audit, log_query
from .executor import execute
from .knowledge import KNOWLEDGE, SCHEMA, retrieve
from .llm_adapter import create_adapter
from .schema_loader import get_schema as load_schema_config, table_names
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


@app.on_event("startup")
def startup() -> None:
    validate_schema(check_db=True)
    init_audit()


class AskRequest(BaseModel):
    question: str


@app.get("/health")
def health() -> Dict:
    return {"status": "ok", "adapter": type(adapter).__name__, "tables": table_names()}


@app.get("/api/schema")
def api_schema() -> Dict:
    return {
        "schema": SCHEMA,
        "knowledge": KNOWLEDGE,
        "allowed_tables": table_names(),
        "config": load_schema_config(),
    }


@app.get("/api/logs")
def api_logs(limit: int = 50) -> Dict:
    return get_logs(limit)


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
    try:
        rows = execute(sql)
        log_query("后端自检", sql, "success", rows=len(rows))
        return {
            "status": "ok",
            "sql": sql,
            "row_count": len(rows),
            "rows": rows,
            "summary": f"后端自检完成：SQL 校验通过，DuckDB 返回 {len(rows)} 行。",
        }
    except Exception as exc:
        log_query("后端自检", sql, "error", error=str(exc))
        return {"status": "error", "sql": sql, "error": str(exc)}


@app.post("/api/ask")
def ask(req: AskRequest) -> Dict:
    question = req.question.strip()
    if not question:
        return {"status": "error", "error": "问题不能为空"}

    docs = retrieve(question)
    sql = None
    try:
        raw_sql = adapter.generate_sql(question, docs)
        sql = validate_sql(raw_sql)
        rows: List[Dict] = execute(sql)
        summary = adapter.generate_summary(question, sql, rows)
        log_query(question, sql, "success", rows=len(rows))
        return {
            "status": "ok",
            "question": question,
            "docs": docs,
            "sql": sql,
            "row_count": len(rows),
            "rows": rows,
            "summary": summary,
        }
    except Exception as exc:
        log_query(question, sql, "error", error=str(exc))
        return {
            "status": "error",
            "question": question,
            "docs": docs,
            "sql": sql,
            "error": str(exc),
        }


@app.get("/", response_class=FileResponse)
def index() -> FileResponse:
    return FileResponse(ROOT / "index.html")


app.mount("/src", StaticFiles(directory=str(ROOT / "src")), name="src")
