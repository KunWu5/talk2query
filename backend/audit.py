"""查询审计日志：记录问题、生成 SQL、执行状态与错误原因。"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DB = ROOT / "data" / "query_audit.db"

DDL = """
CREATE TABLE IF NOT EXISTS query_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  question TEXT NOT NULL,
  sql TEXT,
  status TEXT NOT NULL,
  rows INTEGER DEFAULT 0,
  error TEXT,
  profile TEXT DEFAULT '',
  duration_ms INTEGER DEFAULT 0,
  favorite INTEGER DEFAULT 0,
  cache_hit INTEGER DEFAULT 0,
  first_token_ms INTEGER DEFAULT 0,
  tokens INTEGER DEFAULT 0,
  prompt_tokens INTEGER DEFAULT 0,
  completion_tokens INTEGER DEFAULT 0,
  cost REAL DEFAULT 0,
  check_status TEXT DEFAULT '',
  check_reasons TEXT DEFAULT ''
)
"""


def init_audit() -> None:
    AUDIT_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(AUDIT_DB)
    try:
        con.execute(DDL)
        cols = {r[1] for r in con.execute("PRAGMA table_info(query_logs)").fetchall()}
        for name, ddl in (
            ("profile", "ALTER TABLE query_logs ADD COLUMN profile TEXT DEFAULT ''"),
            ("duration_ms", "ALTER TABLE query_logs ADD COLUMN duration_ms INTEGER DEFAULT 0"),
            ("favorite", "ALTER TABLE query_logs ADD COLUMN favorite INTEGER DEFAULT 0"),
            ("cache_hit", "ALTER TABLE query_logs ADD COLUMN cache_hit INTEGER DEFAULT 0"),
            ("first_token_ms", "ALTER TABLE query_logs ADD COLUMN first_token_ms INTEGER DEFAULT 0"),
            ("tokens", "ALTER TABLE query_logs ADD COLUMN tokens INTEGER DEFAULT 0"),
            ("prompt_tokens", "ALTER TABLE query_logs ADD COLUMN prompt_tokens INTEGER DEFAULT 0"),
            ("completion_tokens", "ALTER TABLE query_logs ADD COLUMN completion_tokens INTEGER DEFAULT 0"),
            ("cost", "ALTER TABLE query_logs ADD COLUMN cost REAL DEFAULT 0"),
            ("check_status", "ALTER TABLE query_logs ADD COLUMN check_status TEXT DEFAULT ''"),
            ("check_reasons", "ALTER TABLE query_logs ADD COLUMN check_reasons TEXT DEFAULT ''"),
        ):
            if name not in cols:
                con.execute(ddl)
        con.commit()
    finally:
        con.close()


def log_query(question: str, sql: Optional[str], status: str,
              rows: int = 0, error: str = "", profile: str = "",
              duration_ms: int = 0, cache_hit: int = 0,
              first_token_ms: int = 0, tokens: int = 0, cost: float = 0,
              prompt_tokens: int = 0, completion_tokens: int = 0,
              check_status: str = "", check_reasons: str = "") -> None:
    init_audit()
    con = sqlite3.connect(AUDIT_DB)
    try:
        con.execute(
            "INSERT INTO query_logs (ts,question,sql,status,rows,error,profile,duration_ms,"
            "cache_hit,first_token_ms,tokens,prompt_tokens,completion_tokens,cost,"
            "check_status,check_reasons) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), question, sql, status,
             rows, error, profile, duration_ms, cache_hit, first_token_ms, tokens,
             prompt_tokens, completion_tokens, cost, check_status, check_reasons),
        )
        con.commit()
    finally:
        con.close()


def start_query(question: str, sql: Optional[str], profile: str = "") -> Optional[int]:
    """在执行前写入 running 记录，返回日志 id。"""
    try:
        init_audit()
        con = sqlite3.connect(AUDIT_DB)
        try:
            cur = con.execute(
                "INSERT INTO query_logs (ts,question,sql,status,rows,error,profile,duration_ms) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (datetime.now(timezone.utc).isoformat(timespec="seconds"), question, sql, "running", 0, "", profile, 0),
            )
            con.commit()
            return int(cur.lastrowid)
        finally:
            con.close()
    except Exception:
        return None


def finish_query(log_id: Optional[int], question: str, sql: Optional[str],
                 status: str, rows: int = 0, error: str = "",
                 profile: str = "", duration_ms: int = 0,
                 cache_hit: int = 0, first_token_ms: int = 0,
                 tokens: int = 0, cost: float = 0,
                 prompt_tokens: int = 0, completion_tokens: int = 0,
                 check_status: str = "", check_reasons: str = "") -> None:
    """更新执行前写入的记录；审计不可用时退回事后写入。"""
    if log_id is None:
        log_query(question, sql, status, rows, error, profile, duration_ms,
                  cache_hit, first_token_ms, tokens, cost, prompt_tokens, completion_tokens,
                  check_status, check_reasons)
        return
    try:
        con = sqlite3.connect(AUDIT_DB)
        try:
            con.execute(
                "UPDATE query_logs SET sql=?,status=?,rows=?,error=?,duration_ms=?,"
                "cache_hit=?,first_token_ms=?,tokens=?,prompt_tokens=?,"
                "completion_tokens=?,cost=?,check_status=?,check_reasons=? WHERE id=?",
                (sql, status, rows, error, duration_ms, cache_hit,
                 first_token_ms, tokens, prompt_tokens, completion_tokens, cost,
                 check_status, check_reasons, log_id),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        log_query(question, sql, status, rows, error, profile, duration_ms,
                  cache_hit, first_token_ms, tokens, cost, prompt_tokens, completion_tokens,
                  check_status, check_reasons)


def list_history(profile: str, limit: int = 20, favorites_only: bool = False) -> list:
    init_audit()
    con = sqlite3.connect(AUDIT_DB)
    con.row_factory = sqlite3.Row
    try:
        where = "profile=?"
        if favorites_only:
            where += " AND favorite=1"
        rows = con.execute(
            "SELECT id, ts, question, sql, status, rows, error, duration_ms, favorite, "
            "check_status, check_reasons "
            f"FROM query_logs WHERE {where} ORDER BY id DESC LIMIT ?",
            (profile, max(1, min(limit, 100))),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def _history_filters(profile: str, favorites_only: bool, status: str, q: str):
    where = ["profile=?"]
    params: list = [profile]
    if favorites_only:
        where.append("favorite=1")
    st = (status or "").strip().lower()
    if st in ("success", "error"):
        where.append("status=?")
        params.append(st)
    elif st == "suspect":
        where.append("check_status='suspect'")
    kw = (q or "").strip()
    if kw:
        like = f"%{kw}%"
        where.append("(question LIKE ? OR COALESCE(sql,'') LIKE ? OR COALESCE(error,'') LIKE ?)")
        params.extend([like, like, like])
    return " AND ".join(where), params


def history_page(profile: str, limit: int = 10, offset: int = 0,
                 favorites_only: bool = False, status: str = "", q: str = "") -> dict:
    """按 profile 查询历史，支持收藏、状态、关键词筛选与分页。"""
    init_audit()
    con = sqlite3.connect(AUDIT_DB)
    con.row_factory = sqlite3.Row
    try:
        where_sql, params = _history_filters(profile, favorites_only, status, q)
        total = con.execute(
            f"SELECT COUNT(*) FROM query_logs WHERE {where_sql}", params
        ).fetchone()[0]
        lim = max(1, min(int(limit or 10), 100))
        off = max(0, int(offset or 0))
        rows = con.execute(
            "SELECT id, ts, question, sql, status, rows, error, duration_ms, favorite, "
            "check_status, check_reasons "
            f"FROM query_logs WHERE {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*params, lim, off),
        ).fetchall()
        return {"items": [dict(r) for r in rows], "total": int(total), "limit": lim, "offset": off}
    finally:
        con.close()


def set_favorite(log_id: int, favorite: bool, profile: str) -> bool:
    init_audit()
    con = sqlite3.connect(AUDIT_DB)
    try:
        cur = con.execute(
            "UPDATE query_logs SET favorite=? WHERE id=? AND profile=?",
            (1 if favorite else 0, log_id, profile),
        )
        con.commit()
        return cur.rowcount > 0
    finally:
        con.close()


def get_logs(limit: int = 50, offset: int = 0, status: str = "", q: str = "") -> dict:
    """返回审计统计、失败原因分布与最近查询（支持状态筛选、关键词搜索与分页）。"""
    init_audit()
    con = sqlite3.connect(AUDIT_DB)
    con.row_factory = sqlite3.Row
    try:
        total = con.execute("SELECT COUNT(*) FROM query_logs").fetchone()[0]
        success = con.execute("SELECT COUNT(*) FROM query_logs WHERE status='success'").fetchone()[0]
        failed = total - success
        suspect = con.execute(
            "SELECT COUNT(*) FROM query_logs WHERE check_status='suspect'"
        ).fetchone()[0]
        errors = [
            dict(r) for r in con.execute(
                "SELECT error, COUNT(*) AS count FROM query_logs "
                "WHERE status='error' GROUP BY error ORDER BY count DESC LIMIT 10"
            ).fetchall()
        ]
        where = []
        params: list = []
        st = (status or "").strip().lower()
        if st in ("success", "error"):
            where.append("status=?")
            params.append(st)
        elif st == "suspect":
            where.append("check_status='suspect'")
        kw = (q or "").strip()
        if kw:
            like = f"%{kw}%"
            where.append(
                "(question LIKE ? OR COALESCE(sql,'') LIKE ? OR COALESCE(error,'') LIKE ?)"
            )
            params.extend([like, like, like])
        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        lim = max(1, min(int(limit or 50), 100))
        off = max(0, int(offset or 0))
        filtered_total = con.execute(
            f"SELECT COUNT(*) FROM query_logs {where_sql}", params
        ).fetchone()[0]
        recent = [
            dict(r) for r in con.execute(
                "SELECT ts, question, sql, status, rows, error, cache_hit, "
                "duration_ms, first_token_ms, tokens, cost, check_status, check_reasons "
                "FROM query_logs "
                f"{where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params, lim, off),
            ).fetchall()
        ]
        durations = [
            int(r[0]) for r in con.execute(
                "SELECT duration_ms FROM query_logs WHERE status='success' AND duration_ms > 0"
            ).fetchall()
        ]
        durations.sort()
        p95 = durations[min(len(durations) - 1, int(len(durations) * 0.95))] if durations else 0
        cache_hits = con.execute(
            "SELECT COUNT(*) FROM query_logs WHERE cache_hit=1"
        ).fetchone()[0]
        prompt_total = con.execute(
            "SELECT COALESCE(SUM(prompt_tokens),0) FROM query_logs"
        ).fetchone()[0]
        completion_total = con.execute(
            "SELECT COALESCE(SUM(completion_tokens),0) FROM query_logs"
        ).fetchone()[0]
        token_total = prompt_total + completion_total
        cost_total = con.execute(
            "SELECT COALESCE(SUM(cost),0) FROM query_logs"
        ).fetchone()[0]
        first_tokens = [
            int(r[0]) for r in con.execute(
                "SELECT first_token_ms FROM query_logs WHERE first_token_ms > 0"
            ).fetchall()
        ]
        return {
            "total": total,
            "success": success,
            "failed": failed,
            "suspect": suspect,
            "success_rate": round(success / total, 4) if total else 0,
            "top_errors": errors,
            "recent": recent,
            "filtered_total": int(filtered_total),
            "limit": lim,
            "offset": off,
            "metrics": {
                "cache_hits": cache_hits,
                "cache_hit_rate": round(cache_hits / total, 4) if total else 0,
                "avg_duration_ms": round(sum(durations) / len(durations), 1) if durations else 0,
                "p95_duration_ms": p95,
                "avg_first_token_ms": round(sum(first_tokens) / len(first_tokens), 1) if first_tokens else 0,
                "tokens": int(token_total),
                "prompt_tokens": int(prompt_total),
                "completion_tokens": int(completion_total),
                "cost": round(float(cost_total), 6),
            },
        }
    finally:
        con.close()
