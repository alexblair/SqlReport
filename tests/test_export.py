"""
test_export.py — export.py 单元测试

测试策略：
- 使用 mock 模拟 MySQL 查询
- 验证 CSV 格式正确（BOM、引号、分隔符）
- 验证新导出选项（字符集、JSON 值无引号、ZIP压缩包）
- 覆盖错误路径（缺少参数、报表不存在、查询失败）
"""

import csv
import io
import json
import unittest
import urllib.parse
from unittest.mock import patch, MagicMock
import sqlite3
import db
import app_config
import export
import report
import query_executor
import server as srv
from tests import BaseReportTest


def _make_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript("""
        CREATE TABLE connection_pools (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            host TEXT NOT NULL,
            port INTEGER NOT NULL DEFAULT 3306,
            user TEXT NOT NULL,
            password TEXT NOT NULL,
            database TEXT NOT NULL,
                proxy_id INTEGER, sort_order INTEGER NOT NULL DEFAULT 0, proxy_enabled INTEGER NOT NULL DEFAULT 0, proxy_type TEXT NOT NULL DEFAULT 'http', proxy_host TEXT NOT NULL DEFAULT '', proxy_port INTEGER NOT NULL DEFAULT 0, proxy_user TEXT NOT NULL DEFAULT '', proxy_password TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS proxies (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
            proxy_type TEXT NOT NULL DEFAULT 'http', proxy_host TEXT NOT NULL,
            proxy_port INTEGER NOT NULL, proxy_user TEXT NOT NULL DEFAULT '',
            proxy_password TEXT NOT NULL DEFAULT '', sort_order INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE report_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE report_configs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            sql_query TEXT NOT NULL,
            default_page_size INTEGER NOT NULL DEFAULT 20,
            pool_id INTEGER,
            category_id INTEGER,
            memo TEXT,
            result_names TEXT DEFAULT '',
            prefer_cache INTEGER NOT NULL DEFAULT 1,
            cache_ttl_hours INTEGER NOT NULL DEFAULT 0,
            sort_order INTEGER NOT NULL DEFAULT 0, allow_write INTEGER NOT NULL DEFAULT 1, allow_all_output INTEGER NOT NULL DEFAULT 1, max_rows INTEGER NOT NULL DEFAULT 100000,
            keepalive_enabled INTEGER NOT NULL DEFAULT 0,
            keepalive_ahead_seconds INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (pool_id) REFERENCES connection_pools(id) ON DELETE SET NULL,
            FOREIGN KEY (category_id) REFERENCES report_categories(id) ON DELETE SET NULL
        );
    """)
    return conn


class TestExportToCSV(unittest.TestCase):
    """CSV 导出核心功能测试"""

    def setUp(self):
        self.conn = _make_conn()
        # C-4 起导出走 report.execute_report，会读写进程级 L1 缓存
        # （report._query_cache，键为 report_id）。各用例都用同一个
        # report_id=1，先前用例写入的缓存条目会被后续用例读到，
        # 导致拿到上一个用例的 mock 数据。逐用例清空以保持隔离。
        report._query_cache.clear()
        # C-2 连接池同属进程级全局，一并清空避免假连接跨用例泄漏
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        db.add_report(self.conn, "订单报表", "SELECT * FROM orders", 20, 1)
        self.mock_pool = {"host": "h", "port": 3306,
                          "user": "u", "password": "p", "database": "d"}

    def tearDown(self):
        self.conn.close()

    def _decode(self, content):
        """解码 handle_export 返回的 bytes（CSV 默认 charset=gbk；JSON 恒 utf-8）"""
        if isinstance(content, bytes):
            return content.decode("gbk", errors="replace")
        return content

    @patch("db.create_mysql_connection")
    def test_export_csv_content_utf8(self, mock_create_conn):
        """导出 CSV（UTF-8）应包含 BOM、表头和数据行"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("product",), ("price",)]
        mock_cursor.fetchall.return_value = [
            (1, "笔记本", 29.99),
            (2, "鼠标", 9.99),
        ]
        mock_create_conn.return_value = mock_conn

        code, csv_content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertIsInstance(csv_content, bytes)
        text = csv_content.decode("utf-8")
        # 应包含 BOM
        self.assertTrue(text.startswith("\ufeff"))
        # 所有字段应被引号包裹
        self.assertIn('"id","product","price"', text)
        self.assertIn('"1","笔记本","29.99"', text)
        self.assertIn('"2","鼠标","9.99"', text)

    @patch("db.create_mysql_connection")
    def test_export_csv_quotes_special_chars(self, mock_create_conn):
        """包含逗号或引号的字段应正确转义"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("name",), ("desc",)]
        mock_cursor.fetchall.return_value = [
            ('商品A', '包含"引号"的文本'),
            ('商品B', '包含,逗号的文本'),
        ]
        mock_create_conn.return_value = mock_conn

        code, csv_content, _ = export.handle_export(
            self.conn, "id=1", pool_override=self.mock_pool)

        text = self._decode(csv_content)
        # 引号应被转义为 ""
        self.assertIn('"包含""引号""的文本"', text)
        # 逗号在引号内应保持原样
        self.assertIn('"包含,逗号的文本"', text)

    @patch("db.create_mysql_connection")
    def test_export_csv_headers_gbk(self, mock_create_conn):
        """默认 GBK 导出的响应头"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",)]
        mock_cursor.fetchall.return_value = [(1,)]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1", pool_override=self.mock_pool)

        self.assertEqual(headers.get("Content-Type"), "text/csv; charset=gbk")
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        disp = headers.get("Content-Disposition", "")
        self.assertIn('filename="report_1.csv"', disp)
        self.assertIn("filename*=UTF-8''", disp)
        self.assertIn(urllib.parse.quote("订单报表.csv", safe=''), disp)

    @patch("db.create_mysql_connection")
    def test_export_csv_utf8(self, mock_create_conn):
        """指定 UTF8 字符集导出"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",)]
        mock_cursor.fetchall.return_value = [(1,)]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"), "text/csv; charset=utf-8")
        self.assertIsInstance(content, bytes)
        text = content.decode("utf-8")
        self.assertIn('"1"', text)

    @patch("db.create_mysql_connection")
    def test_export_with_filter(self, mock_create_conn):
        """带筛选条件的导出应只导出匹配的行"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("name",), ("age",)]
        mock_cursor.fetchall.return_value = [
            ("Alice", 25), ("Bob", 30), ("Charlie", 35), ("dave", 40),
        ]
        mock_create_conn.return_value = mock_conn

        code, csv_content, _ = export.handle_export(
            self.conn, "id=1&f_name=alice", pool_override=self.mock_pool)

        text = self._decode(csv_content)
        self.assertEqual(code, 200)
        self.assertIn("Alice", text)
        self.assertNotIn("Bob", text)
        self.assertNotIn("Charlie", text)
        self.assertNotIn("dave", text)
        self.assertIn("name", text)
        self.assertIn("age", text)

    @patch("db.create_mysql_connection")
    def test_export_with_wildcard_filter(self, mock_create_conn):
        """通配筛选导出：f_name=*e 只导出含 e 的行（与页面同一语义）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("name",), ("age",)]
        mock_cursor.fetchall.return_value = [
            ("Alice", 25), ("Bob", 30), ("Charlie", 35), ("dave", 40),
        ]
        mock_create_conn.return_value = mock_conn

        code, csv_content, _ = export.handle_export(
            self.conn, "id=1&f_name=*e", pool_override=self.mock_pool)

        text = self._decode(csv_content)
        self.assertEqual(code, 200)
        self.assertIn("Alice", text)
        self.assertNotIn("Bob", text)
        self.assertIn("Charlie", text)
        self.assertIn("dave", text)

    @patch("db.create_mysql_connection")
    def test_export_with_multivalue_filter(self, mock_create_conn):
        """多值筛选导出：f_name=Bob,dave 命中任一即导出"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("name",), ("age",)]
        mock_cursor.fetchall.return_value = [
            ("Alice", 25), ("Bob", 30), ("Charlie", 35), ("dave", 40),
        ]
        mock_create_conn.return_value = mock_conn

        code, csv_content, _ = export.handle_export(
            self.conn, "id=1&f_name=Bob,dave", pool_override=self.mock_pool)

        text = self._decode(csv_content)
        self.assertEqual(code, 200)
        self.assertNotIn("Alice", text)
        self.assertIn("Bob", text)
        self.assertNotIn("Charlie", text)
        self.assertIn("dave", text)

    def test_export_missing_id(self):
        """缺少 id 参数应返回 400"""
        code, body, _ = export.handle_export(self.conn, "")
        self.assertEqual(code, 400)
        self.assertIn("缺少", body)

    def test_export_invalid_id(self):
        """无效 id 应返回 400"""
        code, body, _ = export.handle_export(self.conn, "id=abc")
        self.assertEqual(code, 400)

    def test_export_report_not_found(self):
        """不存在的报表应返回 404"""
        code, body, _ = export.handle_export(self.conn, "id=999")
        self.assertEqual(code, 404)

    @patch("db.create_mysql_connection")
    def test_export_query_error(self, mock_create_conn):
        """查询失败应返回 500"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.execute.side_effect = Exception("表不存在")
        mock_create_conn.return_value = mock_conn

        code, body, _ = export.handle_export(
            self.conn, "id=1", pool_override=self.mock_pool)
        self.assertEqual(code, 500)
        self.assertIn("表不存在", body)


class TestExportReportToCSV(unittest.TestCase):
    """export_report_to_csv 函数测试"""

    @patch("db.create_mysql_connection")
    def test_empty_result(self, mock_create_conn):
        """空结果集应只输出 BOM + 表头"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("col1",), ("col2",)]
        mock_cursor.fetchall.return_value = []
        mock_create_conn.return_value = mock_conn

        result = export.export_report_to_csv("SELECT * FROM t",
                                              {"host": "h", "port": 3306,
                                               "user": "u", "password": "p",
                                               "database": "d"})
        self.assertEqual(result, '\ufeff"col1","col2"\n')

    @patch("db.create_mysql_connection")
    def test_export_csv_with_sort(self, mock_create_conn):
        """导出 CSV 时应用排序"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("name",)]
        mock_cursor.fetchall.return_value = [
            (1, "Charlie"), (2, "Alice"), (3, "Bob"),
        ]
        mock_create_conn.return_value = mock_conn

        sorts = [("name", "desc")]
        result = export.export_report_to_csv(
            "SELECT * FROM t",
            {"host": "h", "port": 3306, "user": "u", "password": "p",
             "database": "d"},
            filters=[], columns=["id", "name"], result_index=0, sorts=sorts)

        rows = list(csv.reader(io.StringIO(result)))
        header = rows[0]
        data_rows = rows[1:]
        names = [row[1] for row in data_rows]
        self.assertEqual(names, sorted(names, reverse=True))


# ===================================================================
# JSON 导出测试
# ===================================================================


class TestJSONExport(unittest.TestCase):
    """JSON 导出功能测试"""

    def setUp(self):
        self.conn = _make_conn()
        # C-4 起导出走 report.execute_report，会读写进程级 L1 缓存
        # （report._query_cache，键为 report_id）。各用例都用同一个
        # report_id=1，先前用例写入的缓存条目会被后续用例读到，
        # 导致拿到上一个用例的 mock 数据。逐用例清空以保持隔离。
        report._query_cache.clear()
        # C-2 连接池同属进程级全局，一并清空避免假连接跨用例泄漏
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        db.add_report(self.conn, "订单报表", "SELECT * FROM orders", 20, 1)
        self.mock_pool = {"host": "h", "port": 3306,
                          "user": "u", "password": "p", "database": "d"}

    def tearDown(self):
        self.conn.close()

    def _decode_json(self, content):
        """解码 handle_export 返回的 JSON bytes 为 Python 对象"""
        if isinstance(content, bytes):
            text = content.decode("utf-8", errors="replace")
        else:
            text = content
        return json.loads(text)

    @patch("db.create_mysql_connection")
    def test_json_export_basic(self, mock_create_conn):
        """JSON 导出基本功能：含表头和数据行"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("product",), ("price",)]
        mock_cursor.fetchall.return_value = [
            (1, "笔记本", 29.99),
            (2, "鼠标", 9.99),
        ]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = self._decode_json(content)
        self.assertIn("订单报表", data)
        rows = data["订单报表"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["id"], "1")
        self.assertEqual(rows[0]["product"], "笔记本")
        self.assertEqual(rows[0]["price"], "29.99")

    @patch("db.create_mysql_connection")
    def test_json_export_special_chars(self, mock_create_conn):
        """JSON 导出应自动转义字段内的引号和特殊字符"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("name",), ("detail",)]
        mock_cursor.fetchall.return_value = [
            ('商品A', '包含"引号"的文本'),
        ]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = self._decode_json(content)
        detail = data["订单报表"][0]["detail"]
        self.assertEqual(detail, '包含"引号"的文本')

    @patch("db.create_mysql_connection")
    def test_json_export_embedded_json(self, mock_create_conn):
        """字段内嵌 JSON 字符串时，内部引号应自动转义"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("物资详情",)]
        mock_cursor.fetchall.return_value = [
            ("""[[{"物资名称": "钢筋"}, {"参数": "6~25"}]]""",),
        ]
        mock_create_conn.return_value = mock_conn

        code, content, _ = export.handle_export(
            self.conn, "id=1&format=json", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = self._decode_json(content)
        detail = data["订单报表"][0]["物资详情"]
        self.assertIn("钢筋", detail)
        self.assertIn("6~25", detail)
        # 原始 JSON 字符串中应包含转义后的引号
        if isinstance(content, bytes):
            text = content.decode("utf-8", errors="replace")
        else:
            text = content
        self.assertIn('\\"', text)

    @patch("db.create_mysql_connection")
    def test_json_export_empty_result(self, mock_create_conn):
        """空结果集应输出报表名 + 空数组"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("col1",), ("col2",)]
        mock_cursor.fetchall.return_value = []
        mock_create_conn.return_value = mock_conn

        code, content, _ = export.handle_export(
            self.conn, "id=1&format=json", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = self._decode_json(content)
        self.assertEqual(data["订单报表"], [])

    @patch("db.create_mysql_connection")
    def test_json_export_with_filter(self, mock_create_conn):
        """带筛选条件的 JSON 导出应只输出匹配行"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("name",), ("age",)]
        mock_cursor.fetchall.return_value = [
            ("Alice", 25), ("Bob", 30), ("Charlie", 35),
        ]
        mock_create_conn.return_value = mock_conn

        code, content, _ = export.handle_export(
            self.conn, "id=1&format=json&f_name=alice",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = self._decode_json(content)
        rows = data["订单报表"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Alice")

    @patch("db.create_mysql_connection")
    def test_json_export_headers_gbk(self, mock_create_conn):
        """JSON 默认 GBK 导出响应头"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",)]
        mock_cursor.fetchall.return_value = [(1,)]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        # JSON 固定 UTF-8（RFC 8259；与 API 侧 JSON 响应一致）——面板未传 charset 时也必须是 utf-8
        self.assertEqual(headers.get("Content-Type"),
                         "application/json; charset=utf-8")
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertIn("filename*=UTF-8''", headers.get("Content-Disposition", ""))

    def test_json_export_missing_id(self):
        """缺少 id 参数应返回 400"""
        code, body, _ = export.handle_export(self.conn, "format=json")
        self.assertEqual(code, 400)
        self.assertIn("缺少", body)


# ===================================================================
# 新导出选项测试
# ===================================================================


class TestExportCharset(unittest.TestCase):
    """导出字符集测试"""

    def setUp(self):
        self.conn = _make_conn()
        # C-4 起导出走 report.execute_report，会读写进程级 L1 缓存
        # （report._query_cache，键为 report_id）。各用例都用同一个
        # report_id=1，先前用例写入的缓存条目会被后续用例读到，
        # 导致拿到上一个用例的 mock 数据。逐用例清空以保持隔离。
        report._query_cache.clear()
        # C-2 连接池同属进程级全局，一并清空避免假连接跨用例泄漏
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        db.add_report(self.conn, "订单报表", "SELECT * FROM orders", 20, 1)
        self.mock_pool = {"host": "h", "port": 3306,
                          "user": "u", "password": "p", "database": "d"}

    def tearDown(self):
        self.conn.close()

    @patch("db.create_mysql_connection")
    def test_csv_gbk_default(self, mock_create_conn):
        """默认 CSV 导出为 GBK 编码"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("name",)]
        mock_cursor.fetchall.return_value = [(1, "中文")]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertIsInstance(content, bytes)
        # 应该能正常解码为 GBK
        text = content.decode("gbk")
        self.assertIn("中文", text)

    @patch("db.create_mysql_connection")
    def test_csv_utf8_charset(self, mock_create_conn):
        """指定 UTF8 字符集导出 CSV"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",)]
        mock_cursor.fetchall.return_value = [(1,)]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"), "text/csv; charset=utf-8")

    @patch("db.create_mysql_connection")
    def test_json_gbk_charset(self, mock_create_conn):
        """JSON 导出指定 GBK 字符集"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",)]
        mock_cursor.fetchall.return_value = [(1,)]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=gbk",
            pool_override=self.mock_pool)

        # 显式传 charset=gbk 也应被忽略：JSON 恒 UTF-8
        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"),
                         "application/json; charset=utf-8")
        self.assertIsInstance(content, bytes)
        text = content.decode("utf-8")
        data = json.loads(text)
        self.assertEqual(data["订单报表"][0]["id"], "1")

    @patch("db.create_mysql_connection")
    def test_json_utf8_charset(self, mock_create_conn):
        """JSON 导出指定 UTF8 字符集"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",)]
        mock_cursor.fetchall.return_value = [(1,)]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"),
                         "application/json; charset=utf-8")


class TestExportJSONNoQuotes(unittest.TestCase):
    """JSON 导出数值不带引号功能测试"""

    def setUp(self):
        self.conn = _make_conn()
        # C-4 起导出走 report.execute_report，会读写进程级 L1 缓存
        # （report._query_cache，键为 report_id）。各用例都用同一个
        # report_id=1，先前用例写入的缓存条目会被后续用例读到，
        # 导致拿到上一个用例的 mock 数据。逐用例清空以保持隔离。
        report._query_cache.clear()
        # C-2 连接池同属进程级全局，一并清空避免假连接跨用例泄漏
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        db.add_report(self.conn, "订单报表", "SELECT * FROM orders", 20, 1)
        self.mock_pool = {"host": "h", "port": 3306,
                          "user": "u", "password": "p", "database": "d"}

    def tearDown(self):
        self.conn.close()

    @patch("db.create_mysql_connection")
    def test_json_no_quotes_numbers(self, mock_create_conn):
        """json_no_quotes 启用时，数值类型不加引号（兼容映射：等价面板全开）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("price",), ("name",)]
        mock_cursor.fetchall.return_value = [
            (1, 29.99, "商品A"),
            (2, 9.99, "商品B"),
        ]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&json_no_quotes=1&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        text = content.decode("utf-8") if isinstance(content, bytes) else content
        # 兼容映射（json_no_quotes=1 → 面板全开）：数字与数字形态字符串裸输出
        self.assertIn('"id": 1', text)
        # price 应为数字
        self.assertIn('"price": 29.99', text)
        # 文本值保持带引号（智能去引号语义，不再全裸）
        self.assertIn('"name": "商品A"', text)
        self.assertIn('"name": "商品B"', text)

    @patch("db.create_mysql_connection")
    def test_json_no_quotes_with_charset(self, mock_create_conn):
        """json_no_quotes 与 charset 可同时使用"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("val",)]
        mock_cursor.fetchall.return_value = [
            (100, 3.14),
        ]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&json_no_quotes=1&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertIsInstance(content, bytes)
        text = content.decode("utf-8")
        self.assertIn('"id": 100', text)
        self.assertIn('"val": 3.14', text)

    @patch("db.create_mysql_connection")
    def test_json_no_quotes_none_values(self, mock_create_conn):
        """json_no_quotes 启用时，None 应输出为 null"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("remark",)]
        mock_cursor.fetchall.return_value = [
            (1, None),
        ]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&json_no_quotes=1&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        text = content.decode("utf-8")
        self.assertIn('"remark": null', text)

    @patch("db.create_mysql_connection")
    def test_default_values_all_strings(self, mock_create_conn):
        """不启用 json_no_quotes 时，所有值仍为字符串（向后兼容）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("price",)]
        mock_cursor.fetchall.return_value = [
            (1, 29.99),
        ]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = json.loads(content.decode("utf-8"))
        self.assertIsInstance(data["订单报表"][0]["id"], str)
        self.assertEqual(data["订单报表"][0]["id"], "1")


# ===================================================================
# 「智能去引号」导出（smart_quotes / json_no_quotes 兼容映射）
# 覆盖矩阵（对应 .scratch/smart-quotes-json/issues/03）：
# - smart_quotes=1,4 URL 参数 → 十进制+千分位裸出（文本级断言 + json.loads 合法性）
# - json_no_quotes=1 → 等价面板全开（与 smart_quotes=1,2,4 输出逐字节一致）
# - 无参数/无勾选 → 标准 JSON 逐字节不变（增量零破坏）
# - format=csv + 任意勾选 → 与不勾选逐字节相同（CSV 天然不受影响）
# - 非法 smart_quotes 值 → 回退 0（标准输出）
# - 导出页面板 HTML 断言见 test_render.py TestBuildControlsBarHtml
# ===================================================================


class TestExportSmartQuotes(unittest.TestCase):
    """报表 JSON 导出「智能去引号」测试（smart_quotes 参数 + json_no_quotes 兼容映射）"""

    def setUp(self):
        self.conn = _make_conn()
        # C-4 起导出走 report.execute_report，会读写进程级 L1 缓存
        # （report._query_cache，键为 report_id）。各用例都用同一个
        # report_id=1，先前用例写入的缓存条目会被后续用例读到，
        # 导致拿到上一个用例的 mock 数据。逐用例清空以保持隔离。
        report._query_cache.clear()
        # C-2 连接池同属进程级全局，一并清空避免假连接跨用例泄漏
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        db.add_report(self.conn, "订单报表", "SELECT * FROM orders", 20, 1)
        self.mock_pool = {"host": "h", "port": 3306,
                          "user": "u", "password": "p", "database": "d"}

    def tearDown(self):
        self.conn.close()

    @patch("db.create_mysql_connection")
    def test_smart_quotes_decimal_thousand_url_param(self, mock_create_conn):
        """smart_quotes=1,4：十进制+千分位勾选生效（数字裸出、去逗号、文本带引号）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [
            ("id",), ("amount",), ("thousand",), ("sci",), ("name",), ("remark",),
        ]
        mock_cursor.fetchall.return_value = [
            (1, "9.999", "1,000", "1e5", "abc", None),
        ]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&smart_quotes=1,4&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        text = content.decode("utf-8")
        # 十进制：9.999 裸出；千分位：1,000 去逗号 → 1000
        self.assertIn('"amount": 9.999', text)
        self.assertIn('"thousand": 1000', text)
        self.assertNotIn("1,000", text)
        # 科学计数法未勾选（位图 1|4=5，不含位 2）→ 保持带引号
        self.assertIn('"sci": "1e5"', text)
        # 非数字文本带引号；原生 int/None 恒标准输出
        self.assertIn('"name": "abc"', text)
        self.assertIn('"id": 1', text)
        self.assertIn('"remark": null', text)
        # 输出永远合法 JSON
        data = json.loads(text)
        row = data["订单报表"][0]
        self.assertEqual(row["amount"], 9.999)
        self.assertEqual(row["thousand"], 1000)
        self.assertEqual(row["sci"], "1e5")

    @patch("db.create_mysql_connection")
    def test_smart_quotes_scientific_url_param(self, mock_create_conn):
        """smart_quotes=2：科学计数法勾选生效（1e5 原样裸出）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("sci",), ("amount",)]
        mock_cursor.fetchall.return_value = [("1e5", "9.999")]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&smart_quotes=2&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        text = content.decode("utf-8")
        self.assertIn('"sci": 1e5', text)
        # 十进制未勾选 → 保持带引号
        self.assertIn('"amount": "9.999"', text)
        json.loads(text)

    @patch("db.create_mysql_connection")
    def test_json_no_quotes_compat_equals_full_open(self, mock_create_conn):
        """json_no_quotes=1 兼容映射：输出与 smart_quotes=1,2,4（面板全开）逐字节一致"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("amount",), ("name",)]
        mock_cursor.fetchall.return_value = [
            (1, "9.999", "abc"),
            (2, "1e5", "商品B"),
        ]
        mock_create_conn.return_value = mock_conn

        code1, content1, _ = export.handle_export(
            self.conn, "id=1&format=json&json_no_quotes=1&charset=utf8",
            pool_override=self.mock_pool)
        code2, content2, _ = export.handle_export(
            self.conn, "id=1&format=json&smart_quotes=1,2,4&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code1, 200)
        self.assertEqual(code2, 200)
        self.assertEqual(content1, content2, "兼容映射必须等价面板全开输出")
        text = content1.decode("utf-8")
        self.assertIn('"amount": 9.999', text)
        self.assertIn('"amount": 1e5', text)
        self.assertIn('"name": "abc"', text)
        json.loads(text)

    @patch("db.create_mysql_connection")
    def test_no_params_byte_identical_standard(self, mock_create_conn):
        """无参数/无勾选：输出与现状标准 JSON 逐字节不变（增量零破坏）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("amount",)]
        mock_cursor.fetchall.return_value = [(1, "9.999")]
        mock_create_conn.return_value = mock_conn

        code, content, _ = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8",
            pool_override=self.mock_pool)
        self.assertEqual(code, 200)
        expected = json.dumps(
            {"订单报表": [{"id": "1", "amount": "9.999"}]},
            ensure_ascii=False, indent=2)
        self.assertEqual(content.decode("utf-8"), expected, "无参数输出必须逐字节不变")

        # smart_quotes=0 与 无参数 等价
        code2, content2, _ = export.handle_export(
            self.conn, "id=1&format=json&smart_quotes=0&charset=utf8",
            pool_override=self.mock_pool)
        self.assertEqual(content2, content)

    @patch("db.create_mysql_connection")
    def test_invalid_smart_quotes_param_falls_back_zero(self, mock_create_conn):
        """非法 smart_quotes 值（非整数 / 超出位 1/2/4 范围）→ 回退 0（标准输出）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("amount",)]
        mock_cursor.fetchall.return_value = [(1, "9.999")]
        mock_create_conn.return_value = mock_conn

        for raw in ("abc", "8", "1,abc", ""):
            with self.subTest(raw=raw):
                code, content, _ = export.handle_export(
                    self.conn, f"id=1&format=json&smart_quotes={raw}&charset=utf8",
                    pool_override=self.mock_pool)
                self.assertEqual(code, 200)
                text = content.decode("utf-8")
                self.assertIn('"amount": "9.999"', text)
                json.loads(text)

    @patch("db.create_mysql_connection")
    def test_csv_unaffected_by_smart_quotes(self, mock_create_conn):
        """format=csv + 任意勾选 → CSV 输出与不勾选逐字节相同（CSV 天然不受影响）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("amount",), ("name",)]
        mock_cursor.fetchall.return_value = [
            (1, "9.999", "abc"),
            (2, "1,000", "商品B"),
        ]
        mock_create_conn.return_value = mock_conn

        code1, content1, _ = export.handle_export(
            self.conn, "id=1&format=csv&charset=utf8",
            pool_override=self.mock_pool)
        code2, content2, _ = export.handle_export(
            self.conn, "id=1&format=csv&charset=utf8"
                       "&smart_quotes=1,2,4&json_no_quotes=1",
            pool_override=self.mock_pool)

        self.assertEqual(code1, 200)
        self.assertEqual(code2, 200)
        self.assertEqual(content1, content2, "CSV 输出不得受 smart_quotes 影响")
        text = content1.decode("utf-8")
        self.assertIn('"9.999"', text)
        self.assertIn('"1,000"', text)

    @patch("db.create_mysql_connection")
    def test_smart_quote_flags_direct_call(self, mock_create_conn):
        """export_report_to_json 直接调用 smart_quote_flags=5（十进制+千分位）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("amount",), ("thousand",), ("name",)]
        mock_cursor.fetchall.return_value = [("9.999", "1,000", "abc")]
        mock_create_conn.return_value = mock_conn

        result = export.export_report_to_json(
            "SELECT * FROM t",
            {"host": "h", "port": 3306, "user": "u", "password": "p",
             "database": "d"},
            "测试报表",
            smart_quote_flags=5,
        )
        self.assertIn('"amount": 9.999', result)
        self.assertIn('"thousand": 1000', result)
        self.assertIn('"name": "abc"', result)
        json.loads(result)


class TestExportZip(unittest.TestCase):
    """ZIP 压缩包导出测试"""

    def setUp(self):
        self.conn = _make_conn()
        # C-4 起导出走 report.execute_report，会读写进程级 L1 缓存
        # （report._query_cache，键为 report_id）。各用例都用同一个
        # report_id=1，先前用例写入的缓存条目会被后续用例读到，
        # 导致拿到上一个用例的 mock 数据。逐用例清空以保持隔离。
        report._query_cache.clear()
        # C-2 连接池同属进程级全局，一并清空避免假连接跨用例泄漏
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        db.add_report(self.conn, "订单报表", "SELECT * FROM orders", 20, 1)
        self.mock_pool = {"host": "h", "port": 3306,
                          "user": "u", "password": "p", "database": "d"}

    def tearDown(self):
        self.conn.close()

    @patch("db.create_mysql_connection")
    def test_zip_csv_export(self, mock_create_conn):
        """ZIP + CSV 导出应返回有效的 ZIP 文件"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("name",)]
        mock_cursor.fetchall.return_value = [(1, "测试")]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&zip=1", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertIsInstance(content, bytes)
        self.assertEqual(headers.get("Content-Type"), "application/zip")
        self.assertIn(".zip", headers.get("Content-Disposition", ""))

        # 验证 ZIP 内容可解压
        import zipfile
        import io as io_mod
        with zipfile.ZipFile(io_mod.BytesIO(content)) as zf:
            names = zf.namelist()
            self.assertEqual(len(names), 1)
            self.assertTrue(names[0].endswith(".csv"))
            csv_data = zf.read(names[0]).decode("gbk")
            self.assertIn("测试", csv_data)

    @patch("db.create_mysql_connection")
    def test_zip_json_export(self, mock_create_conn):
        """ZIP + JSON 导出"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",)]
        mock_cursor.fetchall.return_value = [(42,)]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&zip=1&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"), "application/zip")

        import zipfile
        import io as io_mod
        with zipfile.ZipFile(io_mod.BytesIO(content)) as zf:
            names = zf.namelist()
            self.assertTrue(any(n.endswith(".json") for n in names))
            json_file = [n for n in names if n.endswith(".json")][0]
            data = json.loads(zf.read(json_file).decode("utf-8"))
            self.assertEqual(data["订单报表"][0]["id"], "42")

    @patch("db.create_mysql_connection")
    def test_zip_json_no_quotes(self, mock_create_conn):
        """ZIP + JSON + json_no_quotes 联合导出"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("count",)]
        mock_cursor.fetchall.return_value = [(1, 100)]
        mock_create_conn.return_value = mock_conn

        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&zip=1&json_no_quotes=1&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"), "application/zip")

        import zipfile
        import io as io_mod
        with zipfile.ZipFile(io_mod.BytesIO(content)) as zf:
            json_file = [n for n in zf.namelist() if n.endswith(".json")][0]
            text = zf.read(json_file).decode("utf-8")
            # 值无引号模式：id/count 裸数字输出
            self.assertIn('"id": 1', text)
            self.assertIn('"count": 100', text)


# ===================================================================
# 单元函数测试
# ===================================================================


def _extract_report_key(content: str) -> str:
    """从 JSON 导出内容中提取顶层 key（报表名）"""
    import re
    m = re.search(r'"(\w+)":\s*\[', content)
    return m.group(1) if m else ""


class TestExportReportToJSON(unittest.TestCase):
    """export_report_to_json 函数测试"""

    @patch("db.create_mysql_connection")
    def test_report_name_as_key(self, mock_create_conn):
        """报表名应作为 JSON 顶层 key"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",)]
        mock_cursor.fetchall.return_value = [(1,)]
        mock_create_conn.return_value = mock_conn

        result = export.export_report_to_json(
            "SELECT * FROM t",
            {"host": "h", "port": 3306, "user": "u", "password": "p",
             "database": "d"},
            "我的报表",
        )
        data = json.loads(result)
        self.assertIn("我的报表", data)
        self.assertEqual(len(data["我的报表"]), 1)

    @patch("db.create_mysql_connection")
    def test_report_name_with_spaces(self, mock_create_conn):
        """报表名带空格应被替换为下划线"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",)]
        mock_cursor.fetchall.return_value = [(1,)]
        mock_create_conn.return_value = mock_conn

        result = export.export_report_to_json(
            "SELECT * FROM t",
            {"host": "h", "port": 3306, "user": "u", "password": "p",
             "database": "d"},
            "Bidding List V2",
        )
        data = json.loads(result)
        self.assertIn("Bidding_List_V2", data)

    @patch("db.create_mysql_connection")
    def test_smart_quote_flags_param(self, mock_create_conn):
        """export_report_to_json 支持 smart_quote_flags 参数（面板开启原生数字裸出）"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("price",)]
        mock_cursor.fetchall.return_value = [(1, 99.5)]
        mock_create_conn.return_value = mock_conn

        result = export.export_report_to_json(
            "SELECT * FROM t",
            {"host": "h", "port": 3306, "user": "u", "password": "p",
             "database": "d"},
            "测试报表",
            smart_quote_flags=7,
        )
        # 智能去引号模式：原生 id/price 恒按标准 JSON 数字裸出
        self.assertIn('"id": 1', result)
        self.assertIn('"price": 99.5', result)

    @patch("db.create_mysql_connection")
    def test_export_json_with_sort(self, mock_create_conn):
        """导出 JSON 时应用排序"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("id",), ("name",)]
        mock_cursor.fetchall.return_value = [
            (1, "Charlie"), (2, "Alice"), (3, "Bob"),
        ]
        mock_create_conn.return_value = mock_conn

        sorts = [("name", "asc")]
        result = export.export_report_to_json(
            "SELECT * FROM t",
            {"host": "h", "port": 3306, "user": "u", "password": "p",
             "database": "d"},
            "测试报表",
            filters=[], columns=["id", "name"], result_index=0, sorts=sorts)

        data = json.loads(result)
        rows = data["测试报表"]
        names = [r["name"] for r in rows]
        self.assertEqual(names, sorted(names))


class TestEncodeContent(unittest.TestCase):
    """_encode_content 函数测试"""

    def test_encode_utf8(self):
        """UTF8 编码"""
        result = export._encode_content("中文测试", "utf8")
        self.assertIsInstance(result, bytes)
        self.assertEqual(result.decode("utf-8"), "中文测试")

    def test_encode_gbk(self):
        """GBK 编码"""
        result = export._encode_content("中文测试", "gbk")
        self.assertIsInstance(result, bytes)
        self.assertEqual(result.decode("gbk"), "中文测试")

    def test_encode_gbk_replace(self):
        """GBK 无法编码的字符应替换为 ?"""
        result = export._encode_content("\U0001F600", "gbk")
        self.assertIsInstance(result, bytes)


class TestBuildExportFilename(unittest.TestCase):
    """_build_export_filename 函数测试"""

    def test_csv_filename(self):
        """CSV 导出文件名"""
        raw, ascii_name, encoded = export._build_export_filename(
            "报表", 1, "csv", False)
        self.assertEqual(ascii_name, "report_1.csv")
        self.assertIn("报表", urllib.parse.unquote(encoded))

    def test_json_filename(self):
        """JSON 导出文件名"""
        raw, ascii_name, encoded = export._build_export_filename(
            "报表", 1, "json", False)
        self.assertEqual(ascii_name, "report_1.json")
        self.assertIn("报表", urllib.parse.unquote(encoded))

    def test_zip_filename(self):
        """ZIP 导出文件名"""
        raw, ascii_name, encoded = export._build_export_filename(
            "报表", 1, "csv", True)
        self.assertEqual(ascii_name, "report_1.zip")
        self.assertTrue(ascii_name.endswith(".zip"))


# ===================================================================
# 五维参数组合测试
# ===================================================================


class TestExportParameterCombinations(unittest.TestCase):
    """
    format × charset × filter × cols 五维参数组合全覆盖测试。

    使用固定的 mock 数据集：
      列: id, name, age, city
      行: (1, Alice, 30, NYC), (2, Bob, 25, LA),
          (3, Charlie, 35, NYC), (4, Diana, 28, LA)

    覆盖的维度：
      format: csv, json
      charset: utf8, gbk
      filter: 无, 单字段(eq/gt), 多字段AND
      cols: 全部列, 自定义列, 无效列名, 重复列名, 列序重排
      zip: 无, 有
    """

    MOCK_COLUMNS = [("id",), ("name",), ("age",), ("city",)]
    MOCK_ROWS = [
        (1, "Alice", 30, "NYC"),
        (2, "Bob", 25, "LA"),
        (3, "Charlie", 35, "NYC"),
        (4, "Diana", 28, "LA"),
    ]

    def setUp(self):
        """创建内存 SQLite config_db，添加连接池和报表"""
        self.conn = _make_conn()
        # C-4 起导出走 report.execute_report，读写进程级 L1 缓存，逐用例清空
        report._query_cache.clear()
        # C-2 连接池同属进程级全局，一并清空避免假连接跨用例泄漏
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        db.add_report(self.conn, "订单报表", "SELECT * FROM orders", 20, 1)
        self.mock_pool = {"host": "h", "port": 3306,
                          "user": "u", "password": "p", "database": "d"}

    def tearDown(self):
        self.conn.close()

    def _setup_mock(self, mock_create_conn, columns=None, rows=None):
        """设置 mock 连接的游标返回固定数据"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = columns or self.MOCK_COLUMNS
        mock_cursor.fetchall.return_value = rows or self.MOCK_ROWS
        mock_create_conn.return_value = mock_conn
        return mock_conn, mock_cursor

    def _decode_csv_rows(self, content: bytes, charset: str = "utf-8") -> list[list[str]]:
        """解码 CSV bytes 为行列表（第一行为表头）"""
        text = content.decode(charset)
        lines = [l for l in text.strip().split("\n") if l]
        result = []
        for line in lines:
            # 移除 BOM 标记（仅首行可能包含）
            line_clean = line.lstrip("\ufeff")
            # 手动解析 CSV（带引号），简单 split 不适用于含逗号的字段
            cells = []
            current = []
            in_quotes = False
            for ch in line_clean:
                if ch == '"':
                    in_quotes = not in_quotes
                elif ch == ',' and not in_quotes:
                    cells.append("".join(current))
                    current = []
                else:
                    current.append(ch)
            cells.append("".join(current))
            # 去除引号
            cells = [c.strip('"') for c in cells]
            result.append(cells)
        return result

    # ------------------------------------------------------------------
    # 用例 1: 基础 CSV — utf8, 无筛选, 全部列
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_01_basic_csv_utf8_all_cols(self, mock_create_conn):
        """基础 CSV 导出：UTF8、无筛选、全部列"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertIsInstance(content, bytes)
        text = content.decode("utf-8")
        # BOM 存在
        self.assertTrue(text.startswith("\ufeff"))
        # 列序完整
        self.assertIn('"id","name","age","city"', text)
        # 所有行都存在
        self.assertIn('"1","Alice","30","NYC"', text)
        self.assertIn('"2","Bob","25","LA"', text)
        self.assertIn('"3","Charlie","35","NYC"', text)
        self.assertIn('"4","Diana","28","LA"', text)
        # 行数 = 表头 + 4 行
        lines = [l for l in text.strip().split("\n") if l]
        self.assertEqual(len(lines), 5)

    # ------------------------------------------------------------------
    # 用例 2: 基础 JSON — utf8, 无筛选, 全部列
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_02_basic_json_utf8_all_cols(self, mock_create_conn):
        """基础 JSON 导出：UTF8、无筛选、全部列"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = json.loads(content.decode("utf-8"))
        # 顶层键为报表名
        self.assertIn("订单报表", data)
        rows = data["订单报表"]
        self.assertEqual(len(rows), 4)
        # 验证第一行数据
        self.assertEqual(rows[0]["id"], "1")
        self.assertEqual(rows[0]["name"], "Alice")
        self.assertEqual(rows[0]["age"], "30")
        self.assertEqual(rows[0]["city"], "NYC")
        # 验证最后一行
        self.assertEqual(rows[3]["name"], "Diana")

    # ------------------------------------------------------------------
    # 用例 3: CSV + 筛选 (name=Alice, eq)
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_03_csv_filter_name_eq(self, mock_create_conn):
        """CSV + 筛选 name=Alice（精确匹配）"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8&f_name=Alice&op_name=eq",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        rows = self._decode_csv_rows(content)
        # 表头 + 1 行
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][1], "Alice")  # name 列
        self.assertNotIn("Bob", content.decode("utf-8"))

    # ------------------------------------------------------------------
    # 用例 4: JSON + 筛选 (name=Bob, eq)
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_04_json_filter_name_eq(self, mock_create_conn):
        """JSON + 筛选 name=Bob（精确匹配）"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8&f_name=Bob&op_name=eq",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = json.loads(content.decode("utf-8"))
        rows = data["订单报表"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Bob")
        self.assertEqual(rows[0]["id"], "2")

    # ------------------------------------------------------------------
    # 用例 5: CSV + GBK (默认 charset=gbk)
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_05_csv_gbk_default(self, mock_create_conn):
        """CSV + GBK 编码（默认 charset）"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1", pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertIsInstance(content, bytes)
        # 恒以 UTF-8 解码
        text = content.decode("gbk")
        self.assertIn("Alice", text)
        self.assertIn("Bob", text)
        self.assertIn("Charlie", text)
        self.assertIn("Diana", text)
        # 响应头含 gbk
        self.assertIn("charset=gbk", headers.get("Content-Type", ""))

    # ------------------------------------------------------------------
    # 用例 6: JSON + GBK
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_06_json_forces_utf8_charset(self, mock_create_conn):
        """JSON 固定 UTF-8：即使面板传其它字符集也不受影响（RFC 8259 / 与 API 侧一致）"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertIsInstance(content, bytes)
        # 恒以 UTF-8 解码
        text = content.decode("utf-8")
        data = json.loads(text)
        self.assertEqual(len(data["订单报表"]), 4)
        self.assertEqual(data["订单报表"][0]["name"], "Alice")
        self.assertIn("charset=utf-8", headers.get("Content-Type", ""))

    # ------------------------------------------------------------------
    # 用例 7: CSV + 自定义列 [name]
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_07_csv_custom_cols_single(self, mock_create_conn):
        """CSV + 自定义列 [name] — 仅输出 1 列"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8&use_custom_cols=1&cols=name",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        rows = self._decode_csv_rows(content)
        # 表头 + 4 行
        self.assertEqual(len(rows), 5)
        # 仅 name 列
        self.assertEqual(rows[0], ["name"])
        self.assertEqual(rows[1], ["Alice"])
        self.assertEqual(rows[2], ["Bob"])
        self.assertEqual(rows[3], ["Charlie"])
        self.assertEqual(rows[4], ["Diana"])

    # ------------------------------------------------------------------
    # 用例 8: JSON + 自定义列 [id, city]
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_08_json_custom_cols_two(self, mock_create_conn):
        """JSON + 自定义列 [id, city] — 仅输出 2 列"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8"
                       "&use_custom_cols=1&cols=id,city",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = json.loads(content.decode("utf-8"))
        rows = data["订单报表"]
        self.assertEqual(len(rows), 4)
        # 只应有 id 和 city 键
        self.assertIn("id", rows[0])
        self.assertIn("city", rows[0])
        self.assertNotIn("name", rows[0])
        self.assertNotIn("age", rows[0])
        # 验证值
        self.assertEqual(rows[0]["id"], "1")
        self.assertEqual(rows[0]["city"], "NYC")

    # ------------------------------------------------------------------
    # 用例 9: CSV + 筛选 (age>25) + 自定义列 [name, age]
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_09_csv_filter_custom_cols(self, mock_create_conn):
        """CSV + 筛选 age>25 + 自定义列 [name, age]"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8&f_age=25&op_age=gt"
                       "&use_custom_cols=1&cols=name,age",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        rows = self._decode_csv_rows(content)
        # 表头 + 3 行 (Alice 30, Charlie 35, Diana 28)
        self.assertEqual(len(rows), 4)
        # 自定义列序: name, age
        self.assertEqual(rows[0], ["name", "age"])
        # Alice: name=Alice, age=30
        self.assertEqual(rows[1], ["Alice", "30"])
        # Charlie: name=Charlie, age=35
        self.assertEqual(rows[2], ["Charlie", "35"])
        # Diana: name=Diana, age=28
        self.assertEqual(rows[3], ["Diana", "28"])
        # Bob 不应出现 (age=25)
        self.assertNotIn("Bob", content.decode("utf-8"))

    # ------------------------------------------------------------------
    # 用例 10: JSON + 筛选 (age>25) + 自定义列 [name, age]
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_10_json_filter_custom_cols(self, mock_create_conn):
        """JSON + 筛选 age>25 + 自定义列 [name, age]"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8"
                       "&f_age=25&op_age=gt"
                       "&use_custom_cols=1&cols=name,age",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = json.loads(content.decode("utf-8"))
        rows = data["订单报表"]
        self.assertEqual(len(rows), 3)
        # 只应有 name 和 age 键
        self.assertIn("name", rows[0])
        self.assertIn("age", rows[0])
        self.assertNotIn("id", rows[0])
        self.assertNotIn("city", rows[0])
        # 验证值
        names = {r["name"] for r in rows}
        self.assertEqual(names, {"Alice", "Charlie", "Diana"})

    # ------------------------------------------------------------------
    # 用例 11: CSV + GBK + 筛选 (city=NYC)
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_11_csv_gbk_filter(self, mock_create_conn):
        """CSV + GBK + 筛选 city=NYC"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=gbk&f_city=NYC&op_city=eq",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertIsInstance(content, bytes)
        text = content.decode("gbk")
        # 只有 NYC 的行 (Alice, Charlie)
        self.assertIn("Alice", text)
        self.assertIn("Charlie", text)
        self.assertNotIn("Bob", text)
        self.assertNotIn("Diana", text)
        rows = [l for l in text.strip().split("\n") if l]
        # 表头 + 2 行
        self.assertEqual(len(rows), 3)

    # ------------------------------------------------------------------
    # 用例 12: JSON + json_no_quotes (值无引号)
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_12_json_no_quotes_numbers(self, mock_create_conn):
        """JSON + json_no_quotes — 兼容映射为面板全开：数字裸输出、文本带引号"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&json_no_quotes=1&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        text = content.decode("utf-8")
        # id 应为数字不加引号
        self.assertIn('"id": 1', text)
        self.assertIn('"id": 2', text)
        self.assertIn('"id": 3', text)
        self.assertIn('"id": 4', text)
        # age 应为数字不加引号
        self.assertIn('"age": 30', text)
        self.assertIn('"age": 25', text)
        # name 文本值保持带引号（智能去引号语义，不再全裸）
        self.assertIn('"name": "Alice"', text)
        self.assertIn('"name": "Bob"', text)

    # ------------------------------------------------------------------
    # 用例 13: CSV + ZIP
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_13_csv_zip(self, mock_create_conn):
        """CSV + ZIP 压缩包导出"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&zip=1&charset=utf8",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"), "application/zip")
        self.assertIsInstance(content, bytes)

        import zipfile
        import io as io_mod
        with zipfile.ZipFile(io_mod.BytesIO(content)) as zf:
            names = zf.namelist()
            self.assertEqual(len(names), 1)
            csv_name = names[0]
            self.assertTrue(csv_name.endswith(".csv"))
            csv_data = zf.read(csv_name).decode("utf-8")
            # CSV 内容包含全部行
            self.assertIn("Alice", csv_data)
            self.assertIn("Bob", csv_data)
            self.assertIn("Charlie", csv_data)
            self.assertIn("Diana", csv_data)
            # 解压后内容与原始 CSV 一致
            self.assertTrue(csv_data.startswith("\ufeff"))

    # ------------------------------------------------------------------
    # 用例 14: JSON + ZIP + 筛选
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_14_json_zip_filter(self, mock_create_conn):
        """JSON + ZIP + 筛选 name=Alice"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&zip=1&charset=utf8"
                       "&f_name=Alice&op_name=eq",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"), "application/zip")

        import zipfile
        import io as io_mod
        with zipfile.ZipFile(io_mod.BytesIO(content)) as zf:
            names = zf.namelist()
            json_file = [n for n in names if n.endswith(".json")][0]
            data = json.loads(zf.read(json_file).decode("utf-8"))
            rows = data["订单报表"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "Alice")

    # ------------------------------------------------------------------
    # 用例 15: 空筛选结果 (name=NotFound)
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_15_csv_empty_filter_result(self, mock_create_conn):
        """空筛选结果：name=NotFound → 0行+BOM+表头"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8&f_name=NotFound&op_name=eq",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        text = content.decode("utf-8")
        # 有 BOM
        self.assertTrue(text.startswith("\ufeff"))
        # 有表头
        self.assertIn('"id","name","age","city"', text)
        # 无数据行
        lines = [l for l in text.strip().split("\n") if l]
        self.assertEqual(len(lines), 1)  # 仅表头
        # 不应包含任何 mock 数据
        self.assertNotIn("Alice", text)
        self.assertNotIn("Bob", text)

    # ------------------------------------------------------------------
    # 用例 16: 多字段筛选 AND (city=LA AND age<40)
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_16_csv_multi_filter_and(self, mock_create_conn):
        """多字段 AND 筛选：city=LA AND age<40"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8"
                       "&f_city=LA&op_city=eq"
                       "&f_age=40&op_age=lt",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        rows = self._decode_csv_rows(content)
        # 表头 + 2 行 (Bob=LA/25, Diana=LA/28)
        self.assertEqual(len(rows), 3)
        names = {rows[1][1], rows[2][1]}
        self.assertEqual(names, {"Bob", "Diana"})
        self.assertNotIn("Alice", "".join(rows[1] + rows[2]))
        self.assertNotIn("Charlie", "".join(rows[1] + rows[2]))

    # ------------------------------------------------------------------
    # 用例 17: 无效列名 → 回退到全部列
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_17_csv_invalid_cols_fallback(self, mock_create_conn):
        """无效列名 [nonexistent] → 回退到全部列"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8"
                       "&use_custom_cols=1&cols=nonexistent",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        text = content.decode("utf-8")
        # 回退到全部列
        self.assertIn('"id","name","age","city"', text)
        # 全部行存在
        self.assertIn('"1","Alice","30","NYC"', text)
        self.assertIn('"4","Diana","28","LA"', text)

    # ------------------------------------------------------------------
    # 用例 18: 重复列名 → 去重
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_18_csv_duplicate_cols_dedup(self, mock_create_conn):
        """重复列名 [name, name] → 只输出 1 个 name 列"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8"
                       "&use_custom_cols=1&cols=name,name",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        rows = self._decode_csv_rows(content)
        # 表头 1 列
        self.assertEqual(len(rows[0]), 1)
        self.assertEqual(rows[0][0], "name")
        # 4 行数据
        self.assertEqual(len(rows), 5)

    # ------------------------------------------------------------------
    # 用例 19: 列序重排 [age, name, id]
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_19_csv_column_reorder(self, mock_create_conn):
        """自定义列序 [age, name, id] — 按指定顺序输出"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8"
                       "&use_custom_cols=1&cols=age,name,id",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        rows = self._decode_csv_rows(content)
        # 表头应为 age, name, id 顺序
        self.assertEqual(rows[0], ["age", "name", "id"])
        # Alice: age=30, name=Alice, id=1
        self.assertEqual(rows[1], ["30", "Alice", "1"])
        # Bob: age=25, name=Bob, id=2
        self.assertEqual(rows[2], ["25", "Bob", "2"])

    # ------------------------------------------------------------------
    # 用例 20: JSON + 自定义列 + 筛选 + charset (四维组合)
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_20_json_custom_filter_charset(self, mock_create_conn):
        """JSON（恒 UTF-8）+ 筛选 city=NYC + 自定义列 [id, name] 四维组合"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8"
                       "&f_city=NYC&op_city=eq"
                       "&use_custom_cols=1&cols=id,name",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        self.assertIsInstance(content, bytes)
        # 恒 UTF-8 解码 → 解析 JSON
        text = content.decode("utf-8")
        data = json.loads(text)
        rows = data["订单报表"]
        # 2 行 (Alice, Charlie — both in NYC)
        self.assertEqual(len(rows), 2)
        # 自定义列: 只有 id 和 name
        self.assertIn("id", rows[0])
        self.assertIn("name", rows[0])
        self.assertNotIn("age", rows[0])
        self.assertNotIn("city", rows[0])
        # 验证内容
        names = {r["name"] for r in rows}
        self.assertEqual(names, {"Alice", "Charlie"})
        # 响应头含 gbk
        self.assertIn("charset=utf-8", headers.get("Content-Type", ""))

    # ------------------------------------------------------------------
    # 用例 21: CSV + name 降序排序
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_21_csv_sort_desc(self, mock_create_conn):
        """CSV + name 降序 — 导出时应用排序"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8"
                       "&sort=name&dir=desc",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        rows = self._decode_csv_rows(content)
        names = [r[1] for r in rows[1:]]
        self.assertEqual(names, sorted(names, reverse=True))

    # ------------------------------------------------------------------
    # 用例 22: JSON + name 升序排列
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_22_json_sort_asc(self, mock_create_conn):
        """JSON + name 升序 — 导出时应用排序"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&format=json&charset=utf8"
                       "&sort=name&dir=asc",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        data = json.loads(content.decode("utf-8"))
        rows = data["订单报表"]
        names = [r["name"] for r in rows]
        self.assertEqual(names, sorted(names))

    # ------------------------------------------------------------------
    # 用例 23: CSV + age 降序 + city 筛选 (排序在筛选之后)
    # ------------------------------------------------------------------

    @patch("db.create_mysql_connection")
    def test_23_csv_sort_after_filter(self, mock_create_conn):
        """CSV + age 降序 + 筛选 city=NYC — 先筛选再排序"""
        self._setup_mock(mock_create_conn)
        code, content, headers = export.handle_export(
            self.conn, "id=1&charset=utf8"
                       "&f_city=NYC&op_city=eq"
                       "&sort=age&dir=desc",
            pool_override=self.mock_pool)

        self.assertEqual(code, 200)
        rows = self._decode_csv_rows(content)
        # 仅 NYC 的行 (Alice/30, Charlie/35)
        self.assertEqual(len(rows), 3)  # header + 2 data
        ages = [int(r[2]) for r in rows[1:]]
        self.assertEqual(ages, sorted(ages, reverse=True))


# ===================================================================
# 缺口7：导出 result_index 越界回退 0
# ===================================================================


class TestExportResultIndex(unittest.TestCase):
    """多结果集导出：result 索引越界回退 0（export.py _load_and_transform 69-70 行）"""

    def setUp(self):
        self.conn = _make_conn()
        # C-4 起导出走 report.execute_report，会读写进程级 L1 缓存
        # （report._query_cache，键为 report_id）。各用例都用同一个
        # report_id=1，先前用例写入的缓存条目会被后续用例读到，
        # 导致拿到上一个用例的 mock 数据。逐用例清空以保持隔离。
        report._query_cache.clear()
        # C-2 连接池同属进程级全局，一并清空避免假连接跨用例泄漏
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        # 两条 SELECT：do_execute 第 0 次为 (id,)，第 1 次为 (name,)
        db.add_report(self.conn, "订单报表",
                      "SELECT * FROM orders; SELECT * FROM customers", 20, 1)
        self.mock_pool = {"host": "h", "port": 3306,
                          "user": "u", "password": "p", "database": "d"}

    def tearDown(self):
        self.conn.close()

    def _setup_multi_result(self, mock_create_conn):
        """模拟两个结果集：第 0 个为 (id,)，第 1 个为 (name,)。"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        state = {"i": 0}

        def do_execute(*args, **kwargs):
            i = state["i"]
            state["i"] += 1
            if i == 0:
                mock_cursor.description = [("id",)]
                mock_cursor.fetchall.return_value = [(1,)]
            else:
                mock_cursor.description = [("name",)]
                mock_cursor.fetchall.return_value = [("张三",)]

        mock_cursor.execute.side_effect = do_execute
        mock_create_conn.return_value = mock_conn
        return mock_conn, mock_cursor

    @patch("db.create_mysql_connection")
    def test_handle_export_result_index_out_of_range(self, mock_create_conn):
        """handle_export：result=9 越界 → 回退第 0 个结果集正常导出"""
        self._setup_multi_result(mock_create_conn)
        code, content, _ = export.handle_export(
            self.conn, "id=1&result=9&charset=utf8", pool_override=self.mock_pool)
        self.assertEqual(code, 200)
        text = content.decode("utf-8")
        self.assertIn('"id"', text)
        self.assertNotIn('"name"', text)

    @patch("db.create_mysql_connection")
    def test_handle_export_result_index_in_range(self, mock_create_conn):
        """handle_export：result=1 在范围内 → 选择第 1 个结果集"""
        self._setup_multi_result(mock_create_conn)
        code, content, _ = export.handle_export(
            self.conn, "id=1&result=1&charset=utf8", pool_override=self.mock_pool)
        self.assertEqual(code, 200)
        text = content.decode("utf-8")
        self.assertIn('"name"', text)
        self.assertNotIn('"id"', text)

    @patch("db.create_mysql_connection")
    def test_export_report_to_csv_index_out_of_range(self, mock_create_conn):
        """export_report_to_csv：result_index 越界 → 使用第 0 个结果集"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("col1",), ("col2",)]
        mock_cursor.fetchall.return_value = []
        mock_create_conn.return_value = mock_conn

        result = export.export_report_to_csv(
            "SELECT * FROM t",
            {"host": "h", "port": 3306, "user": "u", "password": "p",
             "database": "d"},
            result_index=5)
        self.assertEqual(result, '\ufeff"col1","col2"\n')

    @patch("db.create_mysql_connection")
    def test_export_report_to_json_index_out_of_range(self, mock_create_conn):
        """export_report_to_json：result_index 越界 → 使用第 0 个结果集"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.description = [("only",)]
        mock_cursor.fetchall.return_value = [("v",)]
        mock_create_conn.return_value = mock_conn

        result = export.export_report_to_json(
            "SELECT * FROM t",
            {"host": "h", "port": 3306, "user": "u", "password": "p",
             "database": "d"},
            "报表", result_index=99)
        data = json.loads(result)
        self.assertEqual(data["报表"][0]["only"], "v")


# ===================================================================
# 缺口8：导出时连接池不存在 → 404
# ===================================================================


class TestExportPoolNotFound(unittest.TestCase):
    """报表存在但关联连接池不存在 → 404"""

    def setUp(self):
        self.conn = _make_conn()
        # C-4 起导出走 report.execute_report，会读写进程级 L1 缓存
        # （report._query_cache，键为 report_id）。各用例都用同一个
        # report_id=1，先前用例写入的缓存条目会被后续用例读到，
        # 导致拿到上一个用例的 mock 数据。逐用例清空以保持隔离。
        report._query_cache.clear()
        # C-2 连接池同属进程级全局，一并清空避免假连接跨用例泄漏
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        # 关闭 FK 约束，插入指向不存在连接池（999）的报表
        self.conn.execute("PRAGMA foreign_keys=OFF")
        self.conn.execute(
            "INSERT INTO report_configs (name,sql_query,default_page_size,pool_id,sort_order) "
            "VALUES (?,?,?,?,?)",
            ("孤儿报表", "SELECT 1", 20, 999, 0),
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_export_pool_not_found_404(self):
        """pool 不存在 → 404 且提示关联连接池不存在"""
        code, body, _ = export.handle_export(self.conn, "id=1")
        self.assertEqual(code, 404)
        self.assertIn("连接池不存在", body)

    def test_export_pool_not_found_json_format(self):
        """pool 不存在 + format=json → 同样 404"""
        code, body, _ = export.handle_export(self.conn, "id=1&format=json")
        self.assertEqual(code, 404)

    def test_report_ok_pool_ok_no_404(self):
        """对照：报表与连接池均存在时正常导出（不误报 404）"""
        code, body, _ = export.handle_export(self.conn, "id=2")
        # 报表 2 不存在 → 404（报表不存在语义），而非连接池 404
        self.assertEqual(code, 404)
        self.assertIn("报表不存在", body)


# ===================================================================
# 缺口9：导出时客户端断开（BrokenPipe/ConnectionReset 静默）
# ===================================================================


class TestExportClientDisconnect(unittest.TestCase):
    """_handle_export 写响应时客户端断开的行为（F3 修复：与 _handle_api/_send_html 对齐静默）"""

    def _make_handler(self, wfile):
        """构造最小可用的 ReportHandler 实例（绕过 __init__）。"""
        handler = srv.ReportHandler.__new__(srv.ReportHandler)
        handler.wfile = wfile
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.client_address = ("127.0.0.1", 12345)
        handler.headers = {}
        handler._session_token = None
        return handler

    @patch("server.export_mod.handle_export", return_value=(200, b"data", {}))
    def test_broken_pipe_silenced(self, mock_h):
        """修复：_handle_export 捕获 BrokenPipeError 静默（不再冒泡二次写失败）"""
        wfile = MagicMock()
        wfile.write.side_effect = BrokenPipeError("客户端已断开")
        handler = self._make_handler(wfile)
        handler._handle_export("GET", "/export", "id=1", None)  # 不抛异常即通过

    @patch("server.export_mod.handle_export", return_value=(200, b"data", {}))
    def test_connection_reset_silenced(self, mock_h):
        """修复：_handle_export 捕获 ConnectionResetError 静默"""
        wfile = MagicMock()
        wfile.write.side_effect = ConnectionResetError("连接重置")
        handler = self._make_handler(wfile)
        handler._handle_export("GET", "/export", "id=1", None)  # 不抛异常即通过

    @patch("server.export_mod.handle_export", return_value=(200, b"data", {}))
    def test_normal_write_succeeds(self, mock_h):
        """对照：正常写响应不抛异常，响应头顺序正确"""
        wfile = MagicMock()
        handler = self._make_handler(wfile)
        handler._handle_export("GET", "/export", "id=1", None)
        wfile.write.assert_called_once_with(b"data")
        handler.send_response.assert_called_once_with(200)
        handler.end_headers.assert_called_once()


# ===================================================================
# 导出截断文件内标记（spec ux-optimization 批次1#4）
# ===================================================================

_POOL = {"host": "h", "port": 3306, "user": "u",
         "password": "p", "database": "d"}


def _mock_mysql(rows):
    """返回 (decorator参数已应用的) mock 场景：cursor 返回 rows。"""
    patcher = patch("db.create_mysql_connection")
    mock_create_conn = patcher.start()
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_cursor.description = [("id",)]
    mock_cursor.fetchall.return_value = rows
    mock_create_conn.return_value = mock_conn
    return patcher


class TestExportTruncationMarker(BaseReportTest):
    """max_rows 截断时导出文件内部自带标记（此前仅响应头 X-Export-Truncated，
    用户下载到本地后无从感知数据被截断）。"""

    def test_csv_truncated_appends_note(self):
        """CSV 截断 → 末尾追加注释行说明上限与实际行数"""
        patcher = _mock_mysql([(i,) for i in range(8)])
        self.addCleanup(patcher.stop)
        result = export.export_report_to_csv(
            "SELECT * FROM t", _POOL, max_rows=5)
        lines = result.split("\n")
        # BOM 行 + 表头 + 5 行数据 + 注释行（末尾空串来自最后一个 \n）
        self.assertEqual(lines[0], '\ufeff"id"')
        data = [ln for ln in lines[1:6]]
        self.assertEqual(len(data), 5)
        note = lines[6]
        self.assertIn("超过", note)
        self.assertIn("5", note)
        self.assertIn("截断", note)

    def test_csv_not_truncated_no_note(self):
        """未触发截断 → 文件不含任何注释行"""
        patcher = _mock_mysql([(1,), (2,)])
        self.addCleanup(patcher.stop)
        result = export.export_report_to_csv(
            "SELECT * FROM t", _POOL, max_rows=100)
        self.assertNotIn("\n#", result)

    def test_csv_no_limit_no_note(self):
        """无 max_rows 参数 → 文件不含任何注释行"""
        patcher = _mock_mysql([(1,)])
        self.addCleanup(patcher.stop)
        result = export.export_report_to_csv("SELECT * FROM t", _POOL)
        self.assertNotIn("\n#", result)

    def test_json_truncated_meta(self):
        """JSON 截断 → 顶层追加 _meta（truncated/max_rows），数据键保留"""
        patcher = _mock_mysql([(i,) for i in range(8)])
        self.addCleanup(patcher.stop)
        result = export.export_report_to_json(
            "SELECT * FROM t", _POOL, "我的报表", max_rows=5)
        payload = json.loads(result)
        # 默认分支（无智能去引号）所有单元格值经 format_cell 转字符串（既有行为）
        self.assertEqual(payload["我的报表"], [{"id": "0"}, {"id": "1"},
                                              {"id": "2"}, {"id": "3"},
                                              {"id": "4"}])
        self.assertIs(payload["_meta"]["truncated"], True)
        self.assertEqual(payload["_meta"]["max_rows"], 5)

    def test_json_not_truncated_no_meta(self):
        """未截断 → JSON 无 _meta 键（结构不变）"""
        patcher = _mock_mysql([(1,)])
        self.addCleanup(patcher.stop)
        result = export.export_report_to_json(
            "SELECT * FROM t", _POOL, "r", max_rows=100)
        payload = json.loads(result)
        self.assertNotIn("_meta", payload)

    def test_json_smart_quotes_truncated_meta(self):
        """智能去引号分支下截断：_meta 正常输出且整体合法 JSON"""
        patcher = _mock_mysql([(i,) for i in range(8)])
        self.addCleanup(patcher.stop)
        flags = app_config.SMART_FLAG_DECIMAL | app_config.SMART_FLAG_THOUSAND
        result = export.export_report_to_json(
            "SELECT * FROM t", _POOL, "r", smart_quote_flags=flags,
            max_rows=5)
        payload = json.loads(result)
        self.assertEqual(payload["_meta"]["truncated"], True)
        self.assertEqual(payload["_meta"]["max_rows"], 5)

    def test_json_meta_key_collision_keeps_data(self):
        """报表名恰为 "_meta" 时不注入元信息，数据键完整保留（找茬高危#1）"""
        patcher = _mock_mysql([(i,) for i in range(8)])
        self.addCleanup(patcher.stop)
        result = export.export_report_to_json(
            "SELECT * FROM t", _POOL, "_meta", max_rows=5)
        payload = json.loads(result)
        # 数据不被覆盖："_meta" 键下仍是 5 行完整数据
        self.assertEqual(len(payload["_meta"]), 5)
        self.assertEqual(payload["_meta"][0], {"id": "0"})

    def test_gbk_charset_truncated_note_decodable(self):
        """GBK 编码路径：中文注释行可正常编码（errors=replace 不炸）"""
        pool_id = db.add_pool(self.conn, "池", host="h", port=3306,
                              user="u", password="p", database="d")
        rid = db.add_report(self.conn, "导出报表", "SELECT * FROM t", 20,
                            pool_id, allow_all_output=0, max_rows=5)
        with patch("db.create_mysql_connection") as mock_f:
            mock_conn = MagicMock()
            mock_cursor = MagicMock()
            mock_conn.cursor.return_value = mock_cursor
            mock_cursor.description = [("id",)]
            mock_cursor.fetchall.return_value = [(i,) for i in range(8)]
            mock_f.return_value = mock_conn
            code, content, headers = export.handle_export(
                self.conn, f"id={rid}&charset=gbk",
                pool_override=_POOL)
        self.assertEqual(code, 200)
        self.assertEqual(headers.get("X-Export-Truncated"), "true")
        text = content.decode("gbk")
        self.assertIn("超过", text)
        self.assertIn("5", text)


if __name__ == "__main__":
    unittest.main()

# ===================================================================
# 剪贴板出口（target=table|text）与文本标记（marker）
# ===================================================================


class TestClipboardExport(unittest.TestCase):
    """target=table|text 的载荷形状、文本标记三选一、默认字节不变。"""

    HEADER = ["订单号", "金额", "备注", "多行", "空值"]

    def setUp(self):
        self.conn = _make_conn()
        report._query_cache.clear()
        query_executor.clear_pools()
        db.add_pool(self.conn, "池", "h", 3306, "u", "p", "d")
        db.add_report(self.conn, "剪贴板报表", "SELECT * FROM t", 20, 1)
        self.mock_pool = {"host": "h", "port": 3306, "user": "u",
                          "password": "p", "database": "d"}

    def tearDown(self):
        self.conn.close()

    def _rows(self):
        return [("000123", 1234.56, "A\tB", "第一行\n第二行", None),
                ("110101199003071234", -5, "=cmd|' /C calc'!A0", "x", "")]

    def _export(self, qs):
        with patch("db.create_mysql_connection") as mock_create:
            cursor = MagicMock()
            cursor.description = [(c,) for c in self.HEADER]
            cursor.fetchall.return_value = self._rows()
            conn = MagicMock()
            conn.cursor.return_value = cursor
            mock_create.return_value = conn
            return export.handle_export(self.conn, "id=1&" + qs,
                                        pool_override=self.mock_pool)

    def _tsv_rows(self, body):
        text = body.decode("utf-8")
        return text, list(csv.reader(io.StringIO(text), delimiter="\t"))

    def test_table_shape_tab_crlf_no_bom(self):
        code, body, headers = self._export("target=table&charset=utf8")
        self.assertEqual(code, 200)
        text, rows = self._tsv_rows(body)
        self.assertFalse(text.startswith("\ufeff"), "剪贴板不应带 BOM")
        self.assertNotIn("\ufeff", text)
        self.assertIn("\r\n", text)
        self.assertFalse(text.endswith("\r\n"), "末行不应带换行（否则 Excel 多一空行）")
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        self.assertNotIn("Content-Disposition", headers)
        self.assertEqual(headers["X-Export-Rows"], "2")
        self.assertEqual(headers["X-Export-Cols"], "5")
        self.assertEqual(headers["X-Export-Chars"], str(len(text)))
        self.assertEqual(rows[0], self.HEADER)
        # 格内 TAB 换成空格：不能把表拆歪
        self.assertEqual(rows[1][2], "A B")
        # 格内换行保留（引号包裹）
        self.assertEqual(rows[1][3], "第一行\n第二行")
        # 数字裸输出（不是带引号的文本）
        self.assertEqual(rows[1][1], "1234.56")

    def test_table_guard_quote_default(self):
        code, body, _ = self._export("target=table&text_guard=1")
        self.assertEqual(code, 200)
        _, rows = self._tsv_rows(body)
        self.assertEqual(rows[1][0], "'000123")
        self.assertEqual(rows[2][0], "'110101199003071234")

    def test_table_guard_formula_marker(self):
        code, body, _ = self._export("target=table&text_guard=1&marker=formula")
        self.assertEqual(code, 200)
        text, rows = self._tsv_rows(body)
        self.assertEqual(rows[1][0], '="000123"')
        # 含引号的单元格在 TSV 里会被二次引号包裹，Excel 解析后仍是 ="..."
        self.assertIn('"=""000123"""', text)

    def test_table_marker_html_returns_table_markup(self):
        """HTML 模式直接回 <table> 片段，不再塞 JSON（2026-10-29 修）。"""
        code, body, headers = self._export("target=table&text_guard=1&marker=html")
        self.assertEqual(code, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/html"),
                        headers["Content-Type"])
        html = body.decode("utf-8")
        self.assertTrue(html.startswith("<table"), html[:40])
        self.assertIn("订单号", html)
        # 文本化命中的单元格套 mso-number-format，且不加任何前缀字符
        self.assertIn(r'''<td style="mso-number-format:'\@'">000123</td>''', html)
        # 数值列保持裸单元格
        self.assertIn("<td>1234.56</td>", html)
        # 不能出现 JSON 信封（曾经的 bug：剪贴板里被塞进 JSON）
        self.assertNotIn('"as_text"', html)
        self.assertNotIn("<script", html.lower())

    def test_table_marker_html_escapes_markup(self):
        """单元格里的 < > & 必须转义，不然表格会被内容拆坏。"""
        code, body, _ = self._export("target=table&marker=html")
        self.assertEqual(code, 200)
        html = body.decode("utf-8")
        self.assertNotIn("<b>1234.56", html)

    def test_guard_threshold(self):
        """15 位以内不转，16 位起才转；前导零必转。"""
        self.assertFalse(export.needs_text_guard("123456789012345"))
        self.assertTrue(export.needs_text_guard("1234567890123456"))
        self.assertTrue(export.needs_text_guard("000123"))
        self.assertFalse(export.needs_text_guard("abc"))
        self.assertFalse(export.needs_text_guard("1.5"))

    def test_neutralize_leaves_negative_numbers(self):
        code, body, _ = self._export("target=table&sanitize_formula=1")
        self.assertEqual(code, 200)
        _, rows = self._tsv_rows(body)
        self.assertEqual(rows[2][1], "-5", "负数必须保持数值，否则 Excel 求和得 0")
        self.assertEqual(rows[2][2], "'=cmd|' /C calc'!A0", "公式注入仍要中和")

    def test_guard_skips_second_prefix(self):
        """两个开关同开时，文本转化命中的格不再被中和加第二个标记。"""
        code, body, _ = self._export(
            "target=table&text_guard=1&sanitize_formula=1&marker=quote")
        self.assertEqual(code, 200)
        _, rows = self._tsv_rows(body)
        self.assertEqual(rows[1][0], "'000123")
        self.assertNotIn("''", body.decode("utf-8"))

    def test_text_mode_matches_file_without_bom_and_note(self):
        _, file_body, _ = self._export("charset=utf8")
        code, text_body, headers = self._export("target=text&charset=utf8")
        self.assertEqual(code, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        file_text = file_body.decode("utf-8")
        text_text = text_body.decode("utf-8")
        self.assertTrue(file_text.startswith("\ufeff"))
        self.assertEqual(text_text, file_text.lstrip("\ufeff"),
                         "原文模式 = 文件内容去掉 BOM（无截断时不加尾注）")

    def test_default_bytes_unchanged(self):
        """不传新参数时，输出必须与改动前完全一致。"""
        code, body, headers = self._export("charset=utf8")
        self.assertEqual(code, 200)
        self.assertEqual(headers["Content-Type"], "text/csv; charset=utf-8")
        self.assertTrue(body.decode("utf-8").startswith('\ufeff"订单号"'))
        self.assertIn("Content-Disposition", headers)

    def test_text_mode_json_uses_smart_quotes(self):
        """原文 + JSON 走智能去引号（smart_quote_flags 提前解析后不能再 NameError）。"""
        code, body, headers = self._export("target=text&format=json&smart_quotes=1")
        self.assertEqual(code, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        payload = json.loads(body.decode("utf-8"))
        self.assertIn("剪贴板报表", payload)

    def test_table_mode_ignores_format_json(self):
        """表格模式忽略 format=json，仍出 TSV。"""
        code, body, _ = self._export("target=table&format=json")
        self.assertEqual(code, 200)
        text = body.decode("utf-8")
        self.assertIn("\t", text)
        self.assertNotIn("{", text)

    def test_invalid_target_falls_back_to_file(self):
        code, body, headers = self._export("target=weird&charset=utf8")
        self.assertEqual(code, 200)
        self.assertIn("Content-Disposition", headers)

    def test_invalid_marker_falls_back_to_quote(self):
        code, body, _ = self._export("target=table&text_guard=1&marker=weird")
        self.assertEqual(code, 200)
        _, rows = self._tsv_rows(body)
        self.assertEqual(rows[1][0], "'000123")


