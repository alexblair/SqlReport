"""报表质量检测核心：逐语句/子表计时、阈值判定、写报表保护、后台执行。

设计见 docs/compose/spec/2026-12-24-report-quality-check-design.md。
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque

import config_db
import db
import quality_store
from query_executor import (
    classify_sql_statement,
    create_fresh_mysql_connection,
    execute_mysql_query_timed,
    sql_has_write_statement,
)

_STATUS_RANK = {"ok": 0, "slow": 1, "timeout": 2, "error": 3}


def is_write_report(sql: str) -> bool:
    return sql_has_write_statement(sql)


def is_timeout_error(exc) -> bool:
    if exc is None:
        return False
    code = getattr(exc, "errno", None)
    msg = str(exc).lower()
    if code in (2013,):
        return True
    return ("timed out" in msg or "timeout" in msg
            or "lost connection" in msg)


def error_fields(exc) -> tuple:
    if exc is None:
        return None, None
    return getattr(exc, "errno", None), str(exc)


def _normalize_statements(raw_stats: list, thresholds: dict,
                          timeout_exc=None) -> list[dict]:
    out = []
    total = len(raw_stats or [])
    for idx, m in enumerate(raw_stats or []):
        kind = m.get("statement_kind") or "read"
        exec_ms = m.get("exec_ms") or 0.0
        try:
            exec_ms = float(exec_ms)
        except (TypeError, ValueError):
            exec_ms = 0.0
        st = {
            "seq": m.get("seq", idx + 1),
            "kind": kind,
            "result_index": m.get("result_index"),
            "columns": list(m.get("columns") or []),
            "result_rows": m.get("result_rows"),
            "sql_preview": m.get("sql_preview") or "",
            "exec_ms": round(exec_ms, 1),
            "status": "ok",
            "error_stage": None,
            "error_code": None,
            "error_message": None,
        }
        if m.get("status") == "error":
            msg = m.get("error_message") or ""
            is_to = ("timeout" in str(msg).lower()
                     or "timed out" in str(msg).lower()
                     or (idx == total - 1 and timeout_exc is not None
                         and is_timeout_error(timeout_exc)))
            st["status"] = "timeout" if is_to else "error"
            st["error_stage"] = "query"
            st["error_code"] = m.get("error_code")
            st["error_message"] = msg
        elif exec_ms > float(thresholds.get("exec_slow_ms") or 0):
            st["status"] = "slow"
        out.append(st)
    return out


def rollup_status(statements: list, connect_slow: bool = False,
                  error_exc=None) -> str:
    if error_exc is not None:
        return "timeout" if is_timeout_error(error_exc) else "error"
    worst = "slow" if connect_slow else "ok"
    for st in statements or []:
        s = st.get("status") or "ok"
        if _STATUS_RANK.get(s, 0) > _STATUS_RANK.get(worst, 0):
            worst = s
    return worst


def _effective_only(thresholds: dict) -> dict:
    return {
        "connect_slow_ms": int(thresholds.get("connect_slow_ms") or 1000),
        "exec_slow_ms": int(thresholds.get("exec_slow_ms") or 3000),
        "probe_timeout_sec": int(thresholds.get("probe_timeout_sec") or 60),
    }


def _pool_connection_config(pool: dict) -> dict:
    """从连接池行构造连接参数（含代理字段，兼容 _new_raw_connection）。"""
    cfg = dict(pool)
    cfg["database"] = pool.get("database")
    if cfg["database"] is None:
        cfg["database"] = pool.get("database") or ""
    return cfg


def check_report(conn, report: dict, thresholds: dict = None) -> dict:
    """主动检测单份报表（只读/会话级）；写动作报表直接返回 skipped_write。"""
    report = dict(report or {})
    report_id = report.get("id")
    report_name = report.get("name") or f"#{report_id}"
    sql = report.get("sql_query") or ""
    pool_id = report.get("pool_id")
    if thresholds is None and pool_id is not None:
        thresholds = config_db.resolve_quality_thresholds(conn, pool_id)
    thresholds = thresholds or dict(config_db.QUALITY_SETTINGS_DEFAULTS)
    eff = _effective_only(thresholds)

    if is_write_report(sql):
        return {
            "report_id": report_id,
            "report_name": report_name,
            "pool_id": pool_id,
            "status": "skipped_write",
            "connect_ms": None,
            "connect_slow": False,
            "effective": eff,
            "has_write": True,
            "statements": [],
            "subtable_count": 0,
            "error_stage": None,
            "error_code": None,
            "error_message": "含写入动作语句，不执行主动检测",
        }

    base = {
        "report_id": report_id,
        "report_name": report_name,
        "pool_id": pool_id,
        "status": "error",
        "connect_ms": None,
        "connect_slow": False,
        "effective": eff,
        "has_write": False,
        "statements": [],
        "subtable_count": 0,
        "error_stage": None,
        "error_code": None,
        "error_message": None,
    }
    if pool_id is None:
        base["error_stage"] = "config"
        base["error_message"] = "报表未绑定连接池"
        return base
    pool = config_db.get_pool(conn, pool_id)
    if pool is None:
        base["error_stage"] = "config"
        base["error_message"] = "连接池不存在"
        return base

    timeout_sec = max(1, int(eff["probe_timeout_sec"]))
    mysql_conn = None
    t0 = time.perf_counter()
    try:
        mysql_conn = create_fresh_mysql_connection(
            _pool_connection_config(pool), read_timeout=timeout_sec,
            connection_timeout=timeout_sec)
        connect_ms = round((time.perf_counter() - t0) * 1000, 1)
    except Exception as e:
        connect_ms = round((time.perf_counter() - t0) * 1000, 1)
        code, msg = error_fields(e)
        base["connect_ms"] = connect_ms
        base["connect_slow"] = connect_ms > eff["connect_slow_ms"]
        base["status"] = "timeout" if is_timeout_error(e) else "error"
        base["error_stage"] = "connect"
        base["error_code"] = code
        base["error_message"] = msg
        return base

    base["connect_ms"] = connect_ms
    base["connect_slow"] = connect_ms > eff["connect_slow_ms"]
    stats: list = []
    caught = None
    try:
        # 不设置 SESSION READ ONLY：静态分类已排除持久写语句，会话级
        # `SET @变量` / 临时表语句在只读事务会被 MySQL 1792 误杀；
        # 检测使用全新独立连接 + 事务回滚 + 用完即关，无持久副作用。
        execute_mysql_query_timed(
            mysql_conn, sql, transactional=True, commit_on_success=False,
            stats=stats)
    except Exception as e:
        caught = e
    finally:
        try:
            if mysql_conn is not None:
                mysql_conn.close()
        except Exception:
            pass

    statements = _normalize_statements(stats, eff, timeout_exc=caught)
    base["statements"] = statements
    base["subtable_count"] = sum(
        1 for s in statements
        if s.get("result_index") is not None and s.get("kind") == "read")
    if caught is not None:
        code, msg = error_fields(caught)
        base["status"] = "timeout" if is_timeout_error(caught) else "error"
        base["error_stage"] = "query"
        base["error_code"] = code
        base["error_message"] = msg
    else:
        base["status"] = rollup_status(statements, base["connect_slow"])
    return base


def record_runtime_check(report: dict, pool_id, connect_ms, raw_stats: list,
                         error_exc=None, source: str = "report",
                         trigger_user: str = None,
                         transaction_rolled_back: bool = False) -> None:
    """记录写报表执行时检测（绝不抛出到报表执行路径）。"""
    try:
        thresholds = None
        conn = None
        try:
            conn = db.get_config_db()
            thresholds = config_db.resolve_quality_thresholds(conn, pool_id)
        except Exception:
            thresholds = dict(config_db.QUALITY_SETTINGS_DEFAULTS)
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        eff = _effective_only(thresholds)
        statements = _normalize_statements(raw_stats or [], eff,
                                           timeout_exc=error_exc)
        connect_ms = round(float(connect_ms or 0.0), 1)
        connect_slow = connect_ms > eff["connect_slow_ms"]
        status = rollup_status(statements, connect_slow, error_exc=error_exc)
        code, msg = error_fields(error_exc)
        event = {
            "report_id": report.get("id"),
            "report_name": report.get("name") or f"#{report.get('id')}",
            "pool_id": pool_id,
            "status": status,
            "connect_ms": connect_ms,
            "connect_slow": connect_slow,
            "effective": eff,
            "has_write": True,
            "write_statement_count": sum(
                1 for s in statements if s.get("kind") == "write"),
            "transaction_rolled_back": bool(transaction_rolled_back),
            "source": source,
            "trigger_user": trigger_user or "",
            "statements": statements,
            "subtable_count": sum(
                1 for s in statements
                if s.get("result_index") is not None
                and s.get("kind") == "read"),
            "error_stage": "query" if error_exc is not None else None,
            "error_code": code,
            "error_message": msg,
        }
        quality_store.record_runtime(event)
    except Exception:
        logging.exception("写入执行时质量检测记录失败 report=%s",
                          (report or {}).get("id"))


# ---------------------------------------------------------------------------
# 规则范围解析 / 运行记录 / 后台队列
# ---------------------------------------------------------------------------

def resolve_rule_reports(conn, rule: dict) -> tuple[list[dict], list[dict]]:
    """按规则范围返回 (可检测报表列表, 被排除的写报表列表)。"""
    scope = rule.get("scope_type") or "all"
    all_reports = config_db.get_all_reports(conn)
    if scope == "all":
        candidates = all_reports
    elif scope == "category":
        cid = rule.get("category_id")
        candidates = [r for r in all_reports
                      if cid is not None and r.get("category_id") == cid]
    else:
        wanted = list(rule.get("report_ids") or [])
        by_id = {r["id"]: r for r in all_reports}
        candidates = [by_id[rid] for rid in wanted if rid in by_id]
    included, skipped = [], []
    for r in candidates:
        if is_write_report(r.get("sql_query") or ""):
            skipped.append(r)
        else:
            included.append(r)
    return included, skipped


def resolve_report_ids(conn, report_ids) -> tuple[list[dict], list[dict]]:
    included, skipped = [], []
    by_id = {r["id"]: r for r in config_db.get_all_reports(conn)}
    seen = set()
    for raw in report_ids or []:
        try:
            rid = int(raw)
        except (TypeError, ValueError):
            continue
        if rid in seen or rid not in by_id:
            continue
        seen.add(rid)
        r = by_id[rid]
        if is_write_report(r.get("sql_query") or ""):
            skipped.append(r)
        else:
            included.append(r)
    return included, skipped


def _new_meta(included: list, skipped: list, rule: dict = None,
              trigger_type: str = "manual", trigger_user: str = None,
              schedule_id=None, source_report_id=None) -> dict:
    try:
        source_report_id = (int(source_report_id)
                            if source_report_id not in (None, "") else None)
    except (TypeError, ValueError):
        source_report_id = None
    return {
        "rule_id": (rule or {}).get("id"),
        "rule_name": (rule or {}).get("name") or "",
        "trigger_type": trigger_type,
        "trigger_user": trigger_user or "",
        "schedule_id": schedule_id,
        "source_report_id": source_report_id,
        "status": "running",
        "total_reports": len(included),
        "skipped_write": len(skipped),
        "skipped_write_names": [r.get("name") or f"#{r.get('id')}"
                                for r in skipped[:50]],
        "subtable_total": 0,
        "subtable_ok": 0,
        "subtable_slow": 0,
        "subtable_error": 0,
        "subtable_timeout": 0,
        "report_ok": 0,
        "report_slow": 0,
        "report_error": 0,
        "report_timeout": 0,
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S",
                                    time.localtime()),
        "finished_at": None,
    }


def _apply_result_to_meta(meta: dict, result: dict) -> None:
    status = result.get("status") or "error"
    if status == "ok":
        meta["report_ok"] = int(meta.get("report_ok", 0)) + 1
    elif status == "slow":
        meta["report_slow"] = int(meta.get("report_slow", 0)) + 1
    elif status == "timeout":
        meta["report_timeout"] = int(meta.get("report_timeout", 0)) + 1
    else:
        meta["report_error"] = int(meta.get("report_error", 0)) + 1
    for st in result.get("statements") or []:
        if st.get("result_index") is None or st.get("kind") != "read":
            continue
        meta["subtable_total"] = int(meta.get("subtable_total", 0)) + 1
        s = st.get("status") or "ok"
        key = {"ok": "subtable_ok", "slow": "subtable_slow",
               "error": "subtable_error", "timeout": "subtable_timeout"}.get(s)
        if key:
            meta[key] = int(meta.get(key, 0)) + 1


def _pending_result(r: dict, conn) -> dict:
    pool_id = r.get("pool_id")
    try:
        eff = _effective_only(config_db.resolve_quality_thresholds(conn, pool_id))
    except Exception:
        eff = _effective_only(config_db.get_quality_settings(conn))
    return {
        "report_id": r.get("id"),
        "report_name": r.get("name") or f"#{r.get('id')}",
        "pool_id": pool_id,
        "status": "pending",
        "connect_ms": None,
        "connect_slow": False,
        "effective": eff,
        "has_write": False,
        "statements": [],
        "subtable_count": 0,
        "error_stage": None,
        "error_code": None,
        "error_message": None,
    }


def _execute_run(run_id: str, results: list, meta: dict) -> None:
    conn = None
    try:
        conn = db.get_config_db()
        for idx, entry in enumerate(list(results)):
            rid = entry.get("report_id")
            results[idx] = dict(results[idx], status="running")
            quality_store.write_results(run_id, results, meta=meta)
            rpt = config_db.get_report(conn, rid)
            if rpt is None:
                result = {
                    "report_id": rid, "report_name": f"#{rid}",
                    "pool_id": None, "status": "error",
                    "connect_ms": None, "connect_slow": False,
                    "effective": _effective_only(
                        config_db.get_quality_settings(conn)),
                    "has_write": False, "statements": [],
                    "subtable_count": 0, "error_stage": "config",
                    "error_code": None, "error_message": "报表不存在",
                }
            else:
                try:
                    result = check_report(conn, rpt)
                except Exception as e:
                    logging.exception("质量检测报表 #%s 异常", rid)
                    code, msg = error_fields(e)
                    result = {
                        "report_id": rid,
                        "report_name": rpt.get("name") or f"#{rid}",
                        "pool_id": rpt.get("pool_id"), "status": "error",
                        "connect_ms": None, "connect_slow": False,
                        "effective": _effective_only(
                            config_db.get_quality_settings(conn)),
                        "has_write": False, "statements": [],
                        "subtable_count": 0, "error_stage": "internal",
                        "error_code": code, "error_message": msg,
                    }
            results[idx] = result
            _apply_result_to_meta(meta, result)
            quality_store.write_results(run_id, results, meta=meta)
        meta["status"] = "completed"
        meta["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S",
                                            time.localtime())
        quality_store.write_results(run_id, results, meta=meta)
        try:
            settings = config_db.get_quality_settings(conn)
            if int(settings.get("retention_days") or 0) > 0:
                quality_store.cleanup_old(int(settings["retention_days"]))
        except Exception:
            logging.warning("质量检测自动清理失败", exc_info=True)
    except Exception as e:
        logging.exception("质量检测运行 %s 失败", run_id)
        meta["status"] = "interrupted"
        meta["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S",
                                            time.localtime())
        meta["error"] = str(e)
        try:
            quality_store.update_run(run_id, meta=meta)
        except Exception:
            pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _create_and_prepare(conn, rule_id=None, report_ids=None,
                        trigger_type="manual", trigger_user=None,
                        schedule_id=None, source_report_id=None) -> tuple[str, list, dict]:
    rule = None
    if rule_id is not None:
        rule = config_db.get_quality_rule(conn, int(rule_id))
        if rule is None:
            raise ValueError("检测规则不存在")
        included, skipped = resolve_rule_reports(conn, rule)
    else:
        included, skipped = resolve_report_ids(conn, report_ids or [])
    meta = _new_meta(included, skipped, rule=rule,
                     trigger_type=trigger_type, trigger_user=trigger_user,
                     schedule_id=schedule_id,
                     source_report_id=source_report_id)
    doc = quality_store.create_run(meta)
    run_id = doc["run_id"]
    meta["run_id"] = run_id
    results = [_pending_result(r, conn) for r in included]
    quality_store.write_results(run_id, results, meta=meta)
    return run_id, results, meta


# ---- 后台队列（按 max_concurrency 控制同时运行的检测任务）----

_queue_lock = threading.Lock()
_pending_runs: deque = deque()
_active_runs = 0


def _start_one_locked() -> None:
    global _active_runs
    while _pending_runs:
        conn = None
        try:
            conn = db.get_config_db()
            limit = int(config_db.get_quality_settings(conn).get(
                "max_concurrency") or 1)
        except Exception:
            limit = 1
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        limit = max(1, min(limit, 16))
        if _active_runs >= limit:
            return
        run_id, results, meta = _pending_runs.popleft()
        _active_runs += 1

        def _worker(rid=run_id, res=results, m=meta):
            global _active_runs
            try:
                _execute_run(rid, res, m)
            finally:
                with _queue_lock:
                    _active_runs = max(0, _active_runs - 1)
                    _start_one_locked()

        t = threading.Thread(target=_worker, name=f"quality-{run_id}",
                             daemon=True)
        t.start()


def submit_run(conn, rule_id=None, report_ids=None, trigger_user=None,
               trigger_type="manual", source_report_id=None) -> str:
    """创建运行记录并加入后台队列，立即返回 run_id。"""
    run_id, results, meta = _create_and_prepare(
        conn, rule_id=rule_id, report_ids=report_ids,
        trigger_type=trigger_type, trigger_user=trigger_user,
        source_report_id=source_report_id)
    with _queue_lock:
        _pending_runs.append((run_id, results, meta))
        _start_one_locked()
    return run_id


def execute_rule_sync(conn, rule_id, trigger_type="schedule",
                      trigger_user="system", schedule_id=None) -> tuple:
    """调度器使用：同步执行规则并返回 (run_id, error_message|None)。"""
    run_id, results, meta = _create_and_prepare(
        conn, rule_id=rule_id, trigger_type=trigger_type,
        trigger_user=trigger_user, schedule_id=schedule_id)
    _execute_run(run_id, results, meta)
    if meta.get("status") != "completed":
        return run_id, meta.get("error") or "质量检测运行失败"
    return run_id, None
