# 2026-12-09 嵌套筛选「为空 → 需值操作符」值控件灰化 · 根因与取证

## 现象（用户实测）

报表页「规则」页签：先把条件操作符设为「为空」/「不为空」并点【应用嵌套筛选】，
再把同一条改成「大于等于」等需要输入值的操作符 → 下方「固定值」下拉与值输入框仍呈灰色、
无法输入（截图 image.png / image-2.png）。

## 根因（第一性原理分层）

- 层：**DOM 契约**（不是样式作用域、不是事件绑定、不是数据落库）。
- `render.py:1815-1837` 的 `nfLeafHtml` 按 `emptyOp` 决定值控件形态：为空/不为空时
  `nf-vtype` 与 `nf-val` 都带 `disabled`，渲染成「该操作符无需值」占位。
- 旧 `render.py:1855-1856` 的 `nfSetOp`：切到等/大于等**需值**操作符时只调用 `nfSyncJson()`。
  状态与 JSON 已变成 `gte`，但 `nf-tree` 的 `innerHTML` 从未重建，旧 `disabled` 节点原样留存。
- 既有确认稿 `docs/compose/spec/2026-11-26-nested-filter-field-compare-confirm.html:189`
  与 `2026-12-04-nested-filter-copy-row-confirm.html:193` 的 `nfSetOp` 本就是「始终 `nfRender()`」，
  生产实现漂移；本次按**已确认设计**复原，未引入新交互方案（硬性 #17 不需新确认稿）。

## 可观测预测与最小探针（硬性 #24）

判据（布尔）：`nfSetOp` 后 `nf-tree.innerHTML` 是否变化、旧 `disabled` 是否消失。
只测这一条，不改生产代码。临时脚本 `/tmp/opencode/nf_op_probe.py`（一次性，不入库）：
真实 V8 执行构建器内联 JS + 伪 DOM，state 预置 `{op:'isempty'}`，调用 `nfSetOp('gte')`。

| 实现 | rerendered | after_placeholder_disabled | after_vtype_disabled | after_has_live_input | state/json op |
|------|-----------|----------------------------|----------------------|----------------------|---------------|
| 旧（RED，探针内回退） | false | true | true | false | gte / gte |
| 新（GREEN） | true | false | false | true | gte / gte |

反证：把新实现在探针里换回旧分支后 `REGRESSION_DETECTED=false`，BUG 必复现；
还原后 `true`。同一探针 RED→GREEN，未靠放大热区/加兜底掩盖。

## 修复与回归

- `render.py:1855-1859`：`nfSetOp` 只在为空/不为空时清空值，**任何操作符切换都调用
  `nfRender()`**，值控件形态由状态重新生成。
- `tests/test_nested_filter_builder_ui.py:213` 起 `TestNestedFilterOperatorSwitch`：
  真实 V8 覆盖「为空→大于等于」「需值→空→需值→值类型=字段」组合序列，
  断言状态、JSON 与生成 HTML 三者一致。抽公共 `BuilderJsTestCase` 复用原有 `_run`。
- L0：`venv/bin/python -m unittest tests.test_nested_filter_builder_ui -v` → Ran 17，OK。

## PC / 移动端一致性（硬性 #25）

两端语义相同：操作符决定「值是否需要输入」，切换后立即允许输入；差异仅在承载方式
（PC 行内控件 / 触屏放大热区与底部抽屉），由既有 CSS 提供，本次未改样式，故行为两端一致。
探针在 DOM 层验证，不依赖视口；未做浏览器截图属于「先代码层定位即够」的取证纪律（硬性 #17）。
