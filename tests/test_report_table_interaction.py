"""报表数据表交互契约：双层吸顶 / 紧凑截断 / 全文浮层 / 任意前缀列冻结。

确认稿：docs/compose/spec/2026-12-25-report-table-interaction-confirm.html
"""
import re
import unittest
from unittest.mock import patch

import report
import render


class TestParseFreeze(unittest.TestCase):
    """parse_freeze：非负整数、越界 clamp、非法忽略、显式 0 保留"""

    def test_positive_clamped_to_columns(self):
        self.assertEqual(report.parse_freeze({"freeze": ["2"]}, 3), (2, True))
        self.assertEqual(report.parse_freeze({"freeze": ["99"]}, 3), (3, True))

    def test_explicit_zero_is_explicit(self):
        self.assertEqual(report.parse_freeze({"freeze": ["0"]}, 5), (0, True))

    def test_negative_clamped_to_zero(self):
        self.assertEqual(report.parse_freeze({"freeze": ["-4"]}, 5), (0, True))

    def test_illegal_or_missing_ignored(self):
        self.assertEqual(report.parse_freeze({"freeze": ["abc"]}, 5), (0, False))
        self.assertEqual(report.parse_freeze({"freeze": [""]}, 5), (0, False))
        self.assertEqual(report.parse_freeze({}, 5), (0, False))


class TestTableHeaderAndBody(unittest.TestCase):
    """表头包 <thead>、双层吸顶、图钉、单元格 .cell-inner"""

    def test_thead_wraps_two_rows_with_pin_buttons(self):
        html = render.build_table_header_html(
            ["id", "name"], ["id", "name"], [], [], 1, 20, "", "",
            freeze_param="freeze=1")
        self.assertTrue(html.startswith("<thead><tr class=\"head-row\">"))
        self.assertTrue(html.endswith("</tr></thead>"))
        self.assertIn('<tr class="qf-row">', html)
        self.assertEqual(html.count('class="th-pin"'), 2)
        self.assertIn('data-freeze-col="name"', html)
        self.assertIn('class="th-inner"', html)
        self.assertIn("freeze=1", html)

    def test_sort_links_preserve_freeze(self):
        html = render.build_table_header_html(
            ["id", "name"], ["id", "name"], [], [], 1, 20, "", "",
            freeze_param="freeze=2")
        links = re.findall(r'href="([^"]+)"', html)
        self.assertTrue(links)
        for link in links:
            self.assertIn("freeze=2", link)

    def test_body_cell_wraps_content(self):
        html = render.build_table_body_html(
            [("Alice", "长文本" * 20)], [0, 1],
            display_columns=["name", "detail"])
        self.assertIn('<div class="cell-inner short">Alice</div>', html)
        self.assertIn('<div class="cell-inner">', html)
        self.assertIn('data-col="name"', html)

    def test_cell_pop_html_contract(self):
        html = render.build_cell_pop_html()
        for token in ("cellPopBackdrop", "cellPop", "cellPopContent",
                      "cellPopCopy", "closeCellPop()", "copyCellPopRaw()",
                      "复制原文"):
            self.assertIn(token, html)


class TestFreezeUrlPropagation(unittest.TestCase):
    """freeze 在分页/排序/筛选/导出/隐藏域/刷新回跳中透传"""

    def test_pagination_and_misc_links_preserve_freeze(self):
        pg = render.build_pagination_html(
            1, 1, 1, 20, 1, always=True, freeze_param="freeze=2")
        self.assertIn("freeze=2", pg)
        clear = render.build_clear_filters_href(
            1, 20, [], "", "", freeze_param="freeze=2")
        self.assertIn("freeze=2", clear)
        sort = render.build_sort_bar_html(
            1, 20, [("id", "asc")], [], "", "", freeze_param="freeze=2")
        self.assertIn("freeze=2", sort)
        exp = render.build_export_modal_html(
            1, [], [], "", ["id", "name"], 0, freeze_param="freeze=2")
        self.assertIn('name="freeze" value="2"', exp)

    def test_rules_dict_and_preset_url_freeze_cols(self):
        rules = render.build_current_rules_dict(
            [], [], ["id", "name"], ["id", "name"], freeze_cols=2)
        self.assertEqual(rules["freeze_cols"], 2)
        section = render.build_current_rules_section_html(
            [], [], ["id", "name"], ["id", "name"], freeze_cols=2)
        import html as html_mod
        self.assertIn('"freeze_cols": 2', html_mod.unescape(section))
        self.assertIn("冻结列: 前 2 列", section)
        url = report._report_url_with_rules(
            1, {"columns": "id,name", "freeze_cols": 3})
        self.assertIn("freeze=3", url)

    def test_refresh_keep_includes_freeze_and_nested_filter(self):
        with patch("report.db.get_report", return_value=None):
            code, url, _ = report._handle_refresh_cache(
                None, {"id": ["1"], "freeze": ["2"], "nested_filter": ["x"]})
        self.assertEqual(code, 302)
        self.assertIn("freeze=2", url)
        self.assertIn("nested_filter=x", url)


class TestReportPageFreezeRender(unittest.TestCase):
    """报表页按 freeze 参数渲染并透传到全部交互入口"""

    def setUp(self):
        from tests.test_base import make_config_db, init_test_db
        import db as db_mod
        self.conn = make_config_db()
        with patch("db._get_engine", return_value="sqlite3"):
            init_test_db(self.conn)
            pid = db_mod.add_pool(self.conn, "池A", "h", 3306, "u", "p", "d")
            db_mod.add_report(self.conn, "测试报表", "SELECT 1", 20, pid)

    def tearDown(self):
        self.conn.close()

    def _render(self, query="id=1"):
        fake = report.ReportResult(
            columns=["id", "name", "detail"],
            rows=[(1, "Alice", "长文本" * 30)],
            total=1, page=1, page_size=20)
        with patch("report.execute_report", return_value=fake):
            code, body, _ = report.handle_request(self.conn, "GET", "/report", query)
        self.assertEqual(code, 200)
        return body

    def test_freeze_clamped_and_propagated(self):
        body = self._render("id=1&freeze=99")
        self.assertIn('id="reportDataPanel" data-freeze="3"', body)
        self.assertIn('name="freeze" value="3"', body)
        self.assertIn("freeze=3", body)

    def test_clear_filter_disabled_when_no_filters(self):
        """仅有 sort/cols 而无 f_*/op_* 时，清除筛选按钮禁用（避免同 URL 空操作）"""
        body = self._render("id=1&sort=id&dir=asc&cols=id%2Cname")
        self.assertIn('id="clearFiltersBtn" disabled aria-disabled="true"', body)
        self.assertIn('title="当前无筛选条件"', body)
        body2 = self._render("id=1&f_name=Alice")
        self.assertIn('<a href="/report?id=1&amp;page_size=20" class="btn btn-outline btn-sm" '
                      'id="clearFiltersBtn">清除筛选</a>', body2)

    def test_explicit_zero_override(self):
        body = self._render("id=1&freeze=0")
        self.assertIn('id="reportDataPanel" data-freeze="0" data-freeze-explicit="1"', body)
        self.assertIn('name="freeze" value="0"', body)

    def test_illegal_freeze_ignored(self):
        body = self._render("id=1&freeze=abc")
        self.assertIn('id="reportDataPanel" data-freeze="0" data-freeze-explicit="0"', body)
        self.assertNotIn('<input type="hidden" name="freeze"', body)

    def test_table_interaction_markup(self):
        body = self._render("id=1")
        for token in ('id="reportDataWorkspace"', 'id="reportDataTableWrap"',
                      'id="reportDataTable"', '<thead>', 'class="qf-row"',
                      'id="modeCompact"', 'id="modeFull"', 'id="freezeChip"',
                      'id="unfreezeBtn"', 'id="cellPop"', 'id="cellPopBackdrop"',
                      'class="th-pin"', 'class="cell-inner"'):
            self.assertIn(token, body)


class TestFreezeInteractionJs(unittest.TestCase):
    """JS 侧契约：模式记忆、全文浮层、冻结前缀与 URL 同步"""

    @classmethod
    def setUpClass(cls):
        cls.js = report._FOOTER_GLUE

    def test_goto_tab_toggles_data_active_body_class(self):
        m = re.search(r'function gotoTab\(key\)\s*\{([\s\S]*?)\n\}', self.js)
        self.assertIsNotNone(m)
        self.assertIn("classList.toggle('report-data-active', key === 'data')", m.group(1))

    def test_init_report_page_replays_table_interactions(self):
        m = re.search(r'function initReportPage\(\)\s*\{(.*?)\n\s*\}', self.js, re.S)
        self.assertIsNotNone(m)
        self.assertIn("initReportTableInteractions()", m.group(1))

    def test_compact_full_mode_and_truncation(self):
        self.assertIn("setReportTableMode", self.js)
        self.assertIn("refreshReportTruncated", self.js)
        self.assertIn("scrollHeight > inner.clientHeight + 1", self.js)
        self.assertIn("sqlreport_report_table_mode", self.js)

    def test_cell_pop_json_pretty_and_copy_raw(self):
        self.assertIn("JSON.stringify(JSON.parse(trimmed), null, 2)", self.js)
        self.assertIn("copyCellPopRaw", self.js)
        self.assertIn("fallbackCopyText", self.js)

    def test_freeze_prefix_offsets_and_url_sync(self):
        self.assertIn("--freeze-left", self.js)
        self.assertIn("frozen-edge", self.js)
        self.assertIn("onFreezePinClick", self.js)
        self.assertIn("clearFreeze", self.js)
        self.assertIn("params.set('freeze', String(n))", self.js)

    def test_build_report_url_preserves_freeze_and_clamps_after_field_settings(self):
        fn = re.search(r'function buildReportUrl\(overrides\)\s*\{(.*?)\n\}', self.js, re.S)
        self.assertIsNotNone(fn)
        self.assertIn("freeze: 1", fn.group(1))
        self.assertIn("freezeVal", fn.group(1))
        field = re.search(r'function applyFieldSettings\(\)\s*\{(.*?)\n\}', self.js, re.S)
        self.assertIsNotNone(field)
        self.assertIn("fz > cols.length", field.group(1))

    def test_apply_rules_json_handles_freeze_cols(self):
        fn = re.search(r'function applyRulesJson\(\)\s*\{(.*?)\n \}', render._COMMON_JS, re.S)
        self.assertIsNotNone(fn)
        self.assertIn("freeze_cols", fn.group(1))
        self.assertIn("params.set('freeze'", fn.group(1))


class TestTableCssContracts(unittest.TestCase):
    """双层吸顶/截断/冻结/浮层样式与 PC-移动端一致性"""

    @classmethod
    def setUpClass(cls):
        cls.css = render._COMMON_CSS

    def test_double_sticky_headers(self):
        self.assertRegex(self.css, r'#reportDataTable thead th\{[^}]*position:sticky;top:0')
        self.assertRegex(self.css, r'#reportDataTable thead \.qf-row td\{[^}]*position:sticky;top:38px')

    def test_workspace_viewport_flex(self):
        self.assertRegex(self.css, r'body\.report-page\.report-data-active \.container\{[^}]*height:100%')
        self.assertRegex(self.css, r'@supports \(height:100dvh\)\{body\.report-page\.report-data-active\{height:100dvh\}\}')
        self.assertRegex(self.css, r'\.report-data-workspace \.table-wrap\{[^}]*flex:1 1 auto;min-height:180px;max-height:none')

    def test_compact_clamp_and_truncated_pointer(self):
        self.assertRegex(self.css, r'#reportDataTable \.cell-inner\{[^}]*-webkit-line-clamp:2')
        self.assertIn("#reportDataPanel.full-mode #reportDataTable .cell-inner", self.css)
        self.assertIn("#reportDataTable tbody td.truncated{cursor:pointer}", self.css)

    def test_frozen_and_cell_pop(self):
        self.assertIn("#reportDataTable .frozen{position:sticky !important;left:var(--freeze-left,0px)}", self.css)
        self.assertIn(".cell-pop.on{display:flex}", self.css)
        self.assertIn(".cell-pop-backdrop.on{display:block}", self.css)

    def test_truncated_badge_chinese_font_at_least_12px(self):
        """「查看全文」汉字徽标字号 >= 12px（用户要求：汉字最小 12px）"""
        m = re.search(r'#reportDataTable tbody td\.truncated::after\{([^}]*)\}', self.css)
        self.assertIsNotNone(m)
        self.assertRegex(m.group(1), r'font-size:\s*var\(--fs-12\)')
        self.assertNotRegex(m.group(1), r'font-size:\s*10px')

    def test_help_chinese_text_at_least_12px(self):
        """筛选/规则帮助组件内中文正文与提示不低于 12px"""
        a = self.css.index('/* ------------------------------------- 8.1 嵌套筛选')
        b = self.css.index('.pagination{', a)
        block = self.css[a:b]
        self.assertNotIn('font-size:var(--fs-11)', block)
        self.assertNotIn('font-size:11px', block)
        self.assertRegex(block, r'\.fh-notes\{[^}]*font-size:var\(--fs-12\)')

    def test_mobile_keeps_freeze_and_workspace(self):
        mobile = re.search(r'@media \(max-width:640px\)\{(.*?)\n\}', self.css, re.S)
        self.assertIsNotNone(mobile)
        # 移动端靠同一套视口 flex 工作区，不再写死高度媒体查询
        self.assertIn(".container{padding:12px}", mobile.group(1))
        # 移动端不屏蔽冻结列与全文浮层（语义与 PC 一致）
        self.assertNotIn(".frozen{display:none}", mobile.group(1))
        self.assertNotIn(".cell-pop{display:none}", mobile.group(1))


if __name__ == "__main__":
    unittest.main()
