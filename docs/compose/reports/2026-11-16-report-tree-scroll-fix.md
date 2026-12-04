# 报表配置左树：定位滚动与移动端 ⋯ 菜单修复（2026-11-16）

> 关联 spec：`docs/compose/spec/2026-11-16-report-tree-resizable-design.md`（§3.1/§3.4/§6）
> 触发：用户对方案 A 落地后的两处实测反馈。

## 1 用户反馈与真实意图

1. 移动端**点分类行右侧 `⋯` 无反应**，不出现操作项。
2. PC 模式点左侧分类，**整页滚动**、左侧菜单被带走出现空白。
   - 用户第二次纠偏（关键）：**期望只有右栏（红色框区域）滚动，左侧菜单与其他框架在界面中不动**。

## 2 根因

| # | 根因 | 位置 |
|---|------|------|
| 1 | `#cat-action-menu` 随树渲染在 `#cat-tree-panel` 内，而 `@media (max-width:1024px)` 对该面板 `display:none` → 菜单虽被 JS 填内容并加 `.on`，父级隐藏导致完全不可见 | `render.py:build_category_manage_section_html`、`ui_assets.py` 媒体查询 |
| 2 | 定位函数用 `block.scrollIntoView({block:"start"})` → 滚动的是**整页**（文档滚动容器），页头与左树一起被带走 | `render.py:catTreeLocate` |

## 3 修复

1. **菜单页面级挂载**：`#cat-action-menu` 从树区块移除，改由 `config_pages/reports.py:render_reports_page` 在页面末尾（与 `#cat-sheet` 同级）输出 → 不受 `#cat-tree-panel` 显隐影响；桌面仍按 `position:fixed` 贴按钮定位，移动端走 `.sheet-menu` 底部面板。
2. **PC 右栏独立滚动**：
   - `initSplitResizer` 增 `applyPaneHeight()`：分栏高度 = 视口剩余高度（含一次「整页不产生纵向滚动」校正），视口变化重算；`≤1024px`/`pointer:coarse` 清空内联高度回退整页滚动。
   - `ui_assets.py`：`#reports-split{grid-template-rows:minmax(0,1fr)}`、`#reports-split .split-main{overflow-y:auto;overscroll-behavior:contain}`、`#reports-split #cat-tree-panel{max-height:100%;overflow-y:auto;position:static}`；窄屏媒体查询回退。
   - `catTreeLocate` 增 `_catScrollBox()`：找目标块最近的纵向滚动容器（即 `.split-main`），在其内部 `scrollTo` 顶部对齐 8px；无独立容器才回退 `window.scrollTo`。**移除 `scrollIntoView`**。
3. 门禁同步：`tests/test_ui_tokens.py` 两条定位断言由「必须 `scrollIntoView`」改为「必须产生滚动（容器 `scrollTop`/`scrollTo` 或整页）」。

## 4 实测证据（headless Chrome 154 + CDP，1440×900）

页面：`/config/reports`（测试环境 8099，重启后资产哈希已更新）。

桌面：

```
innerH 900 / docH 900 / window.scrollY 0
splitTop 154, splitH 705, mainOverflowY auto, mainScrollable true
连续点 3 个不同层级：winScrollY 0/0/0；mainScrollTop 715 / 2491 / 170
目标块距右栏顶部 8px；asideTop 恒 154；highlighted true；activeRows 1
```

视口切换：1440×900 → docH 900；1280×640 → docH 640；1600×1000 → docH 1000（均无整页滚动）；1000×800 → `overflow-y:visible`、内联高度已清空（回退整页，docH 5779）。

移动端（390×844）：

```
asideDisplay none / openBtnDisplay flex / resizerDisplay none
弹层打开：rows 13, moreBtns 12
点 ⋯：#cat-action-menu display block / items [编辑分类, 新增子分类, 移动到…, 删除分类]
       rect 366×207 @ (12,625)，inViewport true，inHiddenAncestor false
菜单项完整性：有同级兄弟的行显示 上移/下移（如「日常统计」→ 下移…），单兄弟行不显示（正确）
新增子分类 href = /config/categories/add?parent_id=1
控制台错误：0
```

### 4.1 无刷新换页（SPA）后（`/config/pools` → `navigateTo('/config/reports')`）

```
换页后：docH 900 == innerH 900，scrollY 0，split 内联 height 705px，main overflow-y auto
点第 7 个分类行：winScrollY 0，mainScrollTop 1876，asideTop 恒 154，docScrollable false
控制台错误：0
```

## 5 回归

`tests.test_ui_tokens` + `test_render` + `test_html_structure` + `test_config_extra` + `test_doc_budget`：**542 tests OK**；`node --check` 对内联 `_COMMON_JS` 通过；`codegraph sync` 后 `pendingChanges` 0。

## 6 追加：移动端弹层箭头「点了没反应」真根因（2026-11-16 二次反馈）

### 6.1 误判澄清

第一次按「触控目标过小」放大了箭头点击区（弹层 40×40、coarse 主树 36×36）。用户复测确认：**触控确实命中、箭头样式也在变，但下级分类没有收起/展开**——说明命中与 JS 分支都没问题，问题在**视觉效果链**。

### 6.2 第一性原理定位

树的**全部**结构性样式都以 `.tree` 为祖先限定（`ui_assets.py`）：

- `.tree .kids{display:none}` / `.tree .kids.on{display:block}`（折叠语义）
- `.tree .kids{margin-left:6px;padding-left:6px}`、`.tree .kids.cap`（缩进与封顶）
- `.tree .cat{display:flex;gap:6px}`（行布局）、`.nm-wrap{flex-direction:column}`（名称/路径两行）、
  `.cat-path{display:none}`（路径行默认隐藏）、`.cnt{margin-left:auto}`（计数右对齐）

而 `syncCatSheetContent()` 原来执行 `body.innerHTML = src.innerHTML`——`src` 是 `#cat-tree`（`.tree` 本身），
于是弹层里**只有孩子、没有 `.tree` 根**：以上规则一条都不匹配。结果：

- `.kids` 退回默认 `display:block` → 树永远全展开；箭头切 `.on` 没有任何可匹配的样式 → **零视觉反馈**；
- 缩进、行 flex 布局、路径行隐藏、计数右对齐全部失效（截图里箭头/`⋯` 是 UA 默认方框按钮、路径横排显示，正是证据）。

即：**「PC 与移动端交互意图不一致」的本质是弹层复制丢了 CSS 作用域根**，不是事件、不是触控、也不是逻辑分支。

### 6.3 修复

`render.py:syncCatSheetContent()` 改为**连根复制**：`src.cloneNode(true)` → `id="cat-sheet-tree"`、去 `data-cat-tree-source` → 删重复隐藏表单 → 重写 `.kids` id 与 `data-kids` 引用 → 挂到 `#cat-sheet-body`。
（保留 `data-target`/`data-id`，行点击定位与主树高亮同步逻辑不变。）

### 6.4 实测（headless Chrome 154 + CDP，390×844，`/config/reports` 弹层）

```
弹层内 .tree 根：存在（id=cat-sheet-tree）
行布局：.cat display=flex, gap 6px；.nm-wrap flex-direction=column；.cnt margin-left auto
深层节点：.cat-path display=block，文本「咸渔台 / 大屏数据 / 2楼大屏」，名称 -webkit-line-clamp 2
箭头折叠：kids 高度 616px → 点箭头 0px（display:none）→ 再点 616px；弹层保持打开
折叠态同步：主树先折叠 → 打开弹层后 sheet 同步折叠（aria-expanded=false、chev=▸）
行点击：关闭弹层 + 页面定位（scrollY 7290）+ 主树单条 active + .row-highlight
⋯ 菜单：display block、底部面板在视口内、动作项与 PC 一致
控制台错误：0
```

### 6.5 一致性对照（PC ↔ 移动端）

| 意图 | PC | 移动端（修复后） |
|---|---|---|
| 箭头 = 收起/展开下级 | `.kids` 切 `.on` | 同一套 JS + 同一套 `.tree` 样式，行为一致 |
| 行点击 = 定位右侧分组 | 右栏容器滚动 + 高亮 | 整页滚动 + 高亮，并关闭弹层（否则挡住内容） |
| `⋯` = 上移/下移/编辑/新增子分类/移动到…/删除 | 锚定浮层 | 底部面板，动作集相同 |
| 缩进/封顶/路径行/计数对齐 | 12px/级、3 级封顶 | 同（复制同一棵树结构，样式作用域一致） |
| 展开态 | 打开前的主树状态 | 复制时同步主树当前展开态 |
