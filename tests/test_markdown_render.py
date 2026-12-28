"""
test_markdown_render.py — Markdown 渲染模块测试

覆盖 spec（.scratch/memo-markdown/spec.md）行为契约矩阵 M1 / M2 全形态：
- M1 render_markdown 输入形态 → 输出 HTML 关键特征
- M2 contains_mermaid / extract_mermaid_blocks 判定

测试只断言外部行为（渲染输出 HTML），不测 sanitize 内部实现细节。
"""

import unittest

from markdown_render import (
    contains_mermaid, extract_mermaid_blocks, render_markdown,
    codehilite_css, _sanitize_html,
)


class TestRenderMarkdownInputs(unittest.TestCase):
    """矩阵 M1：输入形态 → 输出 HTML"""

    def test_none_returns_empty(self):
        self.assertEqual(render_markdown(None), "")

    def test_empty_string_returns_empty(self):
        self.assertEqual(render_markdown(""), "")

    def test_blank_string_returns_empty(self):
        self.assertEqual(render_markdown("   \n\t"), "")

    def test_plain_text(self):
        self.assertEqual(render_markdown("hello"), "<p>hello</p>")

    def test_single_newline_kept_via_nl2br(self):
        out = render_markdown("a\nb")
        self.assertIn("<br", out)
        self.assertIn("a", out)
        self.assertIn("b", out)

    def test_heading(self):
        self.assertEqual(render_markdown("# 标题"), "<h1>标题</h1>")

    def test_subheading_levels(self):
        self.assertIn("<h2>", render_markdown("## 二级"))
        self.assertIn("<h3>", render_markdown("### 三级"))

    def test_unordered_list(self):
        out = render_markdown("- a\n- b")
        self.assertIn("<ul>", out)
        self.assertEqual(out.count("<li>"), 2)

    def test_bold_and_italic(self):
        out = render_markdown("**粗** _斜_")
        self.assertIn("<strong>粗</strong>", out)
        self.assertIn("<em>斜</em>", out)

    def test_safe_link(self):
        self.assertIn('<a href="https://x">链接</a>', render_markdown("[链接](https://x)"))

    def test_mailto_link(self):
        self.assertIn('<a href="mailto:a@b.com">m</a>',
                      render_markdown("[m](mailto:a@b.com)"))

    def test_javascript_link_stripped_text_kept(self):
        out = render_markdown("[危险](javascript:alert(1))")
        self.assertNotIn("<a", out)
        self.assertIn("危险", out)

    def test_data_uri_link_stripped(self):
        out = render_markdown("[x](data:text/html;base64,PHNjcmlwdD4=)")
        self.assertNotIn("<a", out)
        self.assertIn("x", out)

    def test_entity_encoded_javascript_protocol_stripped(self):
        out = render_markdown('[x](&#106;avascript:alert(1))')
        self.assertNotIn("<a", out)

    def test_relative_link_allowed(self):
        self.assertIn('<a href="/path">x</a>', render_markdown("[x](/path)"))

    def test_table(self):
        out = render_markdown("| a | b |\n| --- | --- |\n| 1 | 2 |")
        self.assertIn("<table>", out)
        self.assertIn("<thead>", out)
        self.assertIn("<tbody>", out)
        self.assertIn("<th>a</th>", out)
        self.assertIn("<td>1</td>", out)

    def test_inline_code(self):
        self.assertIn("<code>code</code>", render_markdown("`code`"))

    def test_sql_codeblock_highlighted(self):
        out = render_markdown("```sql\nSELECT 1\n```")
        self.assertIn('<div class="highlight">', out)
        self.assertIn('<span class="k">SELECT</span>', out)
        self.assertIn('<span class="mi">1</span>', out)

    def test_mermaid_codeblock_pre_style(self):
        out = render_markdown("```mermaid\nflowchart TD\n A-->B\n```")
        self.assertIn('<pre class="mermaid">', out)
        self.assertIn('<pre class="mermaid">flowchart TD\n A--&gt;B</pre>', out)
        self.assertNotIn("<code>flowchart TD", out)

    def test_multiple_mermaid_blocks(self):
        out = render_markdown("```mermaid\nA\n```\n\n```mermaid\nB\n```")
        self.assertEqual(out.count('<pre class="mermaid">'), 2)

    def test_mermaid_block_surrounded_by_text(self):
        out = render_markdown("a\n\n```mermaid\ngraph LR\n X-->Y\n```\n\nb")
        self.assertIn('<pre class="mermaid">', out)
        self.assertIn("<p>a</p>", out)
        self.assertIn("<p>b</p>", out)

    def test_unclosed_mermaid_block_rendered_as_mermaid(self):
        out = render_markdown("```mermaid\nflowchart TD\n A-->B\n")
        self.assertIn('<pre class="mermaid">', out)

    def test_mermaid_source_escaped(self):
        out = render_markdown("```mermaid\nA-->B & <b>\n```")
        self.assertIn("A--&gt;B &amp; &lt;b&gt;", out)
        self.assertNotIn("<b>", out)

    def test_script_tag_stripped_text_kept(self):
        out = render_markdown("<script>alert(1)</script>")
        self.assertNotIn("<script", out)
        self.assertIn("alert(1)", out)

    def test_event_attribute_stripped_tag_kept(self):
        out = render_markdown('<span onclick="x()">t</span>')
        self.assertIn("<span>t</span>", out)
        self.assertNotIn("onclick", out)

    def test_img_onerror_stripped(self):
        out = render_markdown('<img onerror="x()" src="y">')
        self.assertIn('<img src="y">', out)
        self.assertNotIn("onerror", out)

    def test_mixed_attack_inputs(self):
        out = render_markdown("**粗** <script>alert(1)</script> [跳](javascript:x)")
        self.assertNotIn("<script", out)
        self.assertNotIn("<a", out)
        self.assertIn("<strong>粗</strong>", out)

    def test_comment_stripped(self):
        self.assertNotIn("<!--", render_markdown("<!-- hi -->"))

    def test_raw_html_block_stripped(self):
        out = render_markdown("<div>内部</div>")
        self.assertIn("<div>内部</div>", out)

    def test_long_text_no_crash(self):
        text = "段落内容。\n\n" * 2000
        out = render_markdown(text)
        self.assertIn("<p>", out)

    def test_codehilite_css_classes_survive_sanitize(self):
        out = render_markdown("```python\nprint(1)\n```")
        self.assertIn('<div class="highlight">', out)
        self.assertIn('<span class="', out)

    def test_codehilite_css_is_dark_theme(self):
        """高亮 CSS 为深色系（monokai，配套 .md-body 深色 pre）"""
        css = codehilite_css()
        self.assertIn("#272822", css)
        self.assertIn(".highlight .k { color: #66D9EF", css)

    def test_markdown_special_chars_entity_safe(self):
        self.assertIn("&lt;script&gt;", render_markdown("&lt;script&gt;"))

    def test_attr_value_quote_escaped_no_event_injection(self):
        """属性值内的引号必须转义：HTMLParser 解码实体后不能再拼回原始引号。"""
        out = render_markdown(
            '<span class="a&quot; onclick=&quot;alert(1)">x</span>')
        self.assertNotIn(' onclick="', out)
        self.assertIn("&quot;", out)
        out2 = render_markdown(
            '<a href="https://x&quot; onclick=&quot;alert(1)">x</a>')
        self.assertNotIn(' onclick="', out2)
        self.assertIn("&quot;", out2)


class TestMermaidDetection(unittest.TestCase):
    """矩阵 M2：contains_mermaid / extract_mermaid_blocks 判定"""

    def test_contains_mermaid_block(self):
        self.assertTrue(contains_mermaid("```mermaid\nA\n```"))

    def test_contains_mermaid_unclosed(self):
        self.assertTrue(contains_mermaid("```mermaid\nA"))

    def test_not_contains_python_block(self):
        self.assertFalse(contains_mermaid("```python\nx\n```"))

    def test_not_contains_no_fence(self):
        self.assertFalse(contains_mermaid("普通文本"))

    def test_not_contains_empty(self):
        self.assertFalse(contains_mermaid(""))

    def test_not_contains_none(self):
        self.assertFalse(contains_mermaid(None))

    def test_extract_single_block(self):
        self.assertEqual(extract_mermaid_blocks("```mermaid\nA\n```"), 1)

    def test_extract_multiple_blocks(self):
        self.assertEqual(
            extract_mermaid_blocks("```mermaid\nA\n```\n```mermaid\nB\n```"), 2)

    def test_extract_ignores_other_language(self):
        self.assertEqual(extract_mermaid_blocks("```python\nx\n```"), 0)

    def test_extract_unclosed_not_counted(self):
        self.assertEqual(extract_mermaid_blocks("```mermaid\nA\n"), 0)

    def test_extract_empty(self):
        self.assertEqual(extract_mermaid_blocks(""), 0)
        self.assertEqual(extract_mermaid_blocks(None), 0)


class TestReportMemoRegression(unittest.TestCase):
    """回归：报表备注中的 <id> 占位符 + 4 空格缩进 '- ' 列表整段渲染。

    原 BUG：`<id>` 被 markdown 当 raw HTML 透传，白名单 sanitize 把它压入
    跳过栈且永不闭合，吞掉后续全部 <br>/</p>，换行与列表一并丢失。
    """

    BUG_MEMO = """筛选条件：
  固定：s.trade_type = '2'（竞价交易）、s.disposer_bond_show = 1（收取处置商保证金）、
        且该 shelf_apply_id 至少有一条 t_shelf_apply_disposer_bond 记录（页面默认口径）。
  出价统计：按用户口径对 t_bidding_sign_up_record 全量条目计数（不过滤 record_status），
       无出价记录的场次保留 NULL（不擅自 IFNULL 成 0）；只看有效出价的 NORMAL 变体见 verification.md。
  可选（页面动态条件，本报表按需手工加在 WHERE 中，默认不启用）：
    - 竞价名称模糊：AND s.bidding_title LIKE CONCAT('%', <关键词>, '%')
    - 竞价状态精确：AND s.bidding_status = <字典 key>
    - 上架编号精确：AND s.shelf_apply_id = <id>
    - 数据权限：AND s.mch_no IN (<当前用户可见项目部编号列表>)（UserUtil.getCurrentUserOfMchNoList）
    - 客户名称/完成退款需经 selectShelfApplyIdListByParam 预过滤，详见 verification.md。
"""

    def test_unmatched_ascii_placeholder_kept_as_text_with_linebreaks(self):
        out = render_markdown("编号 <id> ok\n下一行")
        self.assertIn("编号 &lt;id&gt; ok", out)
        self.assertIn("<br>", out)
        self.assertTrue(out.endswith("</p>"))

    def test_non_ascii_placeholders_unchanged(self):
        out = render_markdown("关键词 <关键词>\n字典 <字典 key>")
        self.assertIn("&lt;关键词&gt;", out)
        self.assertIn("&lt;字典 key&gt;", out)

    def test_indented_dash_items_render_as_list(self):
        out = render_markdown("可选：\n    - 甲\n    - 乙")
        self.assertIn("<ul>", out)
        self.assertEqual(out.count("<li>"), 2)
        self.assertIn("<p>可选：</p>", out)

    BUG_MEMO_TAIL = """口径来源（代码 file:line，业务逻辑唯一来源；SQL 仅作印证）：
  - 前端列头：sywz-vue/src/views/transaction/disposerBond.vue:74/81/103/115/132/147
  - 接口：ShelfApplyDisposerBondController.java:36-42 → ShelfApplyDisposerBondServiceImpl.java:78-119
  - 主 SQL：ShelfApplyDisposerBondMapper.xml:19-66（selectShelfApplyDisposerBondPage）
  - 默认预过滤：ShelfApplyDisposerBondMapper.xml:92-127（selectShelfApplyIdListByParam）
  - VO 字段：ShelfApplyDisposerBondVO.java:26/31/36/51/61/76
  - 竞价交易状态枚举：ShelfApplyTradeStatusEnum.java:17-50
  - 字典中文值：前端 `disposerBond.vue:136-140` 用 dicUrl（parentId=810651562839404544）+ props 映射 dictKey→dictValue；
    后端 `DictController.java:136-146`（child-list）→ `DictServiceImpl.java:85-96` 按父字典 code 取子项并按 sort 排序，
    `Dict.java:76-78` 的 @TableLogic 自动追加 is_deleted=0（前端未过滤 is_sealed；本口径也不过滤）。
  - 出价统计（用户给定口径）：t_bidding_sign_up_record.shelf_apply_id / sign_up_user_id；
    实体 `BiddingSignUpRecord.java:36-42` 字段定义；
  - 既有手册：docs/manual/vue/pages/vue-transaction-disposerbond.md（seeded）

验证方式：
  见 .scratch/disposer-bond-report/verification.md 与 verify.sql：
  2026-12-09 实测两边各 3237 行、双向 diff 均为 0。

优化优先级（已按“最少计算量 → 最少参与表 → 最短表达”执行）：
  1. 去掉页面 SQL 中本报表不需要的 paid_fee(MAX)、refundNum、mch_name(m/m2 两次 JOIN)，少扫 3 张/次派生表。
  2. 保证金表只扫 1 次：bond_sign 聚合结果既提供报名人数，又充当存在性过滤（代替 EXISTS 二次扫描）。
  3. 字典中文名用 parent_id + dict_key 的 1:1 LEFT JOIN（实测 8 项唯一、不放大行），未匹配保留 NULL 不补默认值。
  4. 出价统计先按 shelf_apply_id 聚合成 bid_stats（25225 行→3404 个场次）再 LEFT JOIN，避免明细直接关联放大报表行。
  5. 保留确定性排序 bidding_start_time DESC + shelf_apply_id，不改变多重集内容。
"""

    def test_two_space_numbered_list_after_label(self):
        out = render_markdown("标题：\n  1. 甲\n  2. 乙")
        self.assertIn("<ol>", out)
        self.assertEqual(out.count("<li>"), 2)
        self.assertIn("<p>标题：</p>", out)

    def test_top_level_text_after_list_ends_list(self):
        out = render_markdown("- 甲\n正文标题\n  - 乙")
        self.assertEqual(out.count("<ul>"), 2)
        self.assertIn("<p>正文标题</p>", out)

    def test_full_bug_memo_tail_lists_and_headings(self):
        """回归：'口径来源' 被吞进上一个 <li>、后续列表粘连的根因。"""
        out = render_markdown(self.BUG_MEMO + "\n" + self.BUG_MEMO_TAIL)
        self.assertEqual(out.count("<ul>"), 2)
        self.assertEqual(out.count("<ol>"), 1)  # 仅尾段的优化优先级列表；前半段编号列表不在本夹具内
        self.assertEqual(out.count("<li>"), 19)  # 5 + 9 + 5
        self.assertIn("<p>口径来源（代码 file:line，业务逻辑唯一来源；SQL 仅作印证）：</p>", out)
        self.assertIn("<li>前端列头：sywz-vue/src/views/transaction/disposerBond.vue", out)
        self.assertIn("<p>验证方式：", out)
        self.assertIn("<p>优化优先级", out)
        # 缩进续行仍属于列表项，不被切成新段落
        self.assertIn("后端 <code>DictController.java:136-146</code>", out)

    def test_full_bug_memo_all_lines_and_list_survive(self):
        out = render_markdown(self.BUG_MEMO)
        self.assertIn("<ul>", out)
        self.assertEqual(out.count("<li>"), 5)
        self.assertIn("LIKE CONCAT('%', &lt;关键词&gt;, '%')", out)
        self.assertNotIn("LIKE CONCAT('%', , '%')", out)
        self.assertIn("s.shelf_apply_id = &lt;id&gt;", out)
        self.assertIn("s.mch_no IN (&lt;当前用户可见项目部编号列表&gt;)", out)
        self.assertTrue(out.endswith("</ul>"))
        # 每一行原文都还在（跳过态不再吞掉后续内容）
        for token in ("筛选条件：", "固定：s.trade_type", "出价统计：",
                      "可选（页面动态条件", "竞价名称模糊", "竞价状态精确",
                      "上架编号精确", "数据权限", "客户名称/完成退款",
                      "verification.md。"):
            self.assertIn(token, out)

    def test_paired_raw_html_still_works(self):
        out = render_markdown("<div>内部</div>\n<span onclick=\"x()\">t</span>")
        self.assertIn("<div>内部</div>", out)
        self.assertIn("<span>t</span>", out)
        self.assertNotIn("onclick", out)

    def test_script_still_stripped_text_kept(self):
        out = render_markdown("<script>alert(1)</script>")
        self.assertNotIn("<script", out)
        self.assertIn("alert(1)", out)

    def test_void_img_still_works(self):
        out = render_markdown('<img onerror="x()" src="y">')
        self.assertIn('<img src="y">', out)
        self.assertNotIn("onerror", out)

    def test_inline_code_tag_not_double_escaped(self):
        out = render_markdown("用 `<id>` 表示占位符")
        self.assertIn("<code>&lt;id&gt;</code>", out)
        self.assertNotIn("&amp;lt;", out)

    def test_fenced_code_tag_not_double_escaped(self):
        out = render_markdown("```sql\nWHERE id = <id>\n```")
        # codehilite 会把 <id> 拆成 &lt; / id / &gt; 三个高亮 span，不能断言连续串
        self.assertIn('<span class="o">&lt;</span>', out)
        self.assertIn('<span class="o">&gt;</span>', out)
        self.assertNotIn("&amp;lt;", out)

    def test_sanitizer_recovers_from_unclosed_tag(self):
        """根因自证：未闭合非法标签后，<br> 与 </p> 仍须原样输出。"""
        clean = _sanitize_html("<p>a<br>编号 <id> ok<br>b</p>")
        self.assertEqual(clean.count("<br>"), 2)
        self.assertIn("</p>", clean)


if __name__ == "__main__":
    unittest.main()
