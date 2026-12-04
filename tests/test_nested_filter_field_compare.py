"""嵌套筛选字段比较 / 表达式比较（规则页卡）测试。"""
import unittest

import result_transform as rt


class TestNestedFilterFieldCompare(unittest.TestCase):
    COLS = ["A", "B", "名称", "备注", "单价", "数量"]

    def test_field_gte(self):
        rows = [(1, 1), (2, 3), (3, 2)]
        nf = {"op": "and", "conditions": [{"col": "A", "op": "gte", "value": "B", "value_type": "field"}]}
        out = rt.filter_rows_nested(rows, ["A", "B"], nf)
        self.assertEqual(out, [(1, 1), (3, 2)])

    def test_field_contains(self):
        rows = [("abc", "b"), ("abc", "z"), ("hello", "ell")]
        nf = {"op": "and", "conditions": [{"col": "A", "op": "contains", "value": "B", "value_type": "field"}]}
        out = rt.filter_rows_nested(rows, ["A", "B"], nf)
        self.assertEqual(out, [("abc", "b"), ("hello", "ell")])

    def test_field_notcontains(self):
        rows = [("abc", "b"), ("abc", "z")]
        nf = {"op": "and", "conditions": [{"col": "A", "op": "notcontains", "value": "B", "value_type": "field"}]}
        out = rt.filter_rows_nested(rows, ["A", "B"], nf)
        self.assertEqual(out, [("abc", "z")])

    def test_field_eq_neq(self):
        rows = [(1, "1"), (2, "3"), ("x", "x")]
        nf = {"op": "and", "conditions": [{"col": "A", "op": "eq", "value": "B", "value_type": "field"}]}
        out = rt.filter_rows_nested(rows, ["A", "B"], nf)
        self.assertEqual(out, [(1, "1"), ("x", "x")])
        nf["conditions"][0]["op"] = "neq"
        out = rt.filter_rows_nested(rows, ["A", "B"], nf)
        self.assertEqual(out, [(2, "3")])

    def test_expr_gt(self):
        rows = [(5, 2), (4, 2), (3, 2)]  # A > B*2
        nf = {"op": "and", "conditions": [{"col": "A", "op": "gt", "value": "B*2", "value_type": "expr"}]}
        out = rt.filter_rows_nested(rows, ["A", "B"], nf)
        self.assertEqual(out, [(5, 2)])

    def test_expr_with_chinese_columns(self):
        rows = [(10, 2, 3), (3, 2, 3)]  # 单价 > 数量*2 -> 10>4 yes, 3>4 no
        nf = {"op": "and", "conditions": [{"col": "单价", "op": "gt", "value": "数量*2", "value_type": "expr"}]}
        out = rt.filter_rows_nested(rows, ["单价", "数量", "其他"], nf)
        self.assertEqual(out, [(10, 2, 3)])

    def test_literal_default_backward_compat(self):
        rows = [(1, 10), (2, 20)]
        nf = {"op": "and", "conditions": [{"col": "A", "op": "gt", "value": "1"}]}  # no value_type
        out = rt.filter_rows_nested(rows, ["A", "B"], nf)
        self.assertEqual(out, [(2, 20)])

    def test_validate_field_ok(self):
        nf = {"op": "and", "conditions": [{"col": "A", "op": "gte", "value": "B", "value_type": "field"}]}
        v = rt.validate_nested_filter(nf, available_columns=["A", "B"])
        self.assertTrue(v["valid"], v)

    def test_validate_field_missing_column(self):
        nf = {"op": "and", "conditions": [{"col": "A", "op": "gte", "value": "C", "value_type": "field"}]}
        v = rt.validate_nested_filter(nf, available_columns=["A", "B"])
        self.assertFalse(v["valid"])

    def test_validate_expr_ok(self):
        nf = {"op": "and", "conditions": [{"col": "A", "op": "gt", "value": "B*2 + 1", "value_type": "expr"}]}
        v = rt.validate_nested_filter(nf, available_columns=["A", "B"])
        self.assertTrue(v["valid"], v)

    def test_validate_expr_bad_syntax(self):
        nf = {"op": "and", "conditions": [{"col": "A", "op": "gt", "value": "B**2", "value_type": "expr"}]}
        v = rt.validate_nested_filter(nf, available_columns=["A", "B"])
        self.assertFalse(v["valid"])

    def test_validate_expr_unknown_column(self):
        nf = {"op": "and", "conditions": [{"col": "A", "op": "gt", "value": "C*2", "value_type": "expr"}]}
        v = rt.validate_nested_filter(nf, available_columns=["A", "B"])
        self.assertFalse(v["valid"])

    def test_validate_invalid_value_type(self):
        nf = {"op": "and", "conditions": [{"col": "A", "op": "gt", "value": "B", "value_type": "bad"}]}
        v = rt.validate_nested_filter(nf, available_columns=["A", "B"])
        self.assertFalse(v["valid"])


if __name__ == "__main__":
    unittest.main()
