"""报表质量检测：存储、逐子表/语句计时、阈值覆盖、规则与调度接入。"""

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import config_db
import db
import quality_check
import quality_page
import quality_store
import scheduler
from tests.test_base import BaseConfigTest, BaseReportTest


class _FakeCursor:
    def execute(self, *a, **kw):
        return self

    def close(self):
        pass


class _FakeConn:
    def __init__(self):
        self.closed = False

    def cursor(self):
        return _FakeCursor()

    def close(self):
        self.closed = True


class TestQualityStore(BaseConfigTest):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir_patch = patch.object(
            quality_store, "_default_storage_dir", return_value=self.tmp.name)
        self.dir_patch.start()

    def tearDown(self):
        self.dir_patch.stop()
        self.tmp.cleanup()
        super().tearDown()

    def test_run_and_runtime_file_roundtrip(self):
        meta = {"rule_name": "规则A", "trigger_type": "manual",
                "total_reports": 1}
        doc = quality_store.create_run(meta)
        run_id = doc["run_id"]
        quality_store.append_result(run_id, {"report_id": 1, "status": "ok",
                                             "statements": []})
        got = quality_store.get_run(run_id)
        self.assertIsNotNone(got)
        self.assertEqual(got["meta"]["run_id"], run_id)
        self.assertEqual(len(got["results"]), 1)
        self.assertEqual(quality_store.list_runs()[0]["run_id"], run_id)
        quality_store.record_runtime({"report_id": 1, "status": "ok",
                                      "checked_at": "2026-12-24 10:00:00"})
        rt = quality_store.list_runtime()
        self.assertEqual(len(rt), 1)
        self.assertEqual(rt[0]["report_id"], 1)

    def test_delete_runs(self):
        r1 = quality_store.create_run({"total_reports": 0,
                                       "status": "completed"})["run_id"]
        r2 = quality_store.create_run({"total_reports": 0,
                                       "status": "completed"})["run_id"]
        quality_store.create_run({"total_reports": 0, "status": "running"})
        st = quality_store.delete_runs([r1, r2])
        self.assertEqual(st["removed"], 2)
        self.assertIsNone(quality_store.get_run(r1))
        # 运行中的记录不删
        runs = quality_store.list_runs()
        running = [m for m in runs if m.get("status") == "running"]
        self.assertEqual(len(running), 1)
        st2 = quality_store.delete_runs([running[0]["run_id"]])
        self.assertEqual(st2["skipped_running"], 1)
        self.assertIsNotNone(quality_store.get_run(running[0]["run_id"]))
        # 非法路径不处理
        self.assertEqual(quality_store.delete_runs(["../etc"])["removed"], 0)
        # glob 元字符不得匹配并误删真实记录
        self.assertEqual(quality_store.delete_runs(["*"])["removed"], 0)
        self.assertEqual(quality_store.delete_runs(["?"])["removed"], 0)
        self.assertIsNotNone(quality_store.get_run(running[0]["run_id"]))

    def test_get_run_rejects_path_traversal(self):
        # 在 runs 目录外放一个伪造 run，禁止通过 ../../ 读取
        outside = os.path.join(self.tmp.name, "target")
        os.makedirs(outside)
        with open(os.path.join(outside, "meta.json"), "w") as f:
            f.write('{"run_id": "target"}')
        with open(os.path.join(outside, "results.json"), "w") as f:
            f.write("[]")
        self.assertIsNone(quality_store.get_run("../../target"))
        self.assertIsNone(quality_store._find_run_dir("*"))
        self.assertIsNone(quality_store._find_run_dir("?"))

    def test_mark_interrupted_and_cleanup(self):
        doc = quality_store.create_run({"total_reports": 0})
        self.assertEqual(quality_store.mark_interrupted(), 1)
        self.assertEqual(quality_store.get_run(doc["run_id"])["meta"]["status"],
                         "interrupted")
        # 伪造 10 天前目录并清理
        import time
        old_date = time.strftime("%Y-%m-%d", time.localtime(time.time() - 10 * 86400))
        old_dir = os.path.join(self.tmp.name, "runs", old_date, "old-run")
        os.makedirs(old_dir)
        with open(os.path.join(old_dir, "meta.json"), "w") as f:
            f.write("{}")
        st = quality_store.cleanup_old(5)
        self.assertEqual(st["removed_runs"], 1)
        # 0 等价于全部删除；负数拒绝
        st0 = quality_store.cleanup_old(0)
        self.assertEqual(quality_store.list_runs(), [])
        self.assertEqual(quality_store.list_runtime(), [])
        self.assertIsNone(st0["cutoff"])
        with self.assertRaises(ValueError):
            quality_store.cleanup_old(-1)


class TestQualityCheck(BaseReportTest):
    def setUp(self):
        super().setUp()
        self.qdir = tempfile.TemporaryDirectory()
        self.qdir_patch = patch.object(
            quality_store, "_default_storage_dir",
            return_value=self.qdir.name)
        self.qdir_patch.start()
        self.write_rid = db.add_report(
            self.conn, "写报表", "UPDATE t SET x=1; SELECT 1", 20,
            self.pool_id)
        self.multi_rid = db.add_report(
            self.conn, "多子表", "SET @x=1; SELECT 1; SELECT 2", 20,
            self.pool_id)

    def tearDown(self):
        self.qdir_patch.stop()
        self.qdir.cleanup()
        super().tearDown()

    def test_write_report_skipped_without_connecting(self):
        rpt = db.get_report(self.conn, self.write_rid)
        with patch.object(quality_check, "create_fresh_mysql_connection") as mk:
            res = quality_check.check_report(self.conn, rpt)
        self.assertEqual(res["status"], "skipped_write")
        self.assertTrue(res["has_write"])
        mk.assert_not_called()

    def test_multi_subtable_slow_and_error(self):
        rpt = db.get_report(self.conn, self.multi_rid)
        fake = _FakeConn()

        def fake_exec(conn, sql, transactional=False, commit_on_success=True,
                      stats=None):
            stats.extend([
                {"seq": 1, "statement_kind": "session", "sql_preview": "SET",
                 "exec_ms": 2.0, "status": "ok", "result_index": None,
                 "columns": [], "result_rows": None},
                {"seq": 2, "statement_kind": "read", "sql_preview": "SELECT",
                 "exec_ms": 860.0, "status": "ok", "result_index": 0,
                 "columns": ["a"], "result_rows": 1},
                {"seq": 3, "statement_kind": "read", "sql_preview": "SELECT",
                 "exec_ms": 4210.0, "status": "ok", "result_index": 1,
                 "columns": ["b"], "result_rows": 2},
            ])
            return [{"columns": ["a"], "rows": [(1,)]},
                    {"columns": ["b"], "rows": [(2,), (3,)]}]

        with patch.object(quality_check, "create_fresh_mysql_connection",
                          return_value=fake), \
                patch.object(quality_check, "execute_mysql_query_timed",
                             side_effect=fake_exec):
            res = quality_check.check_report(self.conn, rpt)
        self.assertEqual(res["status"], "slow")
        self.assertEqual(res["subtable_count"], 2)
        self.assertEqual(res["statements"][0]["kind"], "session")
        self.assertEqual(res["statements"][1]["status"], "ok")
        self.assertEqual(res["statements"][2]["status"], "slow")
        self.assertTrue(fake.closed)

    def test_query_error_marks_statement_and_report(self):
        rpt = db.get_report(self.conn, self.multi_rid)
        fake = _FakeConn()

        def fake_exec(conn, sql, transactional=False, commit_on_success=True,
                      stats=None):
            stats.extend([
                {"seq": 1, "statement_kind": "read", "sql_preview": "SELECT",
                 "exec_ms": 35.0, "status": "error", "result_index": None,
                 "columns": [], "result_rows": None, "error_code": 1054,
                 "error_message": "Unknown column 'amount'"},
            ])
            raise RuntimeError("1054 Unknown column 'amount'")

        with patch.object(quality_check, "create_fresh_mysql_connection",
                          return_value=fake), \
                patch.object(quality_check, "execute_mysql_query_timed",
                             side_effect=fake_exec):
            res = quality_check.check_report(self.conn, rpt)
        self.assertEqual(res["status"], "error")
        self.assertEqual(res["statements"][0]["status"], "error")
        self.assertEqual(res["statements"][0]["error_code"], 1054)

    def test_dynamic_default_and_pool_override(self):
        pid = self.pool_id
        # 池上插入自定义覆盖列（BaseConfigTest 用 init_db 已含迁移 21 列）
        cfg = db.get_pool_quality_config(self.conn, pid)
        self.assertTrue(cfg["use_default"])
        db.update_quality_settings(self.conn, {"connect_slow_ms": 500,
                                               "exec_slow_ms": 1500,
                                               "probe_timeout_sec": 30})
        eff = db.resolve_quality_thresholds(self.conn, pid)
        self.assertEqual(eff["connect_slow_ms"], 500)
        self.assertEqual(eff["exec_slow_ms"], 1500)
        db.update_pool_quality_config(self.conn, pid, False, 800, 2500, 45)
        eff = db.resolve_quality_thresholds(self.conn, pid)
        self.assertEqual(eff["connect_slow_ms"], 800)
        self.assertEqual(eff["source"], "custom")
        db.update_quality_settings(self.conn, {"connect_slow_ms": 700})
        eff = db.resolve_quality_thresholds(self.conn, pid)
        self.assertEqual(eff["connect_slow_ms"], 800)  # 自定义不受全局变化影响
        db.update_pool_quality_config(self.conn, pid, True)
        eff = db.resolve_quality_thresholds(self.conn, pid)
        self.assertEqual(eff["connect_slow_ms"], 700)  # 切回后动态跟随全局
        self.assertEqual(eff["source"], "default")

    def test_runtime_record_event(self):
        rpt = db.get_report(self.conn, self.multi_rid)
        with patch.object(quality_check.db, "get_config_db",
                          return_value=MagicMock(close=lambda: None)), \
                patch.object(quality_check.config_db,
                             "resolve_quality_thresholds",
                             return_value=dict(config_db.QUALITY_SETTINGS_DEFAULTS)), \
                patch.object(quality_store, "record_runtime") as rec:
            quality_check.record_runtime_check(
                rpt, self.pool_id, 88.0,
                [{"seq": 1, "statement_kind": "write", "exec_ms": 120.0,
                  "status": "ok", "result_index": None, "columns": [],
                  "result_rows": None},
                 {"seq": 2, "statement_kind": "read", "exec_ms": 3500.0,
                  "status": "ok", "result_index": 0, "columns": ["a"],
                  "result_rows": 1}],
                source="report_execute")
        rec.assert_called_once()
        ev = rec.call_args[0][0]
        self.assertEqual(ev["write_statement_count"], 1)
        self.assertEqual(ev["status"], "slow")
        self.assertEqual(ev["subtable_count"], 1)

    def test_rules_scope_excludes_write_reports_and_schedule(self):
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS report_schedules ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT NOT NULL DEFAULT '', "
            "schedule_type TEXT NOT NULL DEFAULT 'interval', "
            "interval_minutes INTEGER NOT NULL DEFAULT 60, "
            "daily_time TEXT NOT NULL DEFAULT '08:00', "
            "misfire_policy TEXT NOT NULL DEFAULT 'skip', "
            "enabled INTEGER NOT NULL DEFAULT 1, exclusions TEXT, "
            "audit_enabled INTEGER NOT NULL DEFAULT 0, next_run_at REAL, "
            "last_run_at REAL, last_status TEXT, last_error TEXT, "
            "fail_count INTEGER NOT NULL DEFAULT 0, last_duration_ms INTEGER, "
            "task_type TEXT NOT NULL DEFAULT 'report', quality_rule_id INTEGER, "
            "created_at TEXT, updated_at TEXT)")
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schedule_reports ("
            "schedule_id INTEGER NOT NULL, report_id INTEGER NOT NULL, "
            "order_index INTEGER NOT NULL DEFAULT 0, "
            "enabled INTEGER NOT NULL DEFAULT 1, "
            "PRIMARY KEY (schedule_id, report_id))")
        self.conn.commit()
        rid = db.save_quality_rule(
            self.conn, "规则1", scope_type="all", session_user="admin")
        rule = db.get_quality_rule(self.conn, rid)
        included, skipped = quality_check.resolve_rule_reports(self.conn, rule)
        ids = {r["id"] for r in included}
        self.assertNotIn(self.write_rid, ids)
        self.assertIn(self.multi_rid, ids)
        self.assertEqual({r["id"] for r in skipped}, {self.write_rid})
        sid = db.upsert_schedule(
            self.conn, name="质量任务", schedule_type="daily",
            daily_time="08:00", task_type="quality",
            quality_rule_id=rid, next_run_at=None, session_user="admin")
        sched = db.get_all_schedules(self.conn)[0]
        self.assertEqual(sched["task_type"], "quality")
        self.assertEqual(sched["quality_rule_name"], "规则1")
        with patch.object(quality_check, "execute_rule_sync",
                          return_value=("run1", None)) as ex:
            err = scheduler.ReportScheduler()._execute_schedule(sched)
        self.assertIsNone(err)
        ex.assert_called_once()
        self.assertEqual(ex.call_args[0][1], rid)
        db.delete_quality_rule(self.conn, rid, session_user="admin")
        sched_after = db.get_schedule(self.conn, sid)
        self.assertEqual(int(sched_after["enabled"]), 0)
        self.assertIsNone(sched_after.get("quality_rule_id"))

    def test_report_execute_runtime_capture_only_user_real_execution(self):
        import report as report_mod
        report_mod._query_cache.clear()
        rpt = db.get_report(self.conn, self.write_rid)
        rpt["allow_write"] = 1
        rpt["prefer_cache"] = 0

        class _Conn:
            def close(self):
                pass

        def fake_timed(conn, sql, transactional=True, stats=None):
            stats.append({"seq": 1, "statement_kind": "write",
                          "exec_ms": 12.0, "status": "ok",
                          "result_index": None, "columns": [],
                          "result_rows": None})
            stats.append({"seq": 2, "statement_kind": "read",
                          "exec_ms": 20.0, "status": "ok",
                          "result_index": 0, "columns": ["a"],
                          "result_rows": 1})
            return [{"columns": ["a"], "rows": [(1,)]}]

        with patch.object(report_mod.db, "create_mysql_connection",
                          return_value=_Conn()), \
                patch.object(report_mod.db, "execute_mysql_query",
                             side_effect=fake_timed), \
                patch.object(quality_check, "record_runtime_check") as rec:
            report_mod.execute_report(
                self.write_rid, rpt["sql_query"], {"id": self.pool_id},
                report=rpt)
        rec.assert_called_once()
        # force_rebuild（保活/调度路径）不记录
        with patch.object(report_mod.db, "create_mysql_connection",
                          return_value=_Conn()), \
                patch.object(report_mod.db, "execute_mysql_query",
                             return_value=[{"columns": ["a"],
                                            "rows": [(1,)]}]), \
                patch.object(quality_check, "record_runtime_check") as rec2:
            report_mod.execute_report(
                self.write_rid, rpt["sql_query"], {"id": self.pool_id},
                report=rpt, force_rebuild=True)
        rec2.assert_not_called()

    def test_quality_pages_render(self):
        rid = db.save_quality_rule(self.conn, "页面规则", scope_type="all")
        for tab in ("runs", "rules", "settings", "runtime"):
            html = quality_page.render_quality_page(self.conn, tab=tab)
            self.assertIn("质量检测", html)
        runs_html = quality_page.render_quality_page(self.conn, tab="runs")
        self.assertIn("全选", runs_html)
        self.assertIn("全不选", runs_html)
        self.assertIn("quality-runs-form", runs_html)
        self.assertIn("qr-run-cb", runs_html)
        self.assertIn("/quality/runs/delete", runs_html)
        settings_html = quality_page.render_quality_page(self.conn, tab="settings")
        self.assertIn('min="0"', settings_html)
        self.assertIn("0 = 清理全部历史数据", settings_html)
        self.assertIn('name="connect_slow_ms" value="1000" min="1" max="86400000"',
                      settings_html)
        self.assertIn('name="max_concurrency" value="1" min="1" max="16"',
                      settings_html)
        self.assertIn('name="retention_days" value="90" min="0" max="36500"',
                      settings_html)
        self.assertIn("清理 90 天前数据", settings_html)
        self.assertIn("syncQualityCleanupBtn(this.form)", settings_html)
        # 配置保留天数为 0（永久）时回显真实值 0，不误显示默认 90
        db.update_quality_settings(self.conn, {"retention_days": 0})
        zero_html = quality_page.render_quality_page(self.conn, tab="settings")
        self.assertIn('name="retention_days" value="0" min="0" max="36500"',
                      zero_html)
        self.assertIn("清理全部历史数据", zero_html)
        self.assertNotIn("清理 90 天前数据", zero_html)
        form_html = quality_page.render_rule_form_page(self.conn)
        self.assertIn("新建检测规则", form_html)
        self.assertIn("自动排除", form_html)
        edit_html = quality_page.render_rule_form_page(self.conn, rule_id=rid)
        self.assertIn("页面规则", edit_html)
        code, body, _ = quality_page.handle_request(
            self.conn, "GET", "/quality", "tab=rules")
        self.assertEqual(code, 200)
        self.assertIn("检测规则", body)
        # 写报表单报表检测被拒绝
        code, url, _ = quality_page.handle_request(
            self.conn, "POST", "/quality/run", "",
            form_body=f"report_id={self.write_rid}")
        self.assertEqual(code, 302)
        self.assertIn("flash=", url)
        self.assertIn("/quality", url)
        with patch.object(quality_check, "submit_run",
                          return_value="run-test"):
            code, url, _ = quality_page.handle_request(
                self.conn, "POST", "/quality/run", "",
                form_body=f"report_id={self.multi_rid}")
        self.assertEqual(code, 302)
        self.assertIn("/quality/run?id=", url)
        # 连接池阈值表单与调度任务类型表单渲染
        import render
        pool_html = render.build_pool_form_html(
            db.get_pool(self.conn, self.pool_id),
            quality_cfg=db.get_pool_quality_config(self.conn, self.pool_id))
        self.assertIn("质量检测阈值", pool_html)
        self.assertIn("quality_connect_slow_ms", pool_html)
        rule = db.get_quality_rule(self.conn, rid)
        sched_html = render.build_scheduler_task_form_html(
            {"task_type": "quality", "quality_rule_id": rid}, [],
            quality_rules=[rule])
        self.assertIn("质量检测任务", sched_html)
        self.assertIn("页面规则", sched_html)

    def test_run_detail_lists_pending_and_status_api(self):
        meta = {
            "rule_name": "批量", "trigger_type": "manual", "status": "running",
            "source_report_id": self.multi_rid,
            "total_reports": 2, "skipped_write": 0, "subtable_total": 0,
            "subtable_ok": 0, "subtable_slow": 0, "subtable_error": 0,
            "subtable_timeout": 0,
            "started_at": "2026-12-24 10:00:00", "finished_at": None,
        }
        doc = quality_store.create_run(meta)
        run_id = doc["run_id"]
        meta["run_id"] = run_id
        results = [
            quality_check._pending_result(
                {"id": self.multi_rid, "name": "多子表",
                 "pool_id": self.pool_id}, self.conn),
            quality_check._pending_result(
                {"id": self.report_id, "name": "测试报表",
                 "pool_id": self.pool_id}, self.conn),
        ]
        quality_store.write_results(run_id, results, meta=meta)
        page = quality_page.render_run_detail_page(self.conn, run_id)
        self.assertIn("等待检测", page)
        self.assertIn('data-report-id=', page)
        self.assertIn("多子表", page)
        self.assertIn("测试报表", page)
        self.assertIn("snapOpen", page)
        self.assertNotIn("location.reload", page)
        self.assertIn(f'/report?id={self.multi_rid}', page)
        self.assertIn("返回报表", page)
        code, body, headers = quality_page.handle_request(
            self.conn, "GET", "/quality/run/status", f"id={run_id}")
        self.assertEqual(code, 200)
        payload = __import__("json").loads(body)
        self.assertEqual(payload["meta"]["status"], "running")
        self.assertIn("等待检测", payload["html"])
        meta["status"] = "completed"
        meta["finished_at"] = "2026-12-24 10:01:00"
        results[0]["status"] = "ok"
        results[1]["status"] = "slow"
        quality_store.write_results(run_id, results, meta=meta)
        page2 = quality_page.render_run_detail_page(self.conn, run_id)
        self.assertIn("本次检测已完成", page2)
        self.assertIn("已完成", page2)
        # 单报表来源记录：运行详情提供返回报表入口与面包屑
        meta_one = dict(meta, source_report_id=self.multi_rid,
                        total_reports=1)
        doc1 = quality_store.create_run(meta_one)
        rid1 = doc1["run_id"]
        meta_one["run_id"] = rid1
        quality_store.write_results(
            rid1, [quality_check._pending_result(
                {"id": self.multi_rid, "name": "多子表",
                 "pool_id": self.pool_id}, self.conn)], meta=meta_one)
        page3 = quality_page.render_run_detail_page(self.conn, rid1)
        self.assertIn("返回报表", page3)
        self.assertIn(f"/report?id={self.multi_rid}", page3)
        self.assertIn("返回质量检测", page3)
        self.assertIn("重新检测", page3)

    def test_report_quality_page_separates_view_and_trigger(self):
        import report as report_mod
        # 报表页「质量检测」改为 GET 结果入口，不再自动 POST 触发检测
        with patch.object(report_mod, "execute_report",
                          return_value=report_mod.ReportResult(
                              columns=["a"], rows=[(1,)], total=1,
                              page=1, page_size=20)):
            report_html = report_mod.render_report_page(
                self.conn, self.multi_rid,
                pool_override={"id": self.pool_id, "name": "池",
                               "host": "h", "port": 3306})
        self.assertIn(f'href="/quality/report?id={self.multi_rid}"', report_html)
        self.assertNotIn(f'action="/quality/run"', report_html)
        # 尚未检测：只读页给出空态与显式「开始检测」入口，不触发运行
        with patch.object(quality_check, "submit_run") as mk:
            code, body, _ = quality_page.handle_request(
                self.conn, "GET", "/quality/report",
                f"id={self.multi_rid}")
            mk.assert_not_called()
        self.assertEqual(code, 200)
        self.assertIn("尚未检测过该报表", body)
        self.assertIn("开始检测", body)
        self.assertIn('action="/quality/run"', body)
        self.assertIn(f'href="/report?id={self.multi_rid}"', body)
        # 已有历史检测：GET 只展示最近结果与历史记录，不触发新一轮检测
        meta = {
            "rule_name": "临时检测", "trigger_type": "manual",
            "status": "completed", "source_report_id": self.multi_rid,
            "total_reports": 1, "skipped_write": 0, "subtable_total": 2,
            "subtable_ok": 1, "subtable_slow": 1, "subtable_error": 0,
            "subtable_timeout": 0, "started_at": "2026-12-24 10:00:00",
            "finished_at": "2026-12-24 10:00:05",
        }
        doc = quality_store.create_run(meta)
        run_id = doc["run_id"]
        meta["run_id"] = run_id
        result = quality_check._pending_result(
            {"id": self.multi_rid, "name": "多子表",
             "pool_id": self.pool_id}, self.conn)
        result.update({"status": "slow", "connect_ms": 80.0,
                       "subtable_count": 2, "statements": [
                           {"seq": 1, "kind": "session", "exec_ms": 1.0,
                            "status": "ok", "result_index": None,
                            "columns": [], "error_message": ""},
                           {"seq": 2, "kind": "read", "exec_ms": 90.0,
                            "status": "slow", "result_index": 0,
                            "columns": ["a"], "error_message": ""}]})
        quality_store.write_results(run_id, [result], meta=meta)
        with patch.object(quality_check, "submit_run") as mk2:
            code2, body2, _ = quality_page.handle_request(
                self.conn, "GET", "/quality/report",
                f"id={self.multi_rid}")
            mk2.assert_not_called()
        self.assertEqual(code2, 200)
        self.assertIn("最近一次检测结果", body2)
        self.assertIn("重新检测", body2)
        self.assertIn("查看完整运行详情", body2)
        self.assertIn(f"/quality/run?id={run_id}", body2)
        self.assertIn(f"/report?id={self.multi_rid}", body2)
        # 写报表：不提供主动检测入口
        code3, body3, _ = quality_page.handle_request(
            self.conn, "GET", "/quality/report", f"id={self.write_rid}")
        self.assertEqual(code3, 200)
        self.assertIn("不提供主动质量检测", body3)
        self.assertNotIn('action="/quality/run"', body3)
        # 缺少/非法报表 ID 回质量检测中心
        code4, url4, _ = quality_page.handle_request(
            self.conn, "GET", "/quality/report", "id=abc")
        self.assertEqual(code4, 302)
        self.assertIn("/quality", url4)
        code5, url5, _ = quality_page.handle_request(
            self.conn, "GET", "/quality/report", "id=99999")
        self.assertEqual(code5, 302)

    def test_pool_latency_test_endpoint(self):
        import config_pages.pools as pools_mod
        import urllib.parse

        class _Conn:
            def close(self):
                pass

        form = urllib.parse.urlencode({
            "name": "t", "host": "127.0.0.1", "port": "3306",
            "user": "u", "password": "p", "database": "d",
            "proxy_enabled": "0", "test_ajax": "1",
        })
        with patch("mysql.connector.connect",
                   side_effect=[_Conn(), _Conn(), _Conn()]):
            code, body, headers = pools_mod.handle_pool_test_latency(
                self.conn, form)
        self.assertEqual(code, 200)
        data = __import__("json").loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["samples"]), 3)
        self.assertEqual(data["min_ms"], min(data["samples"]))
        self.assertIn("最短", data["flash"])
        # 表单包含连接耗时检测按钮与结果区
        import render
        pool_html = render.build_pool_form_html(
            db.get_pool(self.conn, self.pool_id))
        self.assertIn("检测连接耗时", pool_html)
        self.assertIn("pool-latency-result", pool_html)


if __name__ == "__main__":
    unittest.main()
