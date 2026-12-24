"""test_report_presets.py — 报表规则预设（保存 / 应用 / 改名 / 删除 / 子表格关联）

覆盖：
- report_presets 表由 init_db 建表（迁移 20）且 CRUD / 唯一别名 / 级联删除；
- 异步 JSON 接口 POST /report/preset/save / rename / delete（仅改预设，不跳转/不刷新）；
- 应用预设 GET /report?id=N&apply_preset=ID 302 到「预设规则整体替换当前规则」的 URL；
- 多结果集（子表格）关联：规则 JSON 带 result，预设记录 result_index；
- 规则页签「规则预设」卡片渲染与 HTML 转义。
"""

import json
import sqlite3
import unittest
import urllib.parse
from unittest.mock import patch

import config_db
import db
import report
from render import build_current_rules_section_html
from tests import BaseReportTest


class TestPresetSchemaAndDAL(BaseReportTest):
    def test_init_db_creates_report_presets(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        with patch("db._get_engine", return_value="sqlite3"):
            config_db.init_db(conn)
            config_db.init_db(conn)  # 幂等
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("report_presets", tables)
        conn.close()

    def test_add_list_rename_delete(self):
        rules = {"filters": [{"col": "name", "op": "contains", "val": "a"}],
                 "sorts": [{"col": "id", "dir": "desc"}],
                 "columns": "id,name", "result": 1}
        pid = db.add_report_preset(
            self.conn, self.report_id, "  华东大客户  ",
            json.dumps(rules, ensure_ascii=False), result_index=1)
        presets = db.list_report_presets(self.conn, self.report_id)
        self.assertEqual(len(presets), 1)
        self.assertEqual(presets[0]["id"], pid)
        self.assertEqual(presets[0]["name"], "华东大客户")
        self.assertEqual(presets[0]["result_index"], 1)
        self.assertEqual(json.loads(presets[0]["rules_json"])["result"], 1)

        # 同报表重名拒绝；别名可改
        with self.assertRaises(ValueError):
            db.add_report_preset(self.conn, self.report_id, "华东大客户", "{}")
        self.assertTrue(db.rename_report_preset(self.conn, pid, "新别名"))
        self.assertEqual(db.get_report_preset(self.conn, pid)["name"], "新别名")
        with self.assertRaises(ValueError):
            db.rename_report_preset(self.conn, pid, "  ")

        self.assertTrue(db.delete_report_preset(self.conn, pid))
        self.assertFalse(db.delete_report_preset(self.conn, pid))
        self.assertEqual(db.list_report_presets(self.conn, self.report_id), [])

    def test_invalid_rules_rejected(self):
        with self.assertRaises(ValueError):
            db.add_report_preset(self.conn, self.report_id, "坏规则", "not json")
        with self.assertRaises(ValueError):
            db.add_report_preset(self.conn, self.report_id, "数组规则", "[1,2]")
        with self.assertRaises(ValueError):
            db.add_report_preset(self.conn, self.report_id, "", "{}")

    def test_delete_report_cascades_presets(self):
        db.add_report_preset(self.conn, self.report_id, "p1", "{}")
        self.assertTrue(db.delete_report(self.conn, self.report_id))
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM report_presets WHERE report_id=?",
            (self.report_id,)).fetchone()
        self.assertEqual(row["c"], 0)

    def test_batch_delete_reports_cascades_presets(self):
        db.add_report_preset(self.conn, self.report_id, "p1", "{}")
        self.assertEqual(db.batch_delete_reports(self.conn, [self.report_id]), 1)
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM report_presets WHERE report_id=?",
            (self.report_id,)).fetchone()
        self.assertEqual(row["c"], 0)


def _form(**kwargs):
    pairs = []
    for k, v in kwargs.items():
        if isinstance(v, (dict, list)):
            v = json.dumps(v, ensure_ascii=False)
        pairs.append((k, v))
    return urllib.parse.urlencode(pairs)


def _location_params(url):
    """解析 302 Location 的 query（保留重复键）为 dict[str, list[str]]。"""
    q = urllib.parse.urlsplit(url).query
    return urllib.parse.parse_qs(q, keep_blank_values=True)


def _json_call(result):
    code, body, headers = result
    return code, json.loads(body), headers


class TestPresetActions(BaseReportTest):
    def _save(self, name="华东大客户", rules=None, **extra):
        rules = rules if rules is not None else {
            "filters": [{"col": "name", "op": "eq", "val": "alice"}],
            "sorts": [{"col": "id", "dir": "desc"}],
            "columns": "id,name",
            "nested_filter": {"op": "and", "conditions": [
                {"col": "age", "op": "gt", "value": 18}]},
            "result": 1,
        }
        body = _form(id=self.report_id, preset_name=name,
                     rule_json=rules, result=1, result_label="",
                     page_size=50, **extra)
        return report.handle_request(
            self.conn, "POST", "/report/preset/save", "", body)

    def test_save_preset_is_async_and_only_creates_preset(self):
        code, data, headers = _json_call(self._save())
        self.assertEqual(code, 200)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        self.assertNotIn("Location", headers)
        self.assertTrue(data["ok"])
        self.assertEqual(data["preset"]["name"], "华东大客户")
        self.assertEqual(data["preset"]["result_index"], 1)
        self.assertIn("apply_preset=", data["item_html"])
        self.assertIn("已保存预设", data["message"])
        # 不返回跳转 URL / flash 参数，页面状态与规则不被触碰
        self.assertNotIn("flash=", json.dumps(data, ensure_ascii=False))

        presets = db.list_report_presets(self.conn, self.report_id)
        self.assertEqual(len(presets), 1)
        self.assertEqual(presets[0]["name"], "华东大客户")
        self.assertEqual(presets[0]["result_index"], 1)
        stored = json.loads(presets[0]["rules_json"])
        self.assertEqual(stored["filters"][0]["col"], "name")
        self.assertEqual(stored["result"], 1)

    def test_save_preset_validation_errors(self):
        code, data, headers = _json_call(self._save(name="   "))
        self.assertEqual(code, 200)
        self.assertFalse(data["ok"])
        self.assertIn("别名", data["error"])
        self.assertEqual(db.list_report_presets(self.conn, self.report_id), [])

        body = _form(id=self.report_id, preset_name="坏JSON",
                     rule_json="{bad")
        code, data, _ = _json_call(report.handle_request(
            self.conn, "POST", "/report/preset/save", "", body))
        self.assertFalse(data["ok"])
        self.assertIn("JSON", data["error"])

    def test_save_duplicate_name_rejected(self):
        self._save("同名")
        code, data, _ = _json_call(self._save("同名"))
        self.assertFalse(data["ok"])
        self.assertIn("已存在", data["error"])
        self.assertEqual(len(db.list_report_presets(
            self.conn, self.report_id)), 1)

    def test_apply_preset_replaces_current_rules(self):
        self._save(rules={
            "filters": [{"col": "status", "op": "eq", "val": "active"}],
            "sorts": [{"col": "created_at", "dir": "asc"}],
            "columns": "id,status",
            "result": 0,
        })
        pid = db.list_report_presets(self.conn, self.report_id)[0]["id"]

        # 应用预设是唯一会改变视图的动作：URL 上原有筛选/排序全部被重建替换
        query = ("id=%d&apply_preset=%d&page_size=20&f_old=keepme"
                 "&sort=old&dir=asc&cols=oldcol&result=2" % (self.report_id, pid))
        code, loc, _ = report.handle_request(
            self.conn, "GET", "/report", query)
        self.assertEqual(code, 302)
        params = _location_params(loc)
        self.assertEqual(params["id"], [str(self.report_id)])
        self.assertEqual(params["page"], ["1"])
        self.assertEqual(params["page_size"], ["20"])
        self.assertEqual(params["f_status"], ["active"])
        self.assertEqual(params["sort"], ["created_at"])
        self.assertEqual(params["dir"], ["asc"])
        self.assertEqual(params["cols"], ["id,status"])
        self.assertEqual(params["result"], ["0"])
        self.assertNotIn("f_old", params)
        self.assertNotIn("oldcol", loc)
        self.assertTrue(params["flash"][0].startswith("已应用预设"))

    def test_apply_preset_from_other_report_rejected(self):
        other_id = db.add_report(self.conn, "其他报表", "SELECT 1",
                                 20, self.pool_id)
        other_pid = db.add_report_preset(self.conn, other_id, "p", "{}")
        code, loc, _ = report.handle_request(
            self.conn, "GET", "/report",
            "id=%d&apply_preset=%d" % (self.report_id, other_pid))
        self.assertEqual(code, 302)
        self.assertIn("错误", _location_params(loc)["flash"][0])

    def test_apply_missing_preset_flash_error(self):
        code, loc, _ = report.handle_request(
            self.conn, "GET", "/report",
            "id=%d&apply_preset=9999" % self.report_id)
        self.assertEqual(code, 302)
        self.assertIn("错误", _location_params(loc)["flash"][0])

    def test_rename_and_delete_are_async_and_only_mutate_preset(self):
        self._save("旧别名")
        pid = db.list_report_presets(self.conn, self.report_id)[0]["id"]
        body = _form(id=self.report_id, preset_id=pid,
                     preset_name="新别名", page_size=20)
        code, data, headers = _json_call(report.handle_request(
            self.conn, "POST", "/report/preset/rename", "", body))
        self.assertEqual(code, 200)
        self.assertNotIn("Location", headers)
        self.assertTrue(data["ok"])
        self.assertIn("新别名", data["item_html"])
        self.assertNotIn("旧别名", data["item_html"])
        self.assertEqual(db.get_report_preset(self.conn, pid)["name"], "新别名")

        # 重名拒绝且只返回 JSON 错误，不跳转
        self._save("另一个")
        body = _form(id=self.report_id, preset_id=pid,
                     preset_name="另一个")
        code, data, _ = _json_call(report.handle_request(
            self.conn, "POST", "/report/preset/rename", "", body))
        self.assertEqual(code, 200)
        self.assertFalse(data["ok"])
        self.assertIn("已存在", data["error"])
        self.assertEqual(db.get_report_preset(self.conn, pid)["name"], "新别名")

        body = _form(id=self.report_id, preset_id=pid)
        code, data, headers = _json_call(report.handle_request(
            self.conn, "POST", "/report/preset/delete", "", body))
        self.assertEqual(code, 200)
        self.assertNotIn("Location", headers)
        self.assertTrue(data["ok"])
        self.assertIsNone(db.get_report_preset(self.conn, pid))

        code, data, _ = _json_call(report.handle_request(
            self.conn, "POST", "/report/preset/delete", "", body))
        self.assertFalse(data["ok"])

    def test_legacy_action_posts_stay_json_without_redirect(self):
        """旧 /report action=save_preset 也仅返回 JSON，不产生 302 刷新。"""
        body = _form(action="save_preset", id=self.report_id,
                     preset_name="兼容", rule_json={})
        code, data, headers = _json_call(report.handle_request(
            self.conn, "POST", "/report", "", body))
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertNotIn("Location", headers)

    def test_batch_delete_selected_presets_is_async(self):
        self._save("p1")
        self._save("p2")
        self._save("p3")
        presets = db.list_report_presets(self.conn, self.report_id)
        ids = [p["id"] for p in presets]
        other_id = db.add_report(self.conn, "其他报表", "SELECT 1",
                                 20, self.pool_id)
        other_pid = db.add_report_preset(self.conn, other_id, "other", "{}")
        pairs = [("id", self.report_id),
                 ("preset_ids", ids[0]),
                 ("preset_ids", ids[2]),
                 ("preset_ids", other_pid)]
        code, data, headers = _json_call(report.handle_request(
            self.conn, "POST", "/report/preset/delete-batch", "",
            urllib.parse.urlencode(pairs)))
        self.assertEqual(code, 200)
        self.assertNotIn("Location", headers)
        self.assertTrue(data["ok"])
        self.assertEqual(sorted(data["deleted"]), sorted([ids[0], ids[2]]))
        remaining = [p["name"] for p in
                     db.list_report_presets(self.conn, self.report_id)]
        self.assertEqual(remaining, ["p2"])
        # 不属于当前报表的预设不受影响
        self.assertIsNotNone(db.get_report_preset(self.conn, other_pid))

        code, data, _ = _json_call(report.handle_request(
            self.conn, "POST", "/report/preset/delete-batch", "",
            _form(id=self.report_id)))
        self.assertEqual(code, 200)
        self.assertFalse(data["ok"])

    def test_batch_delete_dal_only_same_report(self):
        self._save("a")
        self._save("b")
        ids = [p["id"] for p in
               db.list_report_presets(self.conn, self.report_id)]
        other_id = db.add_report(self.conn, "其他报表", "SELECT 1",
                                 20, self.pool_id)
        other_pid = db.add_report_preset(self.conn, other_id, "x", "{}")
        n = db.delete_report_presets_by_ids(
            self.conn, self.report_id, ids + [other_pid])
        self.assertEqual(n, 2)
        self.assertEqual(db.list_report_presets(self.conn, self.report_id), [])
        self.assertIsNotNone(db.get_report_preset(self.conn, other_pid))


class TestPresetRulesJsonAndRender(unittest.TestCase):
    def _rules_from_html(self, html):
        import html as html_mod
        import re
        m = re.search(
            r'<textarea id="current-rules-json"[^>]*>(.*?)</textarea>',
            html, re.S)
        self.assertIsNotNone(m)
        return json.loads(html_mod.unescape(m.group(1)))

    def test_single_result_rules_json_has_no_result_key(self):
        html = build_current_rules_section_html(
            [("name", "eq", "a")], [("id", "asc")], ["id"], ["id", "name"],
            active_index=0, num_results=1, result_names=["结果1"])
        rules = self._rules_from_html(html)
        self.assertNotIn("result", rules)

    def test_multi_result_rules_json_includes_result(self):
        html = build_current_rules_section_html(
            [("name", "eq", "a")], [], ["id", "name"], ["id", "name"],
            active_index=1, num_results=2,
            result_names=["按区域", "按品类"])
        rules = self._rules_from_html(html)
        self.assertEqual(rules["result"], 1)
        self.assertIn("子表格：按品类", html)

    def test_presets_card_rendered_with_actions_and_escaping(self):
        presets = [
            {"id": 5, "name": "<b>华东</b>", "result_index": 1,
             "rules_json": json.dumps({
                 "filters": [{"col": "name", "op": "eq", "val": "a"}],
                 "sorts": [{"col": "id", "dir": "asc"}],
                 "columns": "id", "result": 1}, ensure_ascii=False)},
            {"id": 6, "name": "品类汇总", "result_index": 0,
             "rules_json": "{}"},
        ]
        html = build_current_rules_section_html(
            [("name", "eq", "a")], [], ["id", "name"], ["id", "name"],
            presets=presets, report_id=7, active_index=1,
            result_names=["按区域", "按品类"], num_results=2,
            page_size=20, page=2)
        self.assertIn("规则预设", html)
        self.assertIn('action="/report/preset/save"', html)
        self.assertIn('onsubmit="return savePresetAsync(event, this)"', html)
        self.assertIn('action="/report/preset/rename"', html)
        self.assertIn('onsubmit="return renamePresetAsync(event, this)"', html)
        self.assertIn('action="/report/preset/delete"', html)
        self.assertIn('onsubmit="return deletePresetAsync(event, this)"', html)
        self.assertIn('data-report-id="7"', html)
        self.assertIn('id="preset-select-all"', html)
        self.assertIn('id="preset-batch-delete"', html)
        self.assertIn('class="preset-select"', html)
        self.assertIn('onclick="startPresetRename(this)"', html)
        self.assertIn('onclick="cancelPresetRename(this)"', html)
        self.assertIn('onclick="deleteSelectedPresets(this)"', html)
        self.assertIn('onchange="toggleAllPresets(this)"', html)
        self.assertIn("保存当前规则", html)
        self.assertIn("/report?id=7&amp;apply_preset=5&amp;page_size=20", html)
        self.assertIn("apply_preset=6", html)
        self.assertNotIn("<b>华东</b>", html)
        self.assertIn("&lt;b&gt;华东&lt;/b&gt;", html)
        self.assertIn("子表格：按品类", html)
        self.assertIn("子表格：按区域", html)
        # 保存表单携带当前子表格标签与规则 JSON；改名/删除不携带页面状态
        self.assertIn('name="rule_json"', html)
        self.assertIn('name="result_label"', html)
        # 改名/删除仅为预设字段异步接口，不带 rule_json/result 回跳状态
        self.assertEqual(html.count('name="rule_json"'), 1)

    def test_preview_has_no_presets_card(self):
        html = build_current_rules_section_html(
            [], [], ["id"], ["id"], report_id=0, num_results=1)
        self.assertNotIn("规则预设", html)

    def test_preset_actions_single_line_on_desktop(self):
        """桌面端操作组（勾选/应用/改名/删除）保持单行，且改名默认不双显名称。"""
        from render import PRESETS_CSS
        self.assertIn(
            ".preset-actions{display:flex;align-items:center;gap:6px;"
            "flex-wrap:nowrap;flex:0 0 auto;justify-content:flex-end}",
            PRESETS_CSS)
        self.assertIn(".preset-rename-form{display:none;", PRESETS_CSS)
        self.assertIn(".preset-item[data-renaming] .preset-name{display:none}",
                      PRESETS_CSS)
        self.assertIn(
            ".preset-item[data-renaming] .preset-rename-form{display:flex}",
            PRESETS_CSS)

    def test_apply_rules_json_js_handles_result(self):
        import pathlib
        import re
        src = pathlib.Path("render.py").read_text(encoding="utf-8")
        m = re.search(r'function applyRulesJson\(\)\s*\{(.*?)\n\}', src, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("rules.result", body)
        self.assertIn("params.set('result'", body)

    def test_preset_json_serializes_datetime_rows(self):
        """MySQL 预设行含 datetime（created_at/updated_at），JSON 响应不得 500。"""
        from datetime import datetime
        code, body, headers = report._preset_json({
            "ok": True,
            "preset": {"id": 1, "name": "p",
                       "updated_at": datetime(2026, 12, 24, 19, 41)},
        })
        self.assertEqual(code, 200)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        parsed = json.loads(body)
        self.assertTrue(parsed["ok"])
        self.assertIn("2026-12-24", parsed["preset"]["updated_at"])

    def test_preset_mutations_are_async_without_navigation(self):
        """保存/改名/删除只 fetch JSON 并更新预设 DOM，不跳转/不刷新/不改 URL。"""
        import pathlib
        src = pathlib.Path("report.py").read_text(encoding="utf-8")
        start = src.index("function _presetPost(")
        end = src.index("function openPanel(")
        js = src[start:end]
        for fn in ("savePresetAsync", "renamePresetAsync", "deletePresetAsync",
                   "startPresetRename", "cancelPresetRename",
                   "toggleAllPresets", "deleteSelectedPresets",
                   "updatePresetBatchState"):
            self.assertIn("function " + fn, js)
        self.assertIn("fetch(", js)
        self.assertIn("new URLSearchParams(new FormData(form))", js)
        # 禁止直传 FormData（multipart 会导致服务端 parse_qs 拿不到 id 等字段）
        self.assertNotIn("body: new FormData(form)", js)
        for forbidden in ("navigateTo(", "_swapMain(", "window.location",
                          "window.location.href", "document.location"):
            self.assertNotIn(forbidden, js)


class TestReportPagePresetsIntegration(BaseReportTest):
    def test_report_page_renders_saved_presets(self):
        db.add_report_preset(
            self.conn, self.report_id, "默认视图",
            json.dumps({"filters": [], "sorts": [],
                        "columns": "", "result": 0}, ensure_ascii=False),
            result_index=0)
        fake = report.ReportResult(
            [{"columns": ["id", "name"], "rows": [(1, "a")], "total": 1}],
            0, 1, 20, cache_info={"source": "mysql"})
        with patch.object(report, "execute_report", return_value=fake):
            html = report.render_report_page(self.conn, self.report_id)
        self.assertIn("规则预设", html)
        self.assertIn("默认视图", html)
        self.assertIn("apply_preset=", html)
        self.assertIn("保存当前规则", html)

    def test_multi_result_page_renders_subtable_association(self):
        rpt = db.get_report(self.conn, self.report_id)
        db.update_report(
            self.conn, self.report_id, rpt["name"], rpt["sql_query"],
            rpt["default_page_size"], rpt["pool_id"],
            result_names="按区域\n按品类")
        db.add_report_preset(
            self.conn, self.report_id, "品类视图",
            json.dumps({"filters": [{"col": "category", "op": "eq",
                                     "val": "A"}],
                        "sorts": [], "columns": "category,total",
                        "result": 1}, ensure_ascii=False),
            result_index=1)
        fake = report.ReportResult(
            [{"columns": ["region", "total"], "rows": [("华东", 1)], "total": 1},
             {"columns": ["category", "total"], "rows": [("A", 2)], "total": 1}],
            1, 1, 20, cache_info={"source": "mysql"})
        with patch.object(report, "execute_report", return_value=fake):
            html = report.render_report_page(
                self.conn, self.report_id, active_index=1)
        self.assertIn("子表格：按品类", html)
        self.assertIn("关联该子表格", html)
        self.assertIn("apply_preset=", html)
        import html as html_mod
        import re
        m = re.search(
            r'<textarea id="current-rules-json"[^>]*>(.*?)</textarea>',
            html, re.S)
        rules = json.loads(html_mod.unescape(m.group(1)))
        self.assertEqual(rules["result"], 1)


if __name__ == "__main__":
    unittest.main()
