"""查询审计日志：记录问题、生成 SQL、执行状态与错误原因。"""
from __future__ import annotations

import sqlite3
from datetime import datetime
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
  error TEXT
)
"""


def init_audit() -> None:
    AUDIT_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(AUDIT_DB)
    try:
        con.execute(DDL)
        con.commit()
    finally:
        con.close()


def log_query(question: str, sql: Optional[str], status: str,
              rows: int = 0, error: str = "") -> None:
    init_audit()
    con = sqlite3.connect(AUDIT_DB)
    try:
        con.execute(
            "INSERT INTO query_logs (ts,question,sql,status,rows,error) VALUES (?,?,?,?,?,?)",
            (datetime.now().isoformat(timespec="seconds"), question, sql, status, rows, error),
        )
        con.commit()
    finally:
        con.close()


def start_query(question: str, sql: Optional[str]) -> Optional[int]:
    """在执行前写入 running 记录，返回日志 id。"""
    try:
        init_audit()
        con = sqlite3.connect(AUDIT_DB)
        try:
            cur = con.execute(
                "INSERT INTO query_logs (ts,question,sql,status,rows,error) VALUES (?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), question, sql, "running", 0, ""),
            )
            con.commit()
            return int(cur.lastrowid)
        finally:
            con.close()
    except Exception:
        return None


def finish_query(log_id: Optional[int], question: str, sql: Optional[str],
                 status: str, rows: int = 0, error: str = "") -> None:
    """更新执行前写入的记录；审计不可用时退回事后写入。"""
    if log_id is None:
        log_query(question, sql, status, rows, error)
        return
    try:
        con = sqlite3.connect(AUDIT_DB)
        try:
            con.execute(
                "UPDATE query_logs SET sql=?,status=?,rows=?,error=? WHERE id=?",
                (sql, status, rows, error, log_id),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        log_query(question, sql, status, rows, error)


def get_logs(limit: int = 50) -> dict:
    """返回审计统计、失败原因分布与最近查询。"""
    init_audit()
    con = sqlite3.connect(AUDIT_DB)
    con.row_factory = sqlite3.Row
    try:
        total = con.execute("SELECT COUNT(*) FROM query_logs").fetchone()[0]
        success = con.execute("SELECT COUNT(*) FROM query_logs WHERE status='success'").fetchone()[0]
        failed = total - success
        errors = [
            dict(r) for r in con.execute(
                "SELECT error, COUNT(*) AS count FROM query_logs "
                "WHERE status='error' GROUP BY error ORDER BY count DESC LIMIT 10"
            ).fetchall()
        ]
        recent = [
            dict(r) for r in con.execute(
                "SELECT ts, question, sql, status, rows, error FROM query_logs "
                "ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        ]
        return {
            "total": total,
            "success": success,
            "failed": failed,
            "success_rate": round(success / total, 4) if total else 0,
            "top_errors": errors,
            "recent": recent,
        }
    finally:
        con.close()
