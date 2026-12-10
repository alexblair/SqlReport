"""免登录 API 探针页测试（路由注册 / 接口清单 / 页面注入 / JS 语法）。"""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import api_probe
import server


class TestApiProbeRoute(unittest.TestCase):
    def test_public_get_route_with_db(self):
        route = server._match_route("GET", "/api/checkall")
        self.assertIsNotNone(route)
        self.assertFalse(route.needs_auth, "探针页必须免登录")
        self.assertTrue(route.needs_db, "探针页需读取启用的接口清单")
        self.assertEqual(route.handler, "_handle_api_probe")

    def test_route_precedes_api_wildcard(self):
        paths = [r.pattern.pattern for r in server.ROUTES]
        self.assertLess(paths.index(r"^/api/checkall$"), paths.index(r"^/api/"))

    def test_old_address_no_longer_special(self):
        self.assertIsNone(server._match_route("GET", "/api-probe"), "旧地址已不存在")

    def test_handler_method_exists(self):
        self.assertTrue(hasattr(server.ReportHandler, "_handle_api_probe"))


class TestCollectEndpoints(unittest.TestCase):
    @patch("api_probe.config_db.get_api_key_counts", return_value={2: 1, 3: 0})
    @patch("api_probe.config_db.get_all_api_endpoints", return_value=[
        {"id": 1, "name": "公开接口", "url_path": "/api/a", "enabled": 1, "api_key": ""},
        {"id": 2, "name": "有 Key", "url_path": "/api/b", "enabled": 1, "api_key": ""},
        {"id": 3, "name": "旧列 Key", "url_path": "api/c", "enabled": 1, "api_key": "sk-x"},
        {"id": 4, "name": "禁用接口", "url_path": "/api/d", "enabled": 0, "api_key": ""},
    ])
    def test_only_enabled_and_auth_flag(self, _endpoints, _counts):
        out = api_probe.collect_endpoints(object())
        self.assertEqual([x["name"] for x in out],
                         ["公开接口", "有 Key", "旧列 Key"])
        self.assertEqual([x["auth"] for x in out], [False, True, True])
        self.assertEqual(out[2]["path"], "/api/c", "历史无斜杠路径只补一个斜杠")

    @patch("api_probe.config_db.get_api_key_counts", return_value={})
    @patch("api_probe.config_db.get_all_api_endpoints", return_value=[])
    def test_empty_list(self, _endpoints, _counts):
        self.assertEqual(api_probe.collect_endpoints(object()), [])


class TestEmbedJson(unittest.TestCase):
    def test_closing_tag_escaped(self):
        text = api_probe._embed_json([{"name": "</script><b>x</b>"}])
        self.assertIn("<\\/script>", text)
        self.assertNotIn("</script>", text)


class TestBuildPage(unittest.TestCase):
    @patch("api_probe.collect_endpoints", return_value=[
        {"name": "竞标列表", "path": "/api/fish/bidding/bidding_list_v2.json", "auth": False},
        {"name": "订单", "path": "/api/order", "auth": True},
    ])
    def test_page_contract(self, _endpoints):
        html = api_probe.build_page(object())
        for marker in (
            '<!DOCTYPE html>', '<style>', 'id="probe-endpoints"',
            'name="probe-prefix"', '使用系统地址',
            'https://alexblair.synology.me:999/', 'id="probe-custom"',
            'id="probe-run"', 'id="probe-rows"', '查看数据',
            '@media (max-width:1024px)', 'aria-expanded',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, html)
        for forbidden in (
            'class="sidebar"', '/static/vendor', 'common.css', 'common.js',
            '退出', 'render_page_header', 'render_page_footer', 'Set-Cookie',
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, html)
        self.assertIn("bidding_list_v2.json", html)
        self.assertEqual(html.count('id="probe-endpoints"'), 1)
        self.assertEqual(html.count("<script"), 2, "仅数据块 + 探针脚本")

    @patch("api_probe.collect_endpoints", return_value=[
        {"name": "</script><script>alert(1)</script>", "path": "/api/x", "auth": False}])
    def test_endpoint_name_cannot_break_out_of_json(self, _endpoints):
        html = api_probe.build_page(object())
        self.assertNotIn("</script><script>", html)
        self.assertIn("<\\/script>", html)

    @patch("api_probe.collect_endpoints", return_value=[])
    def test_empty_endpoints_renders_placeholder(self, _endpoints):
        html = api_probe.build_page(object())
        self.assertIn("当前没有启用的 API 接口", html)


class TestProbeJsSyntax(unittest.TestCase):
    def test_node_check(self):
        if not hasattr(subprocess, "run"):
            self.skipTest("subprocess.run 不可用")
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node，跳过 JS 语法检查")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "probe.js"
            p.write_text(api_probe._PROBE_JS, encoding="utf-8")
            proc = subprocess.run([node, "--check", str(p)],
                                  capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_no_literal_script_close_in_js(self):
        # 内联 JS 里禁止字面量 </script>（会提前闭合脚本块）
        self.assertIsNone(re.search(r"</script", api_probe._PROBE_JS, re.I))


if __name__ == "__main__":
    unittest.main()
