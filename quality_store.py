"""报表质量检测结果文件存储。

结果不写配置库、不使用 SQLite：每次运行/执行时检测落独立 JSON 文件，
通过临时文件 + 原子重命名写入，便于 SMB 环境读取且避免数据库膨胀。
"""

from __future__ import annotations

import datetime as _dt
import glob
import json
import logging
import os
import random
import string
import threading
import time

_RUNS_DIR = "runs"
_RUNTIME_DIR = "runtime"
_WRITE_LOCK = threading.Lock()


def _default_storage_dir() -> str:
    env_dir = os.environ.get("SQLREPORT_QUALITY_DIR")
    if env_dir:
        return env_dir
    try:
        import app_config
        cfg = app_config.get_config().get("quality", {}) or {}
        configured = cfg.get("storage_dir")
        if configured:
            if os.path.isabs(configured):
                return configured
            return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                configured)
    except Exception:
        pass
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "quality-results")


def get_storage_dir() -> str:
    """返回结果存储根目录（不存在时自动创建）。"""
    path = _default_storage_dir()
    os.makedirs(path, exist_ok=True)
    return path


def _atomic_write_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _read_json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logging.warning("读取质量检测结果失败 %s: %s", path, e)
        return None


def _today_str() -> str:
    return time.strftime("%Y-%m-%d", time.localtime())


def new_run_id() -> str:
    suffix = "".join(random.choice(string.ascii_lowercase + string.digits)
                     for _ in range(6))
    return time.strftime("%Y%m%d-%H%M%S", time.localtime()) + "-" + suffix


def _run_dir(run_id: str, started_at: str = None) -> str:
    root = get_storage_dir()
    if started_at:
        date = str(started_at)[:10]
    else:
        date = _today_str()
    return os.path.join(root, _RUNS_DIR, date, run_id)


def _is_safe_run_id(run_id) -> bool:
    """run_id 只能作为单一路径段且不能含 glob 元字符（防路径穿越/通配删除）。"""
    if not isinstance(run_id, str) or not run_id or run_id in (".", ".."):
        return False
    if "/" in run_id or "\\" in run_id or ".." in run_id:
        return False
    return not any(ch in run_id for ch in "*?[]")


def _find_run_dir(run_id: str) -> str | None:
    if not _is_safe_run_id(run_id):
        return None
    root = get_storage_dir()
    root_real = os.path.realpath(root)
    pattern = os.path.join(root, _RUNS_DIR, "*", run_id)
    matches = glob.glob(pattern)
    if not matches:
        # run_id 可能在写入 meta 前尚未带日期；按 run_id 前缀搜索兜底
        pattern = os.path.join(root, _RUNS_DIR, "*", f"{run_id}*")
        matches = sorted(glob.glob(pattern))
    for match in reversed(matches):
        if not os.path.isdir(match):
            continue
        real = os.path.realpath(match)
        if real == root_real or real.startswith(root_real + os.sep):
            return match
    return None


def create_run(meta: dict) -> dict:
    """创建一次运行记录（meta.json 初始状态）。

    返回写入后的 meta（含 run_id/started_at/status）。
    """
    run_id = meta.get("run_id") or new_run_id()
    started_at = meta.get("started_at") or time.strftime(
        "%Y-%m-%d %H:%M:%S", time.localtime())
    doc = dict(meta)
    doc["run_id"] = run_id
    doc["started_at"] = started_at
    doc.setdefault("status", "running")
    doc.setdefault("finished_at", None)
    date = started_at[:10]
    d = os.path.join(get_storage_dir(), _RUNS_DIR, date, run_id)
    os.makedirs(d, exist_ok=True)
    _atomic_write_json(os.path.join(d, "meta.json"), doc)
    _atomic_write_json(os.path.join(d, "results.json"), [])
    return doc


def update_run(run_id: str, meta: dict = None, results: list = None) -> None:
    d = _find_run_dir(run_id)
    if not d:
        logging.warning("质量检测运行记录不存在: %s", run_id)
        return
    if meta is not None:
        _atomic_write_json(os.path.join(d, "meta.json"), meta)
    if results is not None:
        _atomic_write_json(os.path.join(d, "results.json"), results)


def write_results(run_id: str, results: list, meta: dict = None) -> None:
    """原子覆盖写运行明细（可同时更新 meta）；用于初始占位/逐项状态刷新。"""
    with _WRITE_LOCK:
        d = _find_run_dir(run_id)
        if not d:
            logging.warning("质量检测运行记录不存在: %s", run_id)
            return
        _atomic_write_json(os.path.join(d, "results.json"), results)
        if meta is not None:
            _atomic_write_json(os.path.join(d, "meta.json"), meta)


def append_result(run_id: str, result: dict, meta: dict = None) -> list:
    """追加一条报表明细并可选更新 meta；返回最新 results 列表。"""
    with _WRITE_LOCK:
        d = _find_run_dir(run_id)
        if not d:
            logging.warning("质量检测运行记录不存在: %s", run_id)
            return []
        results = _read_json(os.path.join(d, "results.json")) or []
        results.append(result)
        _atomic_write_json(os.path.join(d, "results.json"), results)
        if meta is not None:
            _atomic_write_json(os.path.join(d, "meta.json"), meta)
        return results


def get_run(run_id: str) -> dict | None:
    d = _find_run_dir(run_id)
    if not d:
        return None
    meta = _read_json(os.path.join(d, "meta.json"))
    if not isinstance(meta, dict):
        return None
    results = _read_json(os.path.join(d, "results.json"))
    if not isinstance(results, list):
        results = []
    return {"meta": meta, "results": results}


def _date_dirs(kind: str) -> list[tuple[str, str]]:
    root = os.path.join(get_storage_dir(), kind)
    if not os.path.isdir(root):
        return []
    out = []
    for name in os.listdir(root):
        full = os.path.join(root, name)
        if os.path.isdir(full) and len(name) == 10 and name[4] == "-":
            out.append((name, full))
    out.sort(reverse=True)
    return out


def list_runs(limit: int = 200) -> list[dict]:
    """列出运行记录 meta（按开始时间倒序，跳过损坏目录）。"""
    items = []
    for _date, date_dir in _date_dirs(_RUNS_DIR):
        try:
            names = sorted(os.listdir(date_dir), reverse=True)
        except Exception:
            continue
        for run_id in names:
            meta = _read_json(os.path.join(date_dir, run_id, "meta.json"))
            if isinstance(meta, dict):
                items.append(meta)
            if len(items) >= limit:
                return items
    items.sort(key=lambda m: str(m.get("started_at") or ""), reverse=True)
    return items[:limit]


def record_runtime(event: dict) -> str:
    """记录一条写报表执行时检测事件，返回文件路径。"""
    ts = time.time()
    date = time.strftime("%Y-%m-%d", time.localtime(ts))
    rid = event.get("report_id")
    filename = f"{int(ts * 1000)}-r{rid}-{new_run_id().split('-')[-1]}.json"
    path = os.path.join(get_storage_dir(), _RUNTIME_DIR, date, filename)
    doc = dict(event)
    doc.setdefault("checked_at", time.strftime("%Y-%m-%d %H:%M:%S",
                                               time.localtime(ts)))
    _atomic_write_json(path, doc)
    return path


def list_runtime(limit: int = 200, report_id: int | None = None) -> list[dict]:
    """列出执行时检测记录（按时间倒序）。"""
    items = []
    for _date, date_dir in _date_dirs(_RUNTIME_DIR):
        try:
            names = sorted(os.listdir(date_dir), reverse=True)
        except Exception:
            continue
        for name in names:
            if not name.endswith(".json"):
                continue
            doc = _read_json(os.path.join(date_dir, name))
            if not isinstance(doc, dict):
                continue
            if report_id is not None and int(doc.get("report_id") or 0) != int(report_id):
                continue
            items.append(doc)
            if len(items) >= limit:
                return items
    items.sort(key=lambda d: str(d.get("checked_at") or ""), reverse=True)
    return items[:limit]


def cleanup_old(days: int) -> dict:
    """删除 N 天前（按日期目录）的运行记录与执行时检测记录。

    days == 0 等价于删除全部历史结果；days < 0 拒绝。
    自动清理只在 retention_days > 0 时调用，不会被 0 误触发。
    """
    try:
        days = int(days)
    except (TypeError, ValueError):
        raise ValueError("清理天数必须是整数")
    if days < 0:
        raise ValueError("清理天数不能小于 0")
    cutoff_s = None
    if days > 0:
        cutoff = _dt.date.today() - _dt.timedelta(days=days)
        cutoff_s = cutoff.isoformat()

    def _clean(kind: str) -> int:
        removed = 0
        for date_name, full in _date_dirs(kind):
            if cutoff_s is None or date_name < cutoff_s:
                try:
                    import shutil
                    shutil.rmtree(full)
                    removed += 1
                except Exception as e:
                    logging.warning("清理质量检测结果失败 %s: %s", full, e)
        return removed

    return {"removed_runs": _clean(_RUNS_DIR),
            "removed_runtime": _clean(_RUNTIME_DIR),
            "cutoff": cutoff_s}


def delete_runs(run_ids: list) -> dict:
    """按 run_id 删除运行记录目录；正在运行的记录跳过不删。

    返回 {"removed": N, "skipped_running": M, "missing": K}。
    """
    import shutil
    root = os.path.realpath(get_storage_dir())
    removed = skipped_running = missing = 0
    for raw in run_ids or []:
        rid = str(raw or "").strip()
        if not _is_safe_run_id(rid):
            continue
        d = _find_run_dir(rid)
        if not d:
            missing += 1
            continue
        real = os.path.realpath(d)
        if not (real == root or real.startswith(root + os.sep)):
            continue
        meta = _read_json(os.path.join(d, "meta.json")) or {}
        if meta.get("status") == "running":
            skipped_running += 1
            continue
        try:
            shutil.rmtree(d)
            removed += 1
        except Exception:
            logging.warning("删除质量检测运行记录失败: %s", d)
    return {"removed": removed, "skipped_running": skipped_running,
            "missing": missing}


def mark_interrupted() -> int:
    """服务启动时把残留 running 运行标记为 interrupted；返回处理数。"""
    changed = 0
    for meta in list_runs(limit=10000):
        if meta.get("status") == "running":
            meta["status"] = "interrupted"
            meta["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S",
                                                time.localtime())
            try:
                update_run(meta["run_id"], meta=meta)
                changed += 1
            except Exception:
                logging.warning("标记中断运行失败: %s", meta.get("run_id"))
    return changed
