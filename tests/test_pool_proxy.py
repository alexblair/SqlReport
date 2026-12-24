"""集中代理配置与连接池绑定：DAL/迁移 19、CRUD 表单、代理检测与自动解绑。"""

import json
import sqlite3
import unittest
import urllib.parse
from unittest.mock import MagicMock, patch

import config
import config_db
import db
import mysql_proxy
import query_executor
import render
from tests.test_base import BaseConfigTest


def _proxy_form(**overrides):
    vals = {
        "name": "内网 HTTP 代理",
        "proxy_type": "http",
        "proxy_host": "10.0.0.1",
        "proxy_port": "8080",
        "proxy_user": "pu",
        "proxy_password": "pp",
    }
    vals.update(overrides)
    return urllib.parse.urlencode(vals)


def _pool_form(**overrides):
    vals = {
        "name": "代理池",
        "host": "10.0.0.5",
        "port": "3306",
        "user": "root",
        "password": "secret",
        "database": "analytics",
        "proxy_enabled": "1",
        "proxy_id": "1",
    }
    vals.update(overrides)
    return urllib.parse.urlencode(vals)


class TestProxyDAL(BaseConfigTest):
    def test_add_get_update_delete_proxy(self):
        pid = db.add_proxy(self.conn, "代理A", "socks5", "10.0.0.1", 1080,
                           "pu", "pp", session_user="admin")
        px = db.get_proxy(self.conn, pid)
        self.assertEqual(px["name"], "代理A")
        self.assertEqual(px["proxy_type"], "socks5")
        self.assertEqual(px["proxy_host"], "10.0.0.1")
        self.assertEqual(px["proxy_port"], 1080)
        self.assertEqual(px["proxy_user"], "pu")
        self.assertEqual(px["proxy_password"], "pp")

        ok = db.update_proxy(self.conn, pid, "代理B", "http", "10.0.0.2", 8080,
                             "", "newpw", session_user="admin")
        self.assertTrue(ok)
        px = db.get_proxy(self.conn, pid)
        self.assertEqual(px["name"], "代理B")
        self.assertEqual(px["proxy_type"], "http")
        self.assertEqual(px["proxy_host"], "10.0.0.2")
        self.assertEqual(px["proxy_password"], "newpw")
        self.assertFalse(db.update_proxy(self.conn, 999, "x", "http", "h", 1, "", ""))
        self.assertTrue(db.delete_proxy(self.conn, pid, session_user="admin"))
        self.assertIsNone(db.get_proxy(self.conn, pid))
        self.assertFalse(db.delete_proxy(self.conn, 999))

    def test_audit_values_omit_proxy_passwords(self):
        with patch("config_db._write_audit_log") as audit:
            pid = db.add_proxy(self.conn, "审计代理", "http", "10.0.0.1", 8080,
                               "pu", "TOP-SECRET")
        after = audit.call_args.kwargs.get("after_value")
        self.assertIn("proxy_host", after)
        self.assertNotIn("proxy_password", after)
        self.assertNotIn("TOP-SECRET", json.dumps(after, ensure_ascii=False))

        with patch("config_db._write_audit_log") as audit:
            db.update_proxy(self.conn, pid, "审计代理2", "http", "10.0.0.2", 8081,
                            "pu", "TOP-SECRET2", session_user="admin")
        for key in ("before_value", "after_value"):
            val = audit.call_args.kwargs.get(key)
            self.assertNotIn("TOP-SECRET", json.dumps(val, ensure_ascii=False))
            self.assertNotIn("proxy_password", json.dumps(val, ensure_ascii=False))

    def test_delete_proxy_auto_unbinds_pools(self):
        proxy_id = db.add_proxy(self.conn, "将被删代理", "http", "10.0.0.1", 8080, "", "")
        other_id = db.add_proxy(self.conn, "保留代理", "socks5", "10.0.0.2", 1080, "", "")
        p1 = db.add_pool(self.conn, "池1", "h1", 3306, "u", "p", "d",
                         proxy_enabled=1, proxy_id=proxy_id)
        p2 = db.add_pool(self.conn, "池2", "h2", 3306, "u", "p", "d",
                         proxy_enabled=0, proxy_id=proxy_id)
        p3 = db.add_pool(self.conn, "池3", "h3", 3306, "u", "p", "d",
                         proxy_enabled=1, proxy_id=other_id)

        before = db.get_pool(self.conn, p1)
        self.assertEqual(before["proxy_id"], proxy_id)
        self.assertEqual(before["proxy_name"], "将被删代理")
        self.assertEqual(before["proxy_enabled"], 1)
        self.assertEqual(db.count_pools_by_proxy(self.conn).get(proxy_id), 2)

        self.assertTrue(db.delete_proxy(self.conn, proxy_id))
        # 连接池本身保留，但绑定关系与启用状态自动清除
        for pool_id in (p1, p2):
            pool = db.get_pool(self.conn, pool_id)
            self.assertIsNotNone(pool)
            self.assertIsNone(pool["proxy_id"])
            self.assertEqual(pool["proxy_enabled"], 0)
            self.assertIsNone(pool.get("proxy_type"))
        self.assertEqual(db.get_pool(self.conn, p3)["proxy_id"], other_id)

    def test_move_and_count_proxies(self):
        a = db.add_proxy(self.conn, "A", "http", "h", 1, "", "")
        b = db.add_proxy(self.conn, "B", "http", "h", 2, "", "")
        self.assertEqual([p["id"] for p in db.get_all_proxies(self.conn)], [a, b])
        self.assertTrue(db.move_proxy(self.conn, b, "up"))
        self.assertEqual([p["id"] for p in db.get_all_proxies(self.conn)], [b, a])
        self.assertFalse(db.move_proxy(self.conn, b, "up"))

    def test_get_pool_merges_selected_proxy_and_pool_key_changes(self):
        proxy_id = db.add_proxy(self.conn, "出口代理", "socks5", "10.0.0.9", 1080,
                                "pu", "pp")
        pool_id = db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d",
                              proxy_enabled=1, proxy_id=proxy_id)
        pool = db.get_pool(self.conn, pool_id)
        self.assertEqual(pool["proxy_id"], proxy_id)
        self.assertEqual(pool["proxy_type"], "socks5")
        self.assertEqual(pool["proxy_host"], "10.0.0.9")
        self.assertEqual(pool["proxy_port"], 1080)
        self.assertEqual(pool["proxy_user"], "pu")
        self.assertEqual(pool["proxy_password"], "pp")
        key_before = query_executor._pool_key(pool, None)
        db.update_proxy(self.conn, proxy_id, "出口代理", "socks5", "10.0.0.10", 1080,
                        "pu", "pp")
        key_after = query_executor._pool_key(db.get_pool(self.conn, pool_id), None)
        self.assertNotEqual(key_before, key_after)

    def test_schema_and_migration_19_dedup_legacy_inline_proxies(self):
        for engine in ("sqlite3", "mysql"):
            schema = config_db._get_schema_sql(engine)
            self.assertIn("CREATE TABLE IF NOT EXISTS proxies", schema)
            self.assertIn("proxy_id", schema)

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            conn.execute(
                "CREATE TABLE connection_pools ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, "
                "host TEXT NOT NULL, port INTEGER NOT NULL DEFAULT 3306, "
                "user TEXT NOT NULL, password TEXT NOT NULL, "
                "database TEXT NOT NULL, proxy_enabled INTEGER NOT NULL DEFAULT 0, "
                "proxy_type TEXT NOT NULL DEFAULT 'http', "
                "proxy_host TEXT NOT NULL DEFAULT '', "
                "proxy_port INTEGER NOT NULL DEFAULT 0, "
                "proxy_user TEXT NOT NULL DEFAULT '', "
                "proxy_password TEXT NOT NULL DEFAULT '', "
                "sort_order INTEGER NOT NULL DEFAULT 0)")
            conn.executemany(
                "INSERT INTO connection_pools (name,host,port,user,password,database,"
                "proxy_enabled,proxy_type,proxy_host,proxy_port,proxy_user,"
                "proxy_password) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    ("池A", "h1", 3306, "u", "p", "d1", 1, "http", "10.0.0.1", 8080, "pu", "pp"),
                    ("池B", "h2", 3306, "u", "p", "d2", 1, "http", "10.0.0.1", 8080, "pu", "pp"),
                    ("池C", "h3", 3306, "u", "p", "d3", 1, "socks5", "10.0.0.2", 1080, "", ""),
                    ("池D", "h4", 3306, "u", "p", "d4", 1, "http", "", 0, "", ""),
                ])
            conn.commit()
            with patch("db._get_engine", return_value="sqlite3"):
                config_db.init_db(conn)
            cols = {row[1] for row in conn.execute("PRAGMA table_info(connection_pools)")}
            self.assertIn("proxy_id", cols)
            proxies = db.get_all_proxies(conn)
            self.assertEqual(len(proxies), 2, proxies)
            by_id = {p["id"]: p for p in proxies}
            rows = {r["name"]: r for r in conn.execute(
                "SELECT * FROM connection_pools ORDER BY id").fetchall()}
            self.assertEqual(rows["池A"]["proxy_id"], rows["池B"]["proxy_id"])
            self.assertEqual(rows["池A"]["proxy_enabled"], 1)
            px_a = by_id[rows["池A"]["proxy_id"]]
            self.assertEqual(px_a["proxy_type"], "http")
            self.assertEqual(px_a["proxy_host"], "10.0.0.1")
            self.assertEqual(px_a["proxy_port"], 8080)
            px_c = by_id[rows["池C"]["proxy_id"]]
            self.assertEqual(px_c["proxy_type"], "socks5")
            # 无效旧配置降级为禁用代理，不影响连接池本身
            self.assertEqual(rows["池D"]["proxy_enabled"], 0)
            self.assertIsNone(rows["池D"]["proxy_id"])
        finally:
            conn.close()


class TestProxyUI(BaseConfigTest):
    def test_routes_parse(self):
        self.assertEqual(
            config.parse_config_path("/config/proxies"),
            {"section": "proxies", "action": "list", "id": None,
             "report_id": None, "endpoint_id": None})
        self.assertEqual(
            config.parse_config_path("/config/proxies/add")["action"], "add")
        self.assertEqual(
            config.parse_config_path("/config/proxies/3/edit"),
            {"section": "proxies", "action": "edit", "id": 3,
             "report_id": None, "endpoint_id": None})
        self.assertEqual(
            config.parse_config_path("/config/proxies/test")["action"], "test")

    def test_nav_and_overview_link_to_proxy_config(self):
        code, body, _ = config.handle_request(self.conn, "GET", "/config", "")
        self.assertEqual(code, 200)
        self.assertIn("代理配置", body)
        self.assertIn('href="/config/proxies"', body)
        self.assertIn("个代理", body)

    def test_proxies_page_lists_and_links_pools(self):
        pid = db.add_proxy(self.conn, "本地代理", "socks5", "127.0.0.1", 6016,
                           "pu", "secret")
        db.add_pool(self.conn, "绑定池", "h", 3306, "u", "p", "d",
                    proxy_enabled=1, proxy_id=pid)
        db.add_pool(self.conn, "直连池", "h2", 3306, "u", "p", "d")
        code, body, _ = config.handle_request(self.conn, "GET", "/config/proxies", "")
        self.assertEqual(code, 200)
        self.assertIn("代理配置", body)
        self.assertIn("本地代理", body)
        self.assertIn("SOCKS5 127.0.0.1:6016", body)
        self.assertIn("绑定池", body)
        self.assertIn("自动解除代理绑定", body)
        self.assertNotIn("secret", body)

    def test_proxy_form_and_crud(self):
        code, body, _ = config.handle_request(self.conn, "GET", "/config/proxies/add", "")
        self.assertEqual(code, 200)
        for name in ("name", "proxy_type", "proxy_host", "proxy_port",
                     "proxy_user", "proxy_password", "test_host", "test_port"):
            self.assertIn(f'name="{name}"', body)
        self.assertIn("测试代理", body)
        self.assertIn("/config/proxies/test", body)

        code, body, headers = config.handle_request(
            self.conn, "POST", "/config/proxies/add", "", _proxy_form())
        self.assertEqual(code, 302, body)
        px = db.get_all_proxies(self.conn)[0]
        self.assertEqual(px["name"], "内网 HTTP 代理")
        self.assertEqual(px["proxy_host"], "10.0.0.1")
        self.assertEqual(px["proxy_port"], 8080)
        self.assertEqual(px["proxy_password"], "pp")

        # 编辑：密码留空沿用已存密码；表单不回显密码
        form = _proxy_form(name="改名代理", proxy_password="", proxy_port="8081")
        code, body, _ = config.handle_request(
            self.conn, "POST", f"/config/proxies/{px['id']}/edit", "", form)
        self.assertEqual(code, 302, body)
        px2 = db.get_proxy(self.conn, px["id"])
        self.assertEqual(px2["name"], "改名代理")
        self.assertEqual(px2["proxy_port"], 8081)
        self.assertEqual(px2["proxy_password"], "pp")
        code, body, _ = config.handle_request(
            self.conn, "GET", f"/config/proxies/{px['id']}/edit", "")
        self.assertIn("改名代理", body)
        self.assertNotIn("pp", body.split("proxy_password", 1)[1][:200])

        # 校验：非法端口/缺主机返回表单错误
        code, body, _ = config.handle_request(
            self.conn, "POST", "/config/proxies/add", "",
            _proxy_form(name="坏代理", proxy_port="abc"))
        self.assertEqual(code, 200)
        self.assertIn("代理端口必须是数字", body)
        code, body, _ = config.handle_request(
            self.conn, "POST", "/config/proxies/add", "",
            _proxy_form(name="坏代理", proxy_host=""))
        self.assertEqual(code, 200)
        self.assertIn("代理主机", body)

        # 复制
        form = _proxy_form(name="改名代理 (副本)", proxy_password="")
        code, body, _ = config.handle_request(
            self.conn, "POST", f"/config/proxies/{px['id']}/copy", "", form)
        self.assertEqual(code, 302, body)
        proxies = db.get_all_proxies(self.conn)
        self.assertEqual(len(proxies), 2)
        copied = next(p for p in proxies if p["name"] == "改名代理 (副本)")
        self.assertEqual(copied["proxy_password"], "pp")

        # 删除
        code, body, _ = config.handle_request(
            self.conn, "POST", f"/config/proxies/{px['id']}/delete", "", "")
        self.assertEqual(code, 302)
        self.assertIn("已删除", urllib.parse.unquote(body))

    def test_delete_proxy_via_route_unbinds_and_flashes(self):
        pid = db.add_proxy(self.conn, "待删代理", "http", "10.0.0.1", 8080, "", "")
        pool_id = db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d",
                              proxy_enabled=1, proxy_id=pid)
        code, body, _ = config.handle_request(
            self.conn, "POST", f"/config/proxies/{pid}/delete", "", "")
        self.assertEqual(code, 302)
        text = urllib.parse.unquote_plus(body)
        self.assertIn("已自动解除 1 个连接池的代理绑定", text)
        self.assertIsNotNone(db.get_pool(self.conn, pool_id))
        pool = db.get_pool(self.conn, pool_id)
        self.assertIsNone(pool["proxy_id"])
        self.assertEqual(pool["proxy_enabled"], 0)

    def test_move_proxy_route(self):
        a = db.add_proxy(self.conn, "A", "http", "h", 1, "", "")
        b = db.add_proxy(self.conn, "B", "http", "h", 2, "", "")
        code, body, _ = config.handle_request(
            self.conn, "POST", f"/config/proxies/{b}/move-up", "", "")
        self.assertEqual(code, 302)
        self.assertIn("已上移", urllib.parse.unquote(body))
        self.assertEqual([p["id"] for p in db.get_all_proxies(self.conn)], [b, a])

    def test_proxy_test_route_ajax_with_target_and_service_only(self):
        with patch("mysql_proxy.test_proxy", return_value=(True, "代理可用：ok")) as tp:
            code, body, headers = config.handle_request(
                self.conn, "POST", "/config/proxies/test", "",
                _proxy_form(test_host="10.0.0.5", test_port="3306", test_ajax="1"))
        self.assertEqual(code, 200)
        payload = json.loads(body)
        self.assertTrue(payload["ok"])
        self.assertIn("代理可用", payload["flash"])
        tp.assert_called_once()
        cfg, host, port = tp.call_args.args[:3]
        self.assertEqual(cfg["proxy_host"], "10.0.0.1")
        self.assertEqual(cfg["proxy_port"], 8080)
        self.assertEqual(cfg["proxy_user"], "pu")
        self.assertEqual(cfg["proxy_password"], "pp")
        self.assertEqual((host, port), ("10.0.0.5", 3306))

        with patch("mysql_proxy.probe_proxy_service",
                   return_value=(True, "代理服务可连接")) as probe:
            code, body, _ = config.handle_request(
                self.conn, "POST", "/config/proxies/test", "",
                _proxy_form(test_ajax="1"))
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])
        probe.assert_called_once()

    def test_proxy_test_route_uses_stored_password_on_edit(self):
        pid = db.add_proxy(self.conn, "编辑测试", "http", "10.0.0.1", 8080, "pu", "storedpw")
        form = _proxy_form(proxy_id=str(pid), proxy_password="", test_ajax="1",
                           test_host="h", test_port="3306")
        with patch("mysql_proxy.test_proxy", return_value=(True, "ok")) as tp:
            code, body, _ = config.handle_request(
                self.conn, "POST", "/config/proxies/test", "", form)
        self.assertEqual(code, 200)
        self.assertEqual(tp.call_args.args[0]["proxy_password"], "storedpw")

    def test_proxy_test_route_validation_errors_json(self):
        with patch("mysql_proxy.test_proxy") as tp:
            code, body, _ = config.handle_request(
                self.conn, "POST", "/config/proxies/test", "",
                _proxy_form(proxy_host="", test_host="h", test_port="3306",
                            test_ajax="1"))
        self.assertEqual(code, 200)
        payload = json.loads(body)
        self.assertFalse(payload["ok"])
        self.assertIn("代理主机", payload["flash"])
        tp.assert_not_called()


class TestPoolProxyBindingUI(BaseConfigTest):
    def setUp(self):
        super().setUp()
        self.proxy_id = db.add_proxy(self.conn, "集中SOCKS5", "socks5",
                                     "127.0.0.1", 6016, "pu", "pp")
        self.other_proxy_id = db.add_proxy(self.conn, "备用HTTP", "http",
                                           "10.0.0.2", 8080, "", "")

    def test_pool_form_only_selects_central_proxy(self):
        code, body, _ = config.handle_request(self.conn, "GET", "/config/pools/add", "")
        self.assertEqual(code, 200)
        self.assertIn('name="proxy_enabled"', body)
        self.assertIn('name="proxy_id"', body)
        self.assertIn("集中SOCKS5", body)
        self.assertIn("备用HTTP", body)
        self.assertIn('href="/config/proxies"', body)
        # 连接池表单不再有内联代理参数字段
        for name in ("proxy_type", "proxy_host", "proxy_port",
                     "proxy_user", "proxy_password"):
            self.assertNotIn(f'name="{name}"', body)

    def test_pool_add_bind_and_unbind_on_proxy_delete(self):
        pid = db.add_pool(self.conn, "绑定池", "h", 3306, "u", "p", "d")
        form = _pool_form(name="绑定池", password="", proxy_enabled="1",
                          proxy_id=str(self.proxy_id))
        code, body, _ = config.handle_request(
            self.conn, "POST", f"/config/pools/{pid}/edit", "", form)
        self.assertEqual(code, 302, body)
        pool = db.get_pool(self.conn, pid)
        self.assertEqual(pool["proxy_enabled"], 1)
        self.assertEqual(pool["proxy_id"], self.proxy_id)
        self.assertEqual(pool["proxy_type"], "socks5")

        code, body, _ = config.handle_request(self.conn, "GET", "/config/pools", "")
        self.assertIn("代理 集中SOCKS5 · SOCKS5 127.0.0.1:6016", body)

        # 删除代理 → 连接池自动解除绑定并回到直连
        config.handle_request(
            self.conn, "POST", f"/config/proxies/{self.proxy_id}/delete", "", "")
        pool = db.get_pool(self.conn, pid)
        self.assertIsNone(pool["proxy_id"])
        self.assertEqual(pool["proxy_enabled"], 0)
        code, body, _ = config.handle_request(self.conn, "GET", "/config/pools", "")
        self.assertNotIn("集中SOCKS5", body)

    def test_pool_add_requires_proxy_when_enabled(self):
        form = _pool_form(proxy_enabled="1", proxy_id="0")
        code, body, _ = config.handle_request(
            self.conn, "POST", "/config/pools/add", "", form)
        self.assertEqual(code, 200)
        self.assertIn("启用代理时必须选择一个可用代理", body)
        self.assertEqual(db.get_all_pools(self.conn), [])

    def test_pool_add_rejects_missing_or_invalid_proxy(self):
        form = _pool_form(proxy_enabled="1", proxy_id="999")
        code, body, _ = config.handle_request(
            self.conn, "POST", "/config/pools/add", "", form)
        self.assertEqual(code, 200)
        self.assertIn("所选代理不存在", body)
        self.assertEqual(db.get_all_pools(self.conn), [])

        # 禁用代理但选择了一个已存在代理：允许保存 selection，且列表不显示代理徽标
        form = _pool_form(name="禁用代理池", proxy_enabled="0", proxy_id=str(self.proxy_id))
        code, body, _ = config.handle_request(
            self.conn, "POST", "/config/pools/add", "", form)
        self.assertEqual(code, 302, body)
        pool = db.get_all_pools(self.conn)[0]
        self.assertEqual(pool["proxy_enabled"], 0)
        self.assertEqual(pool["proxy_id"], self.proxy_id)
        code, body, _ = config.handle_request(self.conn, "GET", "/config/pools", "")
        self.assertNotIn("代理 集中SOCKS5", body)

    def test_pool_copy_inherits_selected_proxy(self):
        pid = db.add_pool(self.conn, "源池", "h", 3306, "u", "p", "d",
                          proxy_enabled=1, proxy_id=self.proxy_id)
        form = _pool_form(name="源池 (副本)", password="p", proxy_enabled="1",
                          proxy_id=str(self.proxy_id))
        code, body, _ = config.handle_request(
            self.conn, "POST", f"/config/pools/{pid}/copy", "", form)
        self.assertEqual(code, 302, body)
        copied = next(p for p in db.get_all_pools(self.conn) if p["name"] == "源池 (副本)")
        self.assertEqual(copied["proxy_id"], self.proxy_id)
        self.assertEqual(copied["proxy_password"], "pp")

    def test_pool_test_proxy_uses_selected_central_proxy(self):
        with patch("mysql_proxy.test_proxy", return_value=(True, "代理可用：ok")) as tp:
            code, body, _ = config.handle_request(
                self.conn, "POST", "/config/pools/test-proxy", "",
                _pool_form(proxy_enabled="1", proxy_id=str(self.proxy_id),
                           host="10.0.0.5", port="3306", test_ajax="1"))
        self.assertEqual(code, 200)
        payload = json.loads(body)
        self.assertTrue(payload["ok"])
        cfg, host, port = tp.call_args.args[:3]
        self.assertEqual(cfg["type"], "socks5")
        self.assertEqual(cfg["host"], "127.0.0.1")
        self.assertEqual(cfg["port"], 6016)
        self.assertEqual((host, port), ("10.0.0.5", 3306))

    def test_pool_test_connection_uses_selected_proxy(self):
        fake_conn = MagicMock()
        with patch("mysql_proxy.connect_with_proxy", return_value=fake_conn) as cp, \
             patch("mysql.connector.connect") as mc:
            code, body, _ = config.handle_request(
                self.conn, "POST", "/config/pools/test", "",
                _pool_form(proxy_enabled="1", proxy_id=str(self.proxy_id),
                           test_ajax="1"))
        self.assertEqual(code, 200)
        payload = json.loads(body)
        self.assertTrue(payload["ok"])
        self.assertIn("已通过 SOCKS5 代理「集中SOCKS5」", payload["flash"])
        cp.assert_called_once()
        mc.assert_not_called()
        fake_conn.close.assert_called_once()

    def test_pool_test_connection_direct_when_proxy_disabled(self):
        fake_conn = MagicMock()
        with patch("mysql.connector.connect", return_value=fake_conn) as mc, \
             patch("mysql_proxy.connect_with_proxy") as cp:
            code, body, _ = config.handle_request(
                self.conn, "POST", "/config/pools/test", "",
                _pool_form(proxy_enabled="0", proxy_id="0", test_ajax="1"))
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])
        mc.assert_called_once()
        cp.assert_not_called()


class TestPoolProxyFormHtmlContract(unittest.TestCase):
    def test_form_script_handles_proxy_toggle_and_test(self):
        html = render.build_pool_form_html(proxies=[
            {"id": 1, "name": "P1", "proxy_type": "socks5",
             "proxy_host": "127.0.0.1", "proxy_port": 1080}])
        self.assertIn("function testPoolConnection(form)", html)
        self.assertIn("function testPoolProxy(form)", html)
        self.assertIn("function togglePoolProxyFields(el)", html)
        self.assertIn("classList.toggle('hidden'", html)
        self.assertIn("/config/pools/test-proxy", html)
        self.assertIn("/config/proxies", html)
        self.assertIn("P1", html)

    def test_proxy_form_script_and_defaults(self):
        html = render.build_proxy_form_html()
        self.assertIn('action="/config/proxies/add"', html)
        self.assertIn('value="8080"', html)
        self.assertIn("function testProxyConfig(form)", html)
        self.assertIn("/config/proxies/test", html)
        self.assertIn("测试目标主机", html)

    def test_section_lists_proxy_only_when_enabled(self):
        pools = [
            {"id": 1, "name": "P1", "host": "h", "port": 3306, "user": "u",
             "database": "d", "proxy_enabled": 1, "proxy_id": 2,
             "proxy_name": "代理甲", "proxy_type": "socks5",
             "proxy_host": "proxy.local", "proxy_port": 1080},
            {"id": 2, "name": "P2", "host": "h2", "port": 3306, "user": "u",
             "database": "d", "proxy_enabled": 0, "proxy_id": 2,
             "proxy_name": "代理甲", "proxy_type": "socks5",
             "proxy_host": "proxy.local", "proxy_port": 1080},
        ]
        html = render.build_pool_section_html(pools)
        self.assertIn("代理 代理甲 · SOCKS5 proxy.local:1080", html)
        self.assertEqual(html.count("代理 代理甲"), 1)


if __name__ == "__main__":
    unittest.main()
