"""test_report_badges_parity.py — 报表中心与报表管理标识统一门禁。

约束：报表中心（report.render_report_selector）与报表管理
（config.render_reports_page）的标识逻辑必须来自唯一实现
render.build_report_badges_html；报表管理允许追加连接池/分页等特有标识，
但报表中心有的标识一个都不能少。

覆盖：
- 五类标识（写状态三态 / 定时 / 保活 / 缓存详细文案 / API 摘要）单一实现
- 报表中心卡片、报表管理卡片视图与列表视图三处渲染结果逐项比对
- 仅启用定时任务出「定时」徽标（停用任务不出）
"""

import unittest

import config
import report
from render import build_report_api_summary, build_report_badges_html
from tests import BaseConfigTest


_SCHEDULE_DDL = """
CREATE TABLE IF NOT EXISTS report_schedules (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT    NOT NULL DEFAULT '',
    schedule_type    TEXT    NOT NULL DEFAULT 'interval',
    interval_minutes INTEGER NOT NULL DEFAULT 60,
    daily_time       TEXT    NOT NULL DEFAULT '08:00',
    misfire_policy   TEXT    NOT NULL DEFAULT 'skip',
    enabled          INTEGER NOT NULL DEFAULT 1,
    exclusions       TEXT,
    audit_enabled    INTEGER NOT NULL DEFAULT 0,
    next_run_at      REAL,
    last_run_at      REAL,
    last_status      TEXT,
    last_error       TEXT,
    fail_count       INTEGER NOT NULL DEFAULT 0,
    last_duration_ms INTEGER,
    created_at       TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at       TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS schedule_reports (
    schedule_id INTEGER NOT NULL,
    report_id   INTEGER NOT NULL,
    order_index INTEGER NOT NULL DEFAULT 0,
    enabled     INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (schedule_id, report_id)
);
"""


class TestBuildReportBadgesHtml(unittest.TestCase):
    """统一标识生成器单元测试"""

    def test_write_tristate(self):
        """纯读无写标 / 含写放行红标 / 含写拒绝黄标"""
        read_only = build_report_badges_html({"sql_query": "SELECT 1", "allow_write": 0})
        self.assertNotIn("写操作", read_only)
        self.assertNotIn("禁止写", read_only)
        self.assertIn('<span class="badge badge-danger">写操作</span>',
                      build_report_badges_html({"sql_query": "UPDATE t SET a=1", "allow_write": 1}))
        self.assertIn('<span class="badge badge-warn">禁止写</span>',
                      build_report_badges_html({"sql_query": "UPDATE t SET a=1", "allow_write": 0}))

    def test_cache_detail_card_and_list(self):
        """缓存文案与报表管理一致：Xh / 永久 / 不缓存，两形态分别用 badge / cfg-chip"""
        cases = [
            ({"prefer_cache": 1, "cache_ttl_hours": 6}, "缓存 6h"),
            ({"prefer_cache": 1, "cache_ttl_hours": 0}, "缓存 永久"),
            ({"prefer_cache": 0, "cache_ttl_hours": 6}, "不缓存"),
        ]
        for r, text in cases:
            with self.subTest(text=text):
                card = build_report_badges_html(r, form="card")
                rows = build_report_badges_html(r, form="list")
                self.assertIn(f'<span class="badge badge-ok">{text}</span>'
                              if text != "不缓存" else
                              f'<span class="badge badge-neutral">{text}</span>', card)
                self.assertIn(f'<span class="cfg-chip ok">{text}</span>'
                              if text != "不缓存" else
                              f'<span class="cfg-chip">{text}</span>', rows)

    def test_sched_keepalive_and_api_summary(self):
        """定时/保活文字标签 + 报表管理格式 API 摘要"""
        eps = [
            {"name": "A", "url_path": "/api/a", "output_format": "json", "enabled": 1},
            {"name": "B", "url_path": "/api/b", "output_format": "csv", "enabled": 0},
        ]
        html = build_report_badges_html(
            {"sql_query": "SELECT 1", "keepalive_enabled": 1,
             "prefer_cache": 1, "cache_ttl_hours": 6},
            is_scheduled=True, api_endpoints=eps, form="card")
        self.assertIn('<span class="badge badge-warn">定时</span>', html)
        self.assertIn('<span class="badge badge-ok">保活</span>', html)
        self.assertIn('<span class="badge badge-ok">缓存 6h</span>', html)
        self.assertIn("🔌 2 个接口 (1启用 / 1禁用)", html)
        self.assertIn("[禁用] B (/api/b) - csv", html)
        text, tooltip = build_report_api_summary([])
        self.assertEqual(text, "")
        self.assertEqual(tooltip, "")
        no_api = build_report_badges_html(
            {"sql_query": "SELECT 1", "prefer_cache": 1, "cache_ttl_hours": 6})
        self.assertIn("缓存 6h", no_api)
        self.assertNotIn("badge-info", no_api)
        self.assertNotIn("—", no_api)

    def test_fixed_order(self):
        """标识顺序固定：写状态 → 定时 → 保活 → 缓存 → API"""
        html = build_report_badges_html(
            {"sql_query": "DELETE FROM t", "allow_write": 1,
             "keepalive_enabled": 1, "prefer_cache": 1, "cache_ttl_hours": 2},
            is_scheduled=True,
            api_endpoints=[{"name": "A", "url_path": "/api/a", "enabled": 1}])
        self.assertLess(html.index('badge-danger">写操作'), html.index('badge-warn">定时'))
        self.assertLess(html.index('badge-warn">定时'), html.index('badge-ok">保活'))
        self.assertLess(html.index('badge-ok">保活'), html.index('缓存 2h'))
        self.assertLess(html.index('缓存 2h'), html.index("🔌 1 个接口"))


class TestBadgeParity(BaseConfigTest):
    """两页真实渲染结果一致性（报表中心 / 报表管理列表与卡片视图）"""

    def setUp(self):
        super().setUp()
        self.conn.executescript(_SCHEDULE_DDL)
        self.conn.commit()

    def _add_report(self, name, sql="SELECT 1", **kw):
        rid = self.conn.execute(
            "INSERT INTO report_configs "
            "(name, sql_query, default_page_size, pool_id, prefer_cache, "
            "cache_ttl_hours, allow_write, allow_all_output, max_rows, "
            "keepalive_enabled, sort_order) VALUES (?,?,20,NULL,?,?,?,1,100000,?,?)",
            (name, sql, kw.get("prefer_cache", 1), kw.get("cache_ttl_hours", 0),
             kw.get("allow_write", 0), kw.get("keepalive_enabled", 0),
             kw.get("sort_order", 0))).lastrowid
        self.conn.commit()
        return rid

    def _add_schedule(self, report_id, enabled=1):
        sid = self.conn.execute(
            "INSERT INTO report_schedules (name, enabled) VALUES (?, ?)",
            (f"sched-{report_id}", enabled)).lastrowid
        self.conn.execute(
            "INSERT INTO schedule_reports (schedule_id, report_id) VALUES (?, ?)",
            (sid, report_id))
        self.conn.commit()

    def _add_endpoint(self, report_id, name, enabled=1):
        self.conn.execute(
            "INSERT INTO api_endpoints (report_id, name, url_path, enabled) "
            "VALUES (?, ?, ?, ?)",
            (report_id, name, f"/api/{name}", enabled))
        self.conn.commit()

    def test_all_badges_equal_across_pages_and_views(self):
        """报表中心卡片、报表管理卡片/列表视图的公共标识逐字一致"""
        r_write = self._add_report("含写报表", "UPDATE t SET a=1",
                                   allow_write=1, prefer_cache=1, cache_ttl_hours=6,
                                   keepalive_enabled=1, sort_order=1)
        r_deny = self._add_report("禁写报表", "DELETE FROM t",
                                  allow_write=0, prefer_cache=0, sort_order=2)
        r_read = self._add_report("只读报表", "SELECT 1",
                                  allow_write=0, prefer_cache=1, cache_ttl_hours=0,
                                  keepalive_enabled=1, sort_order=3)
        self._add_schedule(r_write, enabled=1)
        self._add_schedule(r_deny, enabled=0)  # 停用任务不得出「定时」
        self._add_endpoint(r_write, "ep-a", enabled=1)
        self._add_endpoint(r_write, "ep-b", enabled=0)

        center = report.render_report_selector(self.conn)
        config_html = config.render_reports_page(self.conn)

        for rid, is_sched, eps in (
                (r_write, True, [
                    {"name": "ep-a", "url_path": "/api/ep-a", "enabled": 1},
                    {"name": "ep-b", "url_path": "/api/ep-b", "enabled": 0}]),
                (r_deny, False, []),
                (r_read, False, [])):
            r = dict(self.conn.execute(
                "SELECT * FROM report_configs WHERE id=?", (rid,)).fetchone())
            expected_card = build_report_badges_html(
                r, is_scheduled=is_sched, api_endpoints=eps, form="card")
            expected_list = build_report_badges_html(
                r, is_scheduled=is_sched, api_endpoints=eps, form="list")
            with self.subTest(report=rid):
                self.assertIn(expected_card, center)
                self.assertIn(expected_card, config_html)
                self.assertIn(expected_list, config_html)

        # 停用任务与旧图标徽标不再出现（报表管理双视图各渲一份，故计数 ×2）
        self.assertEqual(config_html.count('<span class="badge badge-warn">定时</span>'), 2)
        self.assertEqual(center.count('<span class="badge badge-warn">定时</span>'), 1)
        self.assertNotIn("已配置定时执行", config_html)
        self.assertNotIn("已开启缓存保活", config_html)


if __name__ == "__main__":
    unittest.main()
