"""
test_api_report_switch.py — API 接口「关联报表切换」测试

覆盖（用户 2026-11-16 需求）：
- 表单提供关联报表下拉（新增/编辑共用），切换需二次确认，提示配置丢失；
- 切换后 GET 重新载入表单，按新报表初始化；保存前不写库；
- 编辑态保存时迁移接口归属（report_id 更新），报表相关配置重置；
- 新增态以表单 report_id 为准（列表页下拉不再写死首张报表）；
- 切换未保存时「真实数据预览」按新报表执行；
- 列表页「+ 新建接口」旁提供报表下拉（不再写死 reports[0]）。
"""
import json
import unittest
import urllib.parse
import unittest.mock

import api_handler
import config
import config_db
import db
from tests.test_config import _make_conn


class _Base(unittest.TestCase):
    def setUp(self):
        self.conn = _make_conn()
        cur = self.conn.execute(
            "INSERT INTO report_configs (name, sql_query, result_names) "
            "VALUES (?, ?, ?)",
            ("报表A", "SELECT 1; SELECT 2", "汇总\n明细"))
        self.report_a = cur.lastrowid
        cur = self.conn.execute(
            "INSERT INTO report_configs (name, sql_query, result_names) "
            "VALUES (?, ?, ?)",
            ("报表B", "SELECT * FROM users; SELECT * FROM orders", "用户\n订单"))
        self.report_b = cur.lastrowid
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def _add_endpoint(self, **kwargs):
        defaults = dict(columns="id,name",
                        filters='[{"col":"id","op":"eq","val":"1"}]',
                        sorts='[{"col":"id","dir":"asc"}]',
                        result_mode="all", result_index=1,
                        json_template='{"rows": {{data}}}')
        defaults.update(kwargs)
        eid = db.add_api_endpoint(self.conn, self.report_a, "端点A", "/api/ep-a",
                                  **defaults)
        return eid

    def _stored(self, eid):
        return config_db.get_api_endpoint(self.conn, eid)

    # ------------------------------------------------------------------
    # 表单渲染 / 下拉与二次确认
    # ------------------------------------------------------------------

    def test_form_renders_report_select_with_confirm_js(self):
        eid = self._add_endpoint()
        body = config.render_api_endpoint_form_page(
            self.conn, self.report_a, eid)
        self.assertIn('name="report_id"', body)
        self.assertIn('id="report-id-select"', body)
        self.assertIn("onApiReportChange", body)
        # 两个报表都在下拉里，当前报表选中
        self.assertIn(f'<option value="{self.report_a}" selected>报表A</option>',
                      body)
        self.assertIn(f'<option value="{self.report_b}">报表B</option>', body)
        # 二次确认文案：配置丢失 + 未保存不写库
        self.assertIn("切换关联报表会丢弃", body)
        self.assertIn("不会写入数据库", body)

    def test_new_form_also_has_report_select(self):
        body = config.render_api_endpoint_form_page(self.conn, self.report_a)
        self.assertIn('name="report_id"', body)
        self.assertIn("新增 API 接口", body)

    def test_list_page_has_report_picker_not_hardcoded(self):
        body = config.render_api_endpoints_page(self.conn)
        self.assertIn('id="new-api-report-select"', body)
        self.assertIn('id="new-api-endpoint-btn"', body)
        self.assertIn("sr_new_api_report_id", body)
        self.assertIn(f'<option value="{self.report_a}">报表A</option>', body)
        self.assertIn(f'<option value="{self.report_b}">报表B</option>', body)

    # ------------------------------------------------------------------
    # 切换后重新载入：按新报表初始化 + 不写库
    # ------------------------------------------------------------------

    def test_edit_under_other_report_resets_config_without_write(self):
        eid = self._add_endpoint()
        before = self._stored(eid)

        code, body, _ = config.handle_request(
            self.conn, "GET",
            f"/config/reports/{self.report_b}/api_endpoints/{eid}/edit", "")
        self.assertEqual(code, 200)

        # 未保存：DB 归属与配置均不变
        after = self._stored(eid)
        self.assertEqual(before, after)
        self.assertEqual(after["report_id"], self.report_a)

        # 下拉高亮新报表；报表相关配置已重置，身份/通用设置保留
        self.assertIn(f'<option value="{self.report_b}" selected>报表B</option>',
                      body)
        self.assertIn('value="端点A"', body)
        self.assertIn('value="ep-a"', body)
        # 报表相关配置已清空（JSON 回显会以 &quot; 形式出现）
        self.assertNotIn('&quot;columns&quot;', body)
        self.assertNotIn('&quot;filters&quot;', body)
        self.assertNotIn('&quot;rows&quot;', body)
        # 结果集模式回到 single（all 未勾选）
        self.assertIn('name="result_mode" value="all"', body)
        self.assertNotIn('name="result_mode" value="all" checked', body)

    def test_switch_back_restores_original_config(self):
        """切到 B 后又切回 A：A 页按 DB 原值渲染，未保存不丢配置。"""
        eid = self._add_endpoint()
        code, body, _ = config.handle_request(
            self.conn, "GET",
            f"/config/reports/{self.report_a}/api_endpoints/{eid}/edit", "")
        self.assertEqual(code, 200)
        self.assertIn('&quot;columns&quot;', body)
        self.assertIn('&quot;rows&quot;', body)
        self.assertIn('name="result_mode" value="all" checked', body)

    # ------------------------------------------------------------------
    # 保存：迁移归属（报表相关配置已重置）
    # ------------------------------------------------------------------

    def _save_body(self, report_id, action="save_close"):
        return urllib.parse.urlencode({
            "action": action,
            "report_id": str(report_id),
            "name": "端点A",
            "url_path": "ep-a",
            "output_format": "json",
            "rule_json": "",
            "result_mode": "single",
            "result_index": "0",
            "row_limit": "0",
            "allow_fetch_all": "1",
            "static_cache": "1",
            "smart_quote_flags": "0",
            "json_template": "",
            "enabled": "1",
        })

    def test_save_moves_endpoint_to_selected_report(self):
        eid = self._add_endpoint()
        code, _body, headers = config.handle_request(
            self.conn, "POST",
            f"/config/reports/{self.report_b}/api_endpoints/{eid}/edit",
            "", self._save_body(self.report_b))
        self.assertEqual(code, 302)
        self.assertIn(f"/config/reports/{self.report_b}/edit",
                      headers["Location"])

        moved = self._stored(eid)
        self.assertEqual(moved["report_id"], self.report_b)
        self.assertEqual(moved["name"], "端点A")
        self.assertEqual(moved["url_path"], "/api/ep-a")
        # 报表相关配置按新报表重置
        self.assertIsNone(moved["columns"])
        self.assertIsNone(moved["filters"])
        self.assertIsNone(moved["sorts"])
        self.assertIsNone(moved["json_template"])
        self.assertEqual(moved["result_mode"], "single")
        self.assertEqual(moved["result_index"], 0)

    def test_save_same_report_keeps_config(self):
        """未切换报表时保存照旧保留规则/模板。"""
        eid = self._add_endpoint()
        body = urllib.parse.urlencode({
            "action": "save_close",
            "report_id": str(self.report_a),
            "name": "端点A",
            "url_path": "ep-a",
            "output_format": "json",
            "rule_json": '{"columns":"id,name","filters":[{"col":"id","op":"eq","val":"1"}]}',
            "result_mode": "all",
            "result_index": "1",
            "row_limit": "0",
            "allow_fetch_all": "1",
            "static_cache": "1",
            "smart_quote_flags": "0",
            "json_template": '{"results": {{results}}}',
            "enabled": "1",
        })
        code, _body, _headers = config.handle_request(
            self.conn, "POST",
            f"/config/reports/{self.report_a}/api_endpoints/{eid}/edit",
            "", body)
        self.assertEqual(code, 302)
        kept = self._stored(eid)
        self.assertEqual(kept["report_id"], self.report_a)
        self.assertEqual(kept["columns"], "id,name")
        self.assertEqual(kept["result_mode"], "all")
        self.assertEqual(kept["result_index"], 1)
        self.assertEqual(kept["json_template"], '{"results": {{results}}}')

    def test_add_endpoint_uses_form_report_id(self):
        """新增：表单 report_id 覆盖路径报表（列表页下拉选中的报表）。"""
        body = urllib.parse.urlencode({
            "action": "save_close",
            "report_id": str(self.report_b),
            "name": "新接口",
            "url_path": "new-ep",
            "output_format": "json",
            "rule_json": "",
            "result_mode": "single",
            "result_index": "0",
            "row_limit": "0",
            "allow_fetch_all": "1",
            "static_cache": "1",
            "smart_quote_flags": "0",
            "json_template": "",
            "enabled": "1",
        })
        code, _body, headers = config.handle_request(
            self.conn, "POST",
            f"/config/reports/{self.report_a}/api_endpoints/new", "", body)
        self.assertEqual(code, 302)
        self.assertIn(f"/config/reports/{self.report_b}/edit",
                      headers["Location"])
        rows = config_db.get_api_endpoints_by_report(self.conn, self.report_b)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "新接口")

    # ------------------------------------------------------------------
    # 真实数据预览：切换未保存时按新报表执行
    # ------------------------------------------------------------------

    def test_preview_uses_pending_report_without_write(self):
        eid = self._add_endpoint()
        before = self._stored(eid)
        captured = {}

        def fake_execute(conn, endpoint, method, query, form_data, extra):
            captured["endpoint"] = dict(endpoint)
            return 200, '{"ok": 1}', {}

        body = urllib.parse.urlencode({
            "report_id": str(self.report_b),
            "original_report_id": str(self.report_a),
            "result_mode": "all",
            "json_template": "",
            "rule_json": "",
            "row_limit": "0",
            "smart_quote_flags": "0",
        })
        with unittest.mock.patch.object(
                api_handler, "_execute_api_query", side_effect=fake_execute):
            code, resp_body, _headers = config.handle_api_endpoint_preview(
                self.conn, self.report_b, eid, body)
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(resp_body)["ok"])
        self.assertEqual(captured["endpoint"]["report_id"], self.report_b)
        # 预览不落库
        self.assertEqual(self._stored(eid), before)


if __name__ == "__main__":
    unittest.main()
