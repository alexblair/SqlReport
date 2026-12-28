"""Datetime comparison support in filter / nested filter / validation.

Bug: 筛选或规则计算时，日期+时间字段无法与 datetime 字符串比较，
例如 A>"2021-01-01 0:0:0"（A 值 2025-10-15 18:25:54）应命中。
"""
import datetime
import unittest

from result_transform import (
    filter_rows,
    filter_rows_nested,
    invalid_numeric_filters,
    validate_nested_filter,
)


class TestDatetimeFilterCompare(unittest.TestCase):
    def setUp(self):
        self.columns = ["id", "ts"]
        self.rows = [
            (1, "2025-10-15 18:25:54"),
            (2, "2021-01-01 00:00:00"),
            (3, "2021-01-01 00:00:01"),
            (4, None),
            (5, ""),
            (6, "not-a-date"),
        ]

    def test_gt_datetime_string_non_padded(self):
        # 报告原例：A>"2021-01-01 0:0:0"
        result = filter_rows(self.rows, self.columns, [("ts", "gt", "2021-01-01 0:0:0")])
        self.assertEqual([r[0] for r in result], [1, 3])

    def test_gte_datetime_string(self):
        result = filter_rows(self.rows, self.columns, [("ts", "gte", "2021-01-01 00:00:00")])
        self.assertEqual([r[0] for r in result], [1, 2, 3])

    def test_lt_datetime_string(self):
        result = filter_rows(self.rows, self.columns, [("ts", "lt", "2021-01-01 00:00:01")])
        self.assertEqual([r[0] for r in result], [2])

    def test_lte_datetime_string(self):
        result = filter_rows(self.rows, self.columns, [("ts", "lte", "2021-01-01 00:00:01")])
        self.assertEqual([r[0] for r in result], [2, 3])

    def test_datetime_t_separator(self):
        result = filter_rows(self.rows, self.columns, [("ts", "gt", "2025-10-15T18:25:53")])
        self.assertEqual([r[0] for r in result], [1])

    def test_datetime_cell_as_datetime_object(self):
        rows = [
            (1, datetime.datetime(2025, 10, 15, 18, 25, 54)),
            (2, datetime.datetime(2021, 1, 1, 0, 0, 0)),
        ]
        result = filter_rows(rows, self.columns, [("ts", "gt", "2021-01-01 0:0:0")])
        self.assertEqual([r[0] for r in result], [1])

    def test_datetime_cell_as_date_object(self):
        rows = [
            (1, datetime.date(2025, 10, 15)),
            (2, datetime.date(2021, 1, 1)),
        ]
        result = filter_rows(rows, self.columns, [("ts", "gt", "2021-01-01 0:0:0")])
        self.assertEqual([r[0] for r in result], [1])

    def test_date_string_compared_to_datetime_string(self):
        # 纯日期与日期时间混比：日期按当日 00:00:00
        rows = [(1, "2025-10-15"), (2, "2025-10-14")]
        result = filter_rows(rows, self.columns, [("ts", "gt", "2025-10-14 23:59:59")])
        self.assertEqual([r[0] for r in result], [1])

    def test_aware_and_naive_datetime_do_not_raise(self):
        rows = [(1, "2024-01-01T00:00:00+08:00"),
                (2, "2023-12-31T00:00:00")]
        result = filter_rows(rows, self.columns,
                             [("ts", "gte", "2024-01-01")])
        self.assertEqual([r[0] for r in result], [1])

    def test_quoted_unit_date_add_and_sub(self):
        from result_transform import resolve_expression
        self.assertEqual(
            resolve_expression("date_add(date('2024-01-31'),1,'month')"),
            "2024-02-29")
        self.assertEqual(
            resolve_expression("date_sub(date('2024-03-31'),1,'month')"),
            "2024-02-29")

    def test_year_shift_clamps_leap_day(self):
        from result_transform import resolve_expression
        self.assertEqual(
            resolve_expression("date_add(date('2024-02-29'),1,'year')"),
            "2025-02-28")
        self.assertEqual(
            resolve_expression("date_add('2024-02-29',1,year)"),
            "2025-02-28")

    def test_invalid_numeric_filters_accepts_datetime(self):
        bad = invalid_numeric_filters([("ts", "gt", "2021-01-01 0:0:0")])
        self.assertEqual(bad, [])
        bad = invalid_numeric_filters([("ts", "lt", "2025-10-15 18:25:54")])
        self.assertEqual(bad, [])

    def test_invalid_numeric_filters_still_rejects_garbage(self):
        bad = invalid_numeric_filters([("ts", "gt", "not-a-date")])
        self.assertEqual(len(bad), 1)

    def test_nested_filter_validate_accepts_datetime(self):
        nf = {"op": "and", "conditions": [{"col": "ts", "op": "gt", "value": "2021-01-01 0:0:0"}]}
        v = validate_nested_filter(nf, available_columns=["id", "ts"])
        self.assertTrue(v["valid"], v)

    def test_nested_filter_validate_rejects_bad_datetime(self):
        nf = {"op": "and", "conditions": [{"col": "ts", "op": "gt", "value": "not-a-date"}]}
        v = validate_nested_filter(nf, available_columns=["id", "ts"])
        self.assertFalse(v["valid"])

    def test_non_padded_date_filter_and_validate(self):
        # 规则页卡/嵌套筛选常见手输：2026-1-1
        nf = {"op": "and", "conditions": [{"col": "ts", "op": "gt", "value": "2026-1-1"}]}
        v = validate_nested_filter(nf, available_columns=["id", "ts"])
        self.assertTrue(v["valid"], v)
        rows = [(1, "2026-1-2"), (2, "2026-01-01"), (3, "2026-1-1")]
        result = filter_rows(rows, ["id", "ts"], [("ts", "gt", "2026-1-1")])
        self.assertEqual([r[0] for r in result], [1])

    def test_filter_rows_nested_datetime(self):
        nf = {"op": "and", "conditions": [{"col": "ts", "op": "gt", "value": "2021-01-01 0:0:0"}]}
        result = filter_rows_nested(self.rows, self.columns, nf)
        self.assertEqual([r[0] for r in result], [1, 3])


if __name__ == "__main__":
    unittest.main()
