"""嵌套条件构建器【复制一行】UI 结构测试。

需求（2026-12-04）：报表页「规则」页签的嵌套条件构建器，每条叶规则行尾提供
【复制一行】按钮；点击后把当前规则深拷贝一份，追加到它所在分组的最后一条
（根层级与任意嵌套分组都支持），并同步右侧 JSON。

本文件只做静态结构契约（按钮/深拷贝/同组追加/定位提示），真实点击行为由
scripts/ui-v2/e2e/nested-copy-row-check.mjs 覆盖。
"""

import json
import re
import shutil
import subprocess
import unittest

import render


class TestNestedFilterCopyRowUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = render.build_nested_filter_builder_html(
            ["A", "B", "PM项目名称"])
        leaf_start = cls.html.index("function nfLeafHtml(")
        leaf_end = cls.html.index("function nfNodeHtml(")
        cls.leaf_tpl = cls.html[leaf_start:leaf_end]
        fn_start = cls.html.index("function nfCopyNode(")
        fn_end = cls.html.index("function nfValidate(")
        cls.copy_fn = cls.html[fn_start:fn_end]

    def test_each_leaf_template_has_copy_button(self):
        """规则行模板必须带【复制一行】，根层与嵌套分组共用同一模板。"""
        self.assertIn("复制一行", self.leaf_tpl)
        self.assertIn('class="btn btn-sm btn-ghost nf-copy"', self.leaf_tpl)
        self.assertIn('onclick="nfCopyNode(this)"', self.leaf_tpl)

    def test_copy_button_between_help_and_delete(self):
        """按钮顺序：? 帮助 → 复制一行 → ✕ 删除（与确认稿一致）。"""
        self.assertLess(self.leaf_tpl.index("nf-help-btn"),
                        self.leaf_tpl.index("nf-copy"))
        self.assertLess(self.leaf_tpl.index("nf-copy"),
                        self.leaf_tpl.index("nf-rm"))

    def test_copy_deep_clones_and_appends_to_same_level(self):
        """深拷贝后 push 到父分组末尾；父分组由 data-path 去掉末段得到。"""
        self.assertIn("JSON.parse(JSON.stringify(node))", self.copy_fn)
        self.assertIn("parent.conditions.push(", self.copy_fn)
        self.assertIn("path.slice(0,path.lastIndexOf('.'))", self.copy_fn)

    def test_copied_row_scrolls_into_view_and_highlights(self):
        """追加后滚动到新行并短暂高亮，长列表里能看见结果。

        高亮样式由公共 CSS（ui_assets.py `.nf-leaf.nf-copied`）提供，
        门禁 TestJsToggledClassesHaveStyles 保证类名有对应规则。
        """
        self.assertIn("scrollIntoView", self.copy_fn)
        self.assertIn("classList.add('nf-copied')", self.copy_fn)

    def test_copy_button_declared_once(self):
        """模板只声明一份；每行由 JS 渲染时各自生成一个按钮。"""
        self.assertEqual(self.html.count("复制一行"), 1)
        self.assertEqual(self.html.count("function nfCopyNode("), 1)


class TestNestedFilterHelpEntry(unittest.TestCase):
    """「值怎么写」入口（确认稿 2026-12-04）：输入框内 ƒx + 上下文帮助。"""

    @classmethod
    def setUpClass(cls):
        cls.html = render.build_nested_filter_builder_html(["A", "B", "PM项目名称"])
        start = cls.html.index("function nfLeafHtml(")
        end = cls.html.index("function nfNodeHtml(")
        cls.leaf_tpl = cls.html[start:end]
        ins_start = cls.html.index("function insertExpr(")
        cls.insert_fn = cls.html[ins_start:cls.html.index("function nfToggleDateForm(")]

    def test_help_entry_lives_inside_value_wrapper(self):
        """入口在值输入框内（触屏放大到 40px），不再是行尾独立的 ?。"""
        self.assertIn('class="nf-valwrap"', self.leaf_tpl)
        self.assertIn("nfHelpOpen(this)", self.leaf_tpl)
        self.assertIn('aria-label="值怎么写（表达式帮助）"', self.leaf_tpl)
        self.assertIn('aria-expanded="false"', self.leaf_tpl)
        self.assertIn("ƒx", self.leaf_tpl)

    def test_help_entry_hidden_for_field_and_empty(self):
        """值类型=字段 / 操作符=为空时没有“值”可写，入口不渲染。"""
        self.assertIn("var showHelp=(!emptyOp&&c.value_type!=='field')", self.leaf_tpl)
        idx = self.leaf_tpl.index("if(showHelp)")
        btn = self.leaf_tpl.index("nf-help-btn")
        self.assertLess(idx, btn, "nf-help-btn 必须在 showHelp 分支内")
        # 为空/字段分支在 showHelp 判定之外，不会生成入口
        self.assertIn("if(emptyOp){", self.leaf_tpl)
        self.assertIn("c.value_type==='field'", self.leaf_tpl)

    def test_help_controller_filters_and_previews(self):
        """L1 按 ops/vtypes 过滤、实时解析预览、示例一键填入。"""
        for token in ("nfHelpSections", "data-ops", "data-vtypes",
                      "nfHelpPreviewHtml", "nfHelpResolve", "nfHelpFill",
                      "nfHelpOpenManual", "nfHelpSheetClose", "nfHelpSearch"):
            self.assertIn(token, self.html)
        # 预览必须覆盖 date_add/date_sub（与后端 resolve_expression 同语义）
        self.assertIn("date_add", self.html)
        self.assertIn("date_sub", self.html)

    def test_help_replaces_old_shared_popup(self):
        self.assertNotIn("toggleNestedHelp", self.html)
        self.assertNotIn("nf-help-popup", self.html)
        # 三层容器都在
        self.assertIn('id="nf-help-pop"', self.html)
        self.assertIn('id="nf-help-sheet"', self.html)
        self.assertIn('id="nf-help-panel"', self.html)

    def test_insert_expr_prefers_help_target(self):
        """底部模板面板插入时优先写回帮助发起的值输入框（修复 nfRender 后锚点丢失）。"""
        self.assertIn("nfHelpTarget", self.insert_fn)
        self.assertIn("nfActiveVal", self.insert_fn)

    def test_fill_uses_data_attribute_not_inline_js_data(self):
        """示例值通过 data-fill 传递，避免把数据拼进内联 onclick 的 JS 字面量。"""
        self.assertIn("data-fill=", self.html)
        self.assertIn("closest('[data-fill]')", self.html)


class BuilderJsTestCase(unittest.TestCase):
    """用真实 V8 执行构建器内联 JS（无 node 时 skip），避免只做字符串断言。"""

    @classmethod
    def setUpClass(cls):
        html = render.build_nested_filter_builder_html(["A", "B"])
        blocks = re.findall(r"<script>(.*?)</script>", html, re.S)
        cls.js = next(b for b in blocks if "function nfValidate(" in b)

    def _run(self, body):
        node = shutil.which("node")
        if not node:
            self.skipTest("环境无 node，跳过嵌套筛选 JS 行为校验")
        prelude = r"""
        let __alerts=[]; let __submits=0; let __appended=0;
        const __els={};
        function __mk(id){const o={id:id,value:'',textContent:'',innerHTML:'',child:null,
          querySelector:function(){return o.child;},
          appendChild:function(c){o.child=c;__appended++;},
          submit:function(){__submits++;}};return o;}
        ['nf-tree','nf-json','nf-msg','ff'].forEach(function(id){__els[id]=__mk(id);});
        global.alert=function(m){__alerts.push(String(m));};
        global.onReady=function(fn){fn();};
        global.document={getElementById:function(id){return __els[id]||null;},
          querySelector:function(){return null;},
          createElement:function(t){return {tagName:t,type:'',name:'',value:''};}};
        """
        code = prelude + self.js + "\n;(function(){" + body + "})();"
        proc = subprocess.run([node, "-e", code], capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, f"node 执行失败：{proc.stderr}")
        return json.loads(proc.stdout.strip().splitlines()[-1])


class TestNestedFilterEmptyState(BuilderJsTestCase):
    """空规则/空分组点【应用嵌套筛选】的行为（BUG 2026-12-04）。

    规则被清空或从未配置时，构建器根分组自然为空；此时点应用必须无提示、
    不提交、不改动现有规则（构建器不干预规则）。只有「已有内容但某分组为空」
    才继续要求修正。
    """

    def test_empty_root_is_valid_and_apply_is_noop(self):
        """空根分组不是错误；点应用不弹窗、不提交、不写 nested_filter。"""
        out = self._run("""
        const err=nfValidate();
        applyNestedFilter();
        console.log(JSON.stringify({err:err,msg:__els['nf-msg'].textContent,
          alerts:__alerts,submits:__submits,appended:__appended}));
        """)
        self.assertIsNone(out["err"], "空根分组不应被判定为非法")
        self.assertEqual(out["msg"], "")
        self.assertEqual(out["alerts"], [])
        self.assertEqual(out["submits"], 0)
        self.assertEqual(out["appended"], 0)

    def test_empty_nested_group_still_requires_fix(self):
        """有其它条件时，空子分组仍必须提示修正，且不得提交。"""
        out = self._run("""
        nfState={op:'and',conditions:[
          {col:'A',op:'contains',value:'x',value_type:'literal'},
          {op:'or',conditions:[]}
        ]};
        nfRender();
        const err=nfValidate();
        applyNestedFilter();
        console.log(JSON.stringify({err:err,alerts:__alerts,submits:__submits}));
        """)
        self.assertIn("存在空分组", out["err"] or "")
        self.assertEqual(len(out["alerts"]), 1)
        self.assertEqual(out["submits"], 0)

    def test_nonempty_state_still_submits(self):
        """非空合法状态仍按原逻辑写入 hidden input 并提交。"""
        out = self._run("""
        nfState={op:'and',conditions:[
          {col:'A',op:'contains',value:'x',value_type:'literal'}
        ]};
        nfRender();
        applyNestedFilter();
        console.log(JSON.stringify({alerts:__alerts,submits:__submits,
          value:__els['ff'].child?__els['ff'].child.value:null}));
        """)
        self.assertEqual(out["alerts"], [])
        self.assertEqual(out["submits"], 1)
        self.assertEqual(json.loads(out["value"])["conditions"][0]["value"], "x")


class TestNestedFilterOperatorSwitch(BuilderJsTestCase):
    """操作符切换必须重建行（BUG 2026-12-09）。

    现象：选「为空」并应用后，把操作符改成「大于等于」，值类型下拉与值输入框
    仍是 disabled 旧行。根因在 DOM 契约层：nfSetOp 的需值分支只调 nfSyncJson，
    JSON/状态变了但节点没重绘。断言同时覆盖状态、JSON 与实际生成的 HTML。
    """

    def test_empty_to_gte_rebuilds_value_controls(self):
        """为空 → 大于等于：值控件从 disabled 变为可输入，JSON 同步为 gte。"""
        out = self._run(r"""
        nfState={op:'and',conditions:[{col:'A',op:'isempty',value:'',value_type:'literal'}]};
        nfRender();
        const before=__els['nf-tree'].innerHTML;
        nfSetOp({value:'gte',closest:function(){return {dataset:{path:'0'}};}});
        const after=__els['nf-tree'].innerHTML;
        console.log(JSON.stringify({
          rerendered:after!==before,
          beforeDisabled:before.indexOf('placeholder="该操作符无需值" disabled')>=0,
          afterPlaceholderDisabled:after.indexOf('placeholder="该操作符无需值" disabled')>=0,
          afterVtypeDisabled:/class="nf-vtype"[^>]* disabled/.test(after),
          afterHasInput:after.indexOf('placeholder="值，可填 张* 或 now()"')>=0,
          stateOp:nfState.conditions[0].op,
          jsonOp:JSON.parse(__els['nf-json'].value).conditions[0].op
        }));
        """)
        self.assertTrue(out["beforeDisabled"], "前置态应为无需值")
        self.assertTrue(out["rerendered"], "切到需值操作符必须重建 DOM")
        self.assertFalse(out["afterPlaceholderDisabled"], "不应残留无需值占位")
        self.assertFalse(out["afterVtypeDisabled"], "值类型下拉必须可操作")
        self.assertTrue(out["afterHasInput"], "值输入框必须可输入")
        self.assertEqual(out["stateOp"], "gte")
        self.assertEqual(out["jsonOp"], "gte")

    def test_round_trip_empty_value_empty_value(self):
        """三次连续切换（需值→空→需值）：每次 DOM 都跟随状态，旧值按语义清空。"""
        out = self._run(r"""
        nfState={op:'and',conditions:[{col:'A',op:'gte',value:'30',value_type:'literal'}]};
        nfRender();
        const sel=function(v){return {value:v,closest:function(){return {dataset:{path:'0'}};}};};
        nfSetOp(sel('isempty'));
        const afterEmpty=__els['nf-tree'].innerHTML;
        nfSetOp(sel('gt'));
        const afterGt=__els['nf-tree'].innerHTML;
        console.log(JSON.stringify({
          cleared:nfState.conditions[0].value==='',
          emptyDisabled:afterEmpty.indexOf('placeholder="该操作符无需值" disabled')>=0,
          gtEnabled:afterGt.indexOf('placeholder="值，可填 张* 或 now()"')>=0,
          gtVtypeEnabled:!/class="nf-vtype"[^>]* disabled/.test(afterGt),
          jsonOp:JSON.parse(__els['nf-json'].value).conditions[0].op
        }));
        """)
        self.assertTrue(out["cleared"], "切到为空应清空旧值")
        self.assertTrue(out["emptyDisabled"], "为空应禁用值控件")
        self.assertTrue(out["gtEnabled"], "再切回大于应恢复输入框")
        self.assertTrue(out["gtVtypeEnabled"], "再切回应恢复值类型下拉")
        self.assertEqual(out["jsonOp"], "gt")

    def test_value_ops_keep_value_and_field_select_rebuilt(self):
        """需值操作符之间切换保留输入值；随后切「字段」值下拉也应可用。"""
        out = self._run(r"""
        nfState={op:'and',conditions:[{col:'A',op:'gte',value:'30',value_type:'literal'}]};
        nfRender();
        const sel=function(v){return {value:v,closest:function(){return {dataset:{path:'0'}};}};};
        nfSetOp(sel('lte'));
        const kept=nfState.conditions[0].value;
        const first=__els['nf-tree'].innerHTML;
        nfSetVType({value:'field',closest:function(){return {dataset:{path:'0'}};}});
        const second=__els['nf-tree'].innerHTML;
        console.log(JSON.stringify({
          kept:kept,
          firstInput:first.indexOf('value="30"')>=0,
          fieldSelect:second.indexOf('class="nf-val" onchange="nfSetVal(this)"')>=0,
          vtypeValue:nfState.conditions[0].value_type
        }));
        """)
        self.assertEqual(out["kept"], "30")
        self.assertTrue(out["firstInput"], "需值操作符之间切换应保留值")
        self.assertTrue(out["fieldSelect"], "切到字段后值下拉应重建为可用")
        self.assertEqual(out["vtypeValue"], "field")


if __name__ == "__main__":
    unittest.main()
