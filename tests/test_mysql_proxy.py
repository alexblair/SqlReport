"""MySQL 代理支持：HTTP CONNECT / SOCKS5 握手、隧道、连接池接入与配置校验。"""

import socket
import struct
import threading
import unittest
from unittest.mock import MagicMock, patch

import mysql_proxy
import query_executor
from query_executor import create_mysql_connection, clear_pools


class _OneShotListener:
    """单连接测试监听器：accept 一次后把连接交给 handler(conn)。"""

    def __init__(self, handler):
        self.handler = handler
        self.error = None
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(1)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            conn, _ = self._sock.accept()
            with conn:
                conn.settimeout(2)
                self.handler(conn)
        except Exception as exc:  # noqa: BLE001
            self.error = exc
        finally:
            try:
                self._sock.close()
            except OSError:
                pass

    def join(self, timeout=2):
        self._thread.join(timeout=timeout)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.join()
        try:
            self._sock.close()
        except OSError:
            pass


def _recv_exact(conn, n):
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf


def _recv_until(conn, marker):
    buf = b""
    while marker not in buf:
        chunk = conn.recv(1)
        if not chunk:
            break
        buf += chunk
    return buf


def _read_socks5_auth(conn):
    ver = _recv_exact(conn, 1)
    ulen = _recv_exact(conn, 1)[0]
    user = _recv_exact(conn, ulen)
    plen = _recv_exact(conn, 1)[0]
    password = _recv_exact(conn, plen)
    return ver + bytes([ulen]) + user + bytes([plen]) + password


def _proxy_cfg(**overrides):
    cfg = {
        "proxy_enabled": 1,
        "proxy_type": "http",
        "proxy_host": "127.0.0.1",
        "proxy_port": 8080,
        "proxy_user": "",
        "proxy_password": "",
    }
    cfg.update(overrides)
    return cfg


class TestProxyConfig(unittest.TestCase):
    def test_disabled_signature_is_uniform(self):
        self.assertEqual(mysql_proxy.proxy_signature({}), (0,))
        self.assertEqual(
            mysql_proxy.proxy_signature({"proxy_enabled": 0, "proxy_host": "x"}),
            (0,))

    def test_enabled_signature_changes_with_fields(self):
        base = mysql_proxy.proxy_signature(_proxy_cfg(proxy_user="u", proxy_password="p"))
        self.assertEqual(
            mysql_proxy.proxy_signature(_proxy_cfg(proxy_user="u", proxy_password="p")),
            base)
        for change in (
            {"proxy_type": "socks5"},
            {"proxy_host": "127.0.0.2"},
            {"proxy_port": 1080},
            {"proxy_user": "u2"},
            {"proxy_password": "p2"},
        ):
            fields = {"proxy_user": "u", "proxy_password": "p"}
            fields.update(change)
            self.assertNotEqual(
                mysql_proxy.proxy_signature(_proxy_cfg(**fields)), base, change)

    def test_validation_errors_are_actionable_chinese(self):
        cases = [
            (_proxy_cfg(proxy_host=""), "代理主机"),
            (_proxy_cfg(proxy_port=0), "1-65535"),
            (_proxy_cfg(proxy_port=70000), "1-65535"),
            (_proxy_cfg(proxy_type="socks5", proxy_password="p"), "用户名"),
        ]
        for raw, expected in cases:
            p = mysql_proxy.proxy_config_from_dict(raw)
            err = mysql_proxy.proxy_config_error(p)
            self.assertIsNotNone(err, raw)
            self.assertIn(expected, err)

    def test_proxy_config_from_row_maps_to_normalized(self):
        row = {"proxy_type": "socks5", "proxy_host": "10.0.0.9",
               "proxy_port": "1080", "proxy_user": "pu", "proxy_password": "pp"}
        cfg = mysql_proxy.proxy_config_from_row(row)
        self.assertEqual(cfg["enabled"], True)
        self.assertEqual(cfg["type"], "socks5")
        self.assertEqual(cfg["host"], "10.0.0.9")
        self.assertEqual(cfg["port"], 1080)
        self.assertEqual(cfg["user"], "pu")
        self.assertEqual(cfg["password"], "pp")



class TestHttpProxyTunnel(unittest.TestCase):
    def test_connect_success_basic_auth_and_no_lost_bytes(self):
        captured = {}

        def handler(conn):
            data = _recv_until(conn, b"\r\n\r\n")
            captured["request"] = data.decode("latin-1")
            # 200 头与隧道首包一起发出：验证逐字节读头不会吞掉后续数据
            conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\nHELLO")

        with _OneShotListener(handler) as srv:
            cfg = _proxy_cfg(proxy_port=srv.port, proxy_user="u", proxy_password="p")
            sock = mysql_proxy.open_proxy_tunnel("mysql.internal", 3306, cfg, timeout=2)
            try:
                self.assertEqual(sock.recv(5), b"HELLO")
            finally:
                sock.close()
        self.assertIn("CONNECT mysql.internal:3306 HTTP/1.1", captured["request"])
        self.assertIn("Proxy-Authorization: Basic dTpw", captured["request"])

    def test_http_407_raises_proxy_error(self):
        def handler(conn):
            _recv_until(conn, b"\r\n\r\n")
            conn.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n")

        with _OneShotListener(handler) as srv:
            with self.assertRaises(mysql_proxy.ProxyError) as cm:
                mysql_proxy.open_proxy_tunnel("mysql.internal", 3306,
                                              _proxy_cfg(proxy_port=srv.port), timeout=2)
        self.assertIn("407", str(cm.exception))
        self.assertIn("认证失败", str(cm.exception))

    def test_connection_refused_is_friendly(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.close()
        with self.assertRaises(mysql_proxy.ProxyError) as cm:
            mysql_proxy.open_proxy_tunnel("mysql.internal", 3306,
                                          _proxy_cfg(proxy_port=port), timeout=1)
        self.assertTrue("连接代理" in str(cm.exception), str(cm.exception))


class TestSocks5Tunnel(unittest.TestCase):
    def test_socks5_userpass_success_domain_target(self):
        captured = {}

        def handler(conn):
            greeting = _recv_exact(conn, 4)  # ver + nmethods + 2 methods
            captured["greeting"] = greeting
            conn.sendall(b"\x05\x02")
            auth = _read_socks5_auth(conn)
            captured["auth"] = auth
            conn.sendall(b"\x01\x00")
            req = _recv_exact(conn, 4)
            atyp = req[3]
            if atyp == 3:
                ln = _recv_exact(conn, 1)[0]
                host = _recv_exact(conn, ln)
            elif atyp == 1:
                host = _recv_exact(conn, 4)
            else:
                host = _recv_exact(conn, 16)
            port = struct.unpack(">H", _recv_exact(conn, 2))[0]
            captured["target"] = (atyp, host, port)
            conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x1f\x90OK")

        with _OneShotListener(handler) as srv:
            cfg = _proxy_cfg(proxy_type="socks5", proxy_port=srv.port,
                             proxy_user="user", proxy_password="pass")
            sock = mysql_proxy.open_proxy_tunnel("mysql.internal", 3306, cfg, timeout=2)
            try:
                self.assertEqual(sock.recv(2), b"OK")
            finally:
                sock.close()
        self.assertEqual(captured["target"], (3, b"mysql.internal", 3306))
        self.assertEqual(captured["auth"][0], 1)
        self.assertIn(b"user", captured["auth"])
        self.assertIn(b"pass", captured["auth"])

    def test_socks5_ipv4_target_encoding(self):
        seen = {}

        def handler(conn):
            _recv_exact(conn, 3)
            conn.sendall(b"\x05\x00")
            head = _recv_exact(conn, 4)
            seen["atyp"] = head[3]
            seen["addr"] = _recv_exact(conn, 4)
            _recv_exact(conn, 2)
            conn.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")

        with _OneShotListener(handler) as srv:
            cfg = _proxy_cfg(proxy_type="socks5", proxy_port=srv.port)
            sock = mysql_proxy.open_proxy_tunnel("10.0.0.5", 3307, cfg, timeout=2)
            sock.close()
        self.assertEqual(seen["atyp"], 1)
        self.assertEqual(seen["addr"], b"\x0a\x00\x00\x05")

    def test_socks5_auth_failure(self):
        def handler(conn):
            _recv_exact(conn, 4)
            conn.sendall(b"\x05\x02")
            _read_socks5_auth(conn)
            conn.sendall(b"\x01\x01")

        with _OneShotListener(handler) as srv:
            cfg = _proxy_cfg(proxy_type="socks5", proxy_port=srv.port,
                             proxy_user="user", proxy_password="bad")
            with self.assertRaises(mysql_proxy.ProxyError) as cm:
                mysql_proxy.open_proxy_tunnel("mysql.internal", 3306, cfg, timeout=2)
        self.assertIn("认证失败", str(cm.exception))

    def test_socks5_connect_refused_reply(self):
        def handler(conn):
            _recv_exact(conn, 3)
            conn.sendall(b"\x05\x00")
            head = _recv_exact(conn, 4)
            if head[3] == 3:
                _recv_exact(conn, _recv_exact(conn, 1)[0])
            _recv_exact(conn, 2)
            conn.sendall(b"\x05\x05\x00\x01\x00\x00\x00\x00\x00\x00")

        with _OneShotListener(handler) as srv:
            cfg = _proxy_cfg(proxy_type="socks5", proxy_port=srv.port)
            with self.assertRaises(mysql_proxy.ProxyError) as cm:
                mysql_proxy.open_proxy_tunnel("mysql.internal", 3306, cfg, timeout=2)
        self.assertIn("拒绝连接", str(cm.exception))

    def test_socks5_requires_credentials_when_proxy_answers_0xff(self):
        def handler(conn):
            _recv_exact(conn, 3)
            conn.sendall(b"\x05\xff")

        with _OneShotListener(handler) as srv:
            cfg = _proxy_cfg(proxy_type="socks5", proxy_port=srv.port)
            with self.assertRaises(mysql_proxy.ProxyError) as cm:
                mysql_proxy.open_proxy_tunnel("mysql.internal", 3306, cfg, timeout=2)
        self.assertIn("要求用户名/密码认证", str(cm.exception))


class TestTestProxyHelper(unittest.TestCase):
    def test_test_proxy_success_and_failure_messages(self):
        def ok_handler(conn):
            _recv_until(conn, b"\r\n\r\n")
            conn.sendall(b"HTTP/1.1 200 OK\r\n\r\n")

        with _OneShotListener(ok_handler) as srv:
            ok, msg = mysql_proxy.test_proxy(_proxy_cfg(proxy_port=srv.port, proxy_type="http"),
                                             "mysql.internal", 3306, timeout=2)
        self.assertTrue(ok, msg)
        self.assertIn("代理可用", msg)

        def bad_handler(conn):
            _recv_until(conn, b"\r\n\r\n")
            conn.sendall(b"HTTP/1.1 503 Service Unavailable\r\n\r\n")

        with _OneShotListener(bad_handler) as srv:
            ok, msg = mysql_proxy.test_proxy(_proxy_cfg(proxy_port=srv.port),
                                             "mysql.internal", 3306, timeout=2)
        self.assertFalse(ok)
        self.assertIn("错误:", msg)
        self.assertIn("503", msg)

    def test_probe_proxy_service_tcp_and_socks5_handshake(self):
        def http_handler(conn):
            conn.recv(1)
            # 无目标探测只验证 TCP 可连，代理侧不强制收请求
        with _OneShotListener(http_handler) as srv:
            ok, msg = mysql_proxy.probe_proxy_service(
                _proxy_cfg(proxy_port=srv.port, proxy_type="http"), timeout=2)
        self.assertTrue(ok, msg)
        self.assertIn("代理服务可连接", msg)

        def socks_handler(conn):
            greeting = _recv_exact(conn, 3)
            assert greeting == b"\x05\x01\x00"
            conn.sendall(b"\x05\x00")

        with _OneShotListener(socks_handler) as srv:
            ok, msg = mysql_proxy.probe_proxy_service(
                _proxy_cfg(proxy_port=srv.port, proxy_type="socks5"), timeout=2)
        self.assertTrue(ok, msg)
        self.assertIn("代理服务可用", msg)



class TestQueryExecutorProxyIntegration(unittest.TestCase):
    def setUp(self):
        clear_pools()

    def tearDown(self):
        clear_pools()

    def test_proxy_signature_participates_in_pool_keys(self):
        base = {"host": "h", "port": 3306, "user": "u", "password": "p", "database": "d"}
        a = query_executor._pool_key(base, None)
        b = query_executor._pool_key(dict(base, **_proxy_cfg(proxy_host="127.0.0.1",
                                                             proxy_port=8080)), None)
        c = query_executor._pool_key(dict(base, **_proxy_cfg(proxy_host="127.0.0.1",
                                                             proxy_port=8081)), None)
        self.assertNotEqual(a, b)
        self.assertNotEqual(b, c)

    @patch("mysql_proxy.connect_with_proxy")
    @patch("mysql.connector.connect")
    def test_new_raw_connection_uses_proxy_when_enabled(self, mock_connect, mock_proxy):
        pool = {"host": "h", "port": 3306, "user": "u", "password": "p", "database": "d",
                **_proxy_cfg()}
        sentinel = MagicMock()
        mock_proxy.return_value = sentinel
        raw = query_executor._new_raw_connection(pool)
        self.assertIs(raw, sentinel)
        mock_proxy.assert_called_once()
        mock_connect.assert_not_called()

    @patch("mysql_proxy.connect_with_proxy")
    @patch("mysql.connector.connect")
    def test_new_raw_connection_keeps_direct_path_when_disabled(self, mock_connect, mock_proxy):
        pool = {"host": "h", "port": 3306, "user": "u", "password": "p", "database": "d"}
        mock_connect.return_value = MagicMock()
        query_executor._new_raw_connection(pool)
        mock_connect.assert_called_once()
        mock_proxy.assert_not_called()

    @patch("mysql_proxy.connect_with_proxy")
    @patch("mysql.connector.connect")
    def test_create_mysql_connection_proxy_pool_reuse(self, mock_connect, mock_proxy):
        raw = MagicMock()
        raw.ping.return_value = None  # mysql-connector ping 成功返回 None
        mock_proxy.return_value = raw
        pool = {"host": "h", "port": 3306, "user": "u", "password": "p", "database": "d",
                **_proxy_cfg()}
        c1 = create_mysql_connection(pool)
        c1.close()
        c2 = create_mysql_connection(pool)
        c2.close()
        self.assertEqual(mock_proxy.call_count, 1)

    def test_connect_with_proxy_uses_proxied_socket(self):
        def handler(conn):
            _recv_until(conn, b"\r\n\r\n")
            conn.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n")

        with _OneShotListener(handler) as srv:
            cfg = _proxy_cfg(proxy_port=srv.port)
            with self.assertRaises(mysql_proxy.ProxyError) as cm:
                mysql_proxy.connect_with_proxy({
                    "host": "mysql.internal", "port": 3306,
                    "user": "u", "password": "p", "database": "d",
                    "connection_timeout": 2,
                }, cfg)
        self.assertIn("407", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
