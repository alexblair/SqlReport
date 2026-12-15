"""tests/test_static_cache_sweep.py — 静态缓存文件超期扫描测试。

覆盖：
- static_cache.is_expired：TTL 边界 / ttl=0 永不过期 / 版本不符 / 生成文件缺失
- ReportScheduler.run_static_cache_sweep：公开端点超期删除 + 审计、受保护端点
  跳过、ttl=0 与禁用端点跳过、单端点异常不中断
- _maybe_run_static_cache_sweep：独立节拍（未到点不重跑）
"""

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import api_handler
import scheduler
import static_cache

_TMP_ROOT = tempfile.mkdtemp(prefix="test_static_sweep_")
_TEST_CONFIG = {"enable": True, "dir": _TMP_ROOT}
NOW = 1_800_000_000.0


def _write_cache(name: str, content: str = None,
                 mtime: float = NOW - 100) -> str:
    # resolve_file_path 自己会补 .json，避免出现 name.json.json 的双后缀
    url_key = name[:-5] if name.endswith(".json") else name
    path = static_cache.resolve_file_path(f"api/fish/{url_key}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content or '{"meta": {"config_version": "v1"}, "data": []}')
    os.utime(path, (mtime, mtime))
    return path


class _ConfiguredCacheTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(static_cache, "get_static_cache_config",
                               return_value=_TEST_CONFIG)
        patcher.start()
        self.addCleanup(patcher.stop)


class TestIsExpired(_ConfiguredCacheTest):
    def test_fresh_file_not_expired(self):
        path = _write_cache("fresh.json")
        self.assertFalse(static_cache.is_expired(path, "v1", 1, now=NOW))

    def test_old_file_expired(self):
        path = _write_cache("old.json", mtime=NOW - 7200)
        self.assertTrue(static_cache.is_expired(path, "v1", 1, now=NOW))

    def test_ttl_zero_never_expires(self):
        path = _write_cache("never.json", mtime=NOW - 10000000)
        self.assertFalse(static_cache.is_expired(path, "v1", 0, now=NOW))

    def test_version_mismatch_expires(self):
        path = _write_cache("mismatch.json")
        self.assertTrue(static_cache.is_expired(path, "v2", 1, now=NOW))

    def test_missing_generation_file_expires(self):
        # 无 meta 节点 → 按版本文件判定；版本文件缺失即失效
        path = _write_cache("nover.json", '{"data": []}')
        self.assertTrue(static_cache.is_expired(path, "v1", 1, now=NOW))

    def test_missing_stable_file_not_expired(self):
        path = os.path.join(_TMP_ROOT, "api", "fish", "missing.json")
        self.assertFalse(static_cache.is_expired(path, "v1", 1, now=NOW))


class TestRunStaticCacheSweep(_ConfiguredCacheTest):
    def setUp(self):
        super().setUp()
        self.conn = MagicMock()
        self.sched = scheduler.ReportScheduler(tick_seconds=1, workers=1)

    def _ep(self, eid=1, path="/api/fish/demo", enabled=1, static_cache=1):
        return {"id": eid, "url_path": path, "enabled": enabled,
                "static_cache": static_cache, "report_id": 12}

    def _run(self, endpoints, report, public=True, version="v1"):
        with patch.object(scheduler.db, "get_config_db",
                          return_value=self.conn), \
                patch.object(scheduler.db, "get_all_api_endpoints",
                             return_value=endpoints), \
                patch.object(scheduler.db, "get_report", return_value=report), \
                patch.object(api_handler, "is_endpoint_public",
                             return_value=public), \
                patch.object(api_handler, "compute_static_config_version",
                             return_value=version), \
                patch.object(scheduler.config_db, "_write_audit_log") as audit:
            stats = self.sched.run_static_cache_sweep(now=NOW)
        return stats, audit

    def test_expired_public_file_removed_and_audited(self):
        path = _write_cache("demo.json", mtime=NOW - 7200)
        stats, audit = self._run(
            [self._ep()], {"id": 12, "cache_ttl_hours": 1})
        self.assertEqual(
            stats, {"checked": 1, "expired": 1, "removed": 1, "protected": 0})
        self.assertFalse(os.path.exists(path))
        self.assertEqual(audit.call_count, 1)
        self.assertEqual(audit.call_args.args[1], "expire_static_cache")
        self.assertEqual(audit.call_args.kwargs["log_type"], "scheduler")

    def test_protected_endpoint_skipped(self):
        path = _write_cache("demo.json", mtime=NOW - 7200)
        stats, audit = self._run(
            [self._ep()], {"id": 12, "cache_ttl_hours": 1}, public=False)
        # 受保护端点在判超期之前就跳过（回源会 401，无法触发重建）
        self.assertEqual(
            stats, {"checked": 1, "expired": 0, "removed": 0, "protected": 1})
        self.assertTrue(os.path.exists(path))
        audit.assert_not_called()

    def test_ttl_zero_and_disabled_endpoint_skipped(self):
        _write_cache("demo.json", mtime=NOW - 7200)
        stats, _ = self._run(
            [self._ep(), self._ep(eid=2, enabled=0)],
            {"id": 12, "cache_ttl_hours": 0})
        self.assertEqual(
            stats, {"checked": 0, "expired": 0, "removed": 0, "protected": 0})

    def test_single_endpoint_exception_does_not_break_loop(self):
        good_path = _write_cache("demo.json", mtime=NOW - 7200)
        with patch.object(scheduler.db, "get_config_db",
                          return_value=self.conn), \
                patch.object(scheduler.db, "get_all_api_endpoints",
                             return_value=[self._ep(), self._ep(eid=2)]), \
                patch.object(scheduler.db, "get_report",
                             side_effect=[{"id": 12, "cache_ttl_hours": 1},
                                          RuntimeError("boom")]), \
                patch.object(api_handler, "is_endpoint_public",
                             return_value=True), \
                patch.object(api_handler, "compute_static_config_version",
                             return_value="v1"), \
                patch.object(scheduler.config_db, "_write_audit_log"):
            stats = self.sched.run_static_cache_sweep(now=NOW)
        self.assertEqual(stats["removed"], 1)
        self.assertFalse(os.path.exists(good_path))

    def test_independent_interval(self):
        with patch.object(scheduler, "_STATIC_SWEEP_INTERVAL_SECONDS", 0.05), \
                patch.object(self.sched, "run_static_cache_sweep",
                             return_value={"removed": 1}) as run:
            self.sched._next_static_sweep_at = 0.0
            first = self.sched._maybe_run_static_cache_sweep(now=NOW)
            second = self.sched._maybe_run_static_cache_sweep(now=NOW)
        self.assertEqual(first, {"removed": 1})
        self.assertEqual(second, {})
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
