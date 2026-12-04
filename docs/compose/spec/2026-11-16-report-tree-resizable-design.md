> 状态: 已实施（方案 A；用户 2026-11-16 确认，确认稿同日落生产）

# 报表配置 · 左栏宽度与多层级分类树交互 设计

> 关联知识库: [06-ui-interactions.md](../knowledge/06-ui-interactions.md) · [INDEX.md](../knowledge/INDEX.md)
> UI 确认稿: [2026-11-16-report-tree-resizable-confirm.html](./2026-11-16-report-tree-resizable-confirm.html)
> 用户裁决: 2026-11-16 选定「方案 A」；明确报表列表的业务价值是**全局观展示**，拒绝“面包屑逐级钻取”替代全树。

## 1 问题与证据

截图场景为 `/config/reports` 左栏分类树：默认只看第一层，逐级展开后深层行出现名称截断、计数/操作被裁切。

| 事实 | 位置 |
|---|---|
| 左栏固定 264px，`≤1400px` 降为 220px | `ui_assets.py:384`、`:1230` |
| 卡片左右内边距各 16px，树实际可用宽约 200px / 156px | `ui_assets.py:362-363` |
| 每层 `.kids` 固定增加 24px（margin 14 + padding 10 + 边框） | `ui_assets.py:840` |
| 行内固定元素：展开箭头 18px、图标 15px、两处 8px 间距、计数、操作区 | `render.py:3004-3012` |
| 操作区 4 个按钮（↑↓✎✕）在 hover/选中时常显；`.btn-icon.btn-sm` 26px | `ui_assets.py:839`、`:430` |
| 名称是唯一可收缩元素（`flex:1;min-width:0;ellipsis`），溢出由卡片 `overflow:hidden` 裁掉 | `ui_assets.py:1127`、`:352` |
| 树无独立滚动，卡片 `position:sticky` | `ui_assets.py:386`、`render.py:3020` |

宽度账（264px 栏、激活行显示 2 个操作按钮时）：

| 层级 | 行宽 | 名称可用宽 | 结果 |
|---|---|---|---|
| 0 | 200px | ≈63px | 约 4 字 |
| 1 | 176px | ≈39px | 约 3 字 |
| 2 | 152px | ≈15px | 约 1 字 + …（截图中「云…」） |
| 3 | 128px | 负数 | 名称消失，计数/按钮溢出被裁 |
| 4 | 104px | 负数 | 更严重 |

`≤1400px` 时（220px 栏）第 1 层激活行已为负数。结论：**根因是固定窄栏 + 每级 24px 缩进 + 行内常显控件，不是信息架构问题**。

## 2 目标与非目标

**目标**
1. 任意深度（至少 5 级）下，分类名、计数、操作入口都可见、可点击。
2. 桌面允许用户按需扩大左栏；手机/触屏不引入拖拽手势 bug。
3. 保持“全局观”：任何设备都不把树替换为一次只看一层的面包屑导航。
4. 不改变分类/报表的数据模型与现有 CRUD 接口。

**非目标**
- 不引入前端框架、构建链或新依赖（硬性 #5）。
- 不在本期实现 TAGS 体系（见 §7）。
- 不重做 `/report` 报表中心的分类树；如后续需要，复用同一套行/宽度契约。

## 3 方案 A（已选定）

### 3.1 桌面（精确指针，`min-width:1025px`）
- **分栏可拖拽**：`220px ≤ 左栏 ≤ min(420px, 容器×45%)`，默认 **300px**；双击手柄复位；聚焦手柄后 ←/→ 微调 16px，Home/End 到边界。
- 宽度按页面记忆（如 `sqlreport_split_width_config_reports`）；读取失败走 `showFlashWarn` 明示，不静默降级。
- 手柄是 `.split` 的独立列（或 `.split` 绝对定位子元素），**不能**放进 `aside.card`（`overflow:hidden` 会裁掉）；手柄与 `aside.card` 同高 sticky。
- 拖拽用 Pointer Events + `setPointerCapture`；`requestAnimationFrame` 更新 CSS 变量；`pointerup` 才写 localStorage；拖拽中 `user-select:none`。
- 手柄 `role="separator"`、`aria-orientation="vertical"`、`aria-valuemin/max/now`。
- **右栏独立滚动（PC）**：分栏高度 = 视口剩余高度（`initSplitResizer` 内的 `applyPaneHeight` 计算，含一次「整页不产生纵向滚动」校正）；`.split-main{overflow-y:auto}` 承接内容滚动，左栏 `#cat-tree-panel` 自身 `max-height:100%;overflow-y:auto`。**页头、快筛框、左树在界面中固定不动**，只有右栏内容滚动。
- 左树行点击定位（`catTreeLocate`）：先找目标块最近的纵向滚动容器（`.split-main`）并在其内部 `scrollTo`（顶部对齐，留 8px）；无独立容器（≤1024px/coarse）才回退 `window.scrollTo`。**禁止 `scrollIntoView`**——它会牵动整页，导致左树与页头被带走。

### 3.2 缩进与行内容
- **缩进 12px/级**（`.kids` 的 margin+padding 各 6px），前 3 级正常缩进，**第 4 级起封顶**（`.kids.cap` 不再累加）。
- 第 4 级起增加**路径提示行**（上一级路径，11px、弱色、单行省略），名称最多两行；完整路径放 `title`。
- 行内操作收敛为**一个 `⋯`**（常显，22–26px），菜单项：
  - 上移 / 下移（同级排序，复用 `/config/categories/{id}/move-up|move-down`）；
  - 编辑分类（现有表单页）；
  - 新增子分类（现有表单，预填 `parent_id`）；
  - 移动到…（复用编辑表单的父分类选择器，保留“排除自身与后代”校验）；
  - 删除分类（现有 `confirm` 文案与接口）。
- 计数保留常显；不再让操作区显示/隐藏改变名称可用宽度。

### 3.3 触屏/平板（`pointer:coarse`，宽度 >1024px）
- **不做拖拽**；改为「窄 240 / 中 300 / 宽 380」三档预设（放在树头部或页头），同样持久化。
- 理由：触摸拖拽会与页面滚动、边缘返回手势、幽灵点击冲突；预设能用键盘/触摸稳定操作。

### 3.4 手机（`≤1024px`）
- `.split` 已是单列（`ui_assets.py:1010`），**不做拖拽**，不显示手柄。
- 页头显示「分类：当前路径」按钮；点击打开**底部弹层**。
- 弹层内保留**完整分类树**（不是逐级钻取），使用同一套 12px/级 + 3 级封顶 + 路径提示 + 两行名称。
- 行点击 = 选中并定位右侧分组，然后关闭弹层；`⋯` = 底部操作面板（同上菜单项）。
- 触控目标 ≥44px；弹层挂 body 级（不能放在 `.card{overflow:hidden}` 或 transform 祖先内），`100dvh` + `env(safe-area-inset-bottom)`；背景点击/Escape 关闭；Android back 用 `history.pushState` + `popstate` 关闭；关闭后焦点回到触发按钮；Tab 焦点陷阱。
- 弹层打开时**不锁 body 滚动**（移动端仍走整页滚动）；靠 `.cat-sheet-body{overscroll-behavior:contain}` 阻断滚动链，避免滚到底后带动背景。
- **弹层内容必须「连 `.tree` 根」复制**（`cloneNode` 后改 id/`data-kids`，再挂到 `#cat-sheet-body`）。树的折叠、缩进、行 flex 布局、路径行、计数右对齐**全部**以 `.tree` 为祖先限定：只拷 `innerHTML` 会丢作用域 → 箭头切了 class 也没有任何视觉反馈、树永远全展开且无缩进（实测 BUG）。

### 3.5 全局观约束
- 桌面与手机都保留整棵树；路径提示只是上下文，不承担“逐级钻取”的唯一导航职责。
- 不默认收起非当前分支；展开态与宽度分别记忆。

## 4 关键边界与风险

| 风险 | 处理 |
|---|---|
| 手柄放进 `.card` 被裁 | 手柄独立列 / `.split` 绝对定位子元素 |
| 左右栏变宽挤压右侧表格 | 上限 `min(420px, 45%)`；右侧 `minmax(0,1fr)` 不变 |
| `≤1400px` 栏宽变 220px | 拖拽状态优先于媒体查询；加载/`resize` 重新钳制 |
| 触摸拖拽手势冲突 | `pointer:coarse` 一律隐藏手柄，用预设 |
| 手柄拖拽误触发行定位 | 手柄是独立元素，不冒泡到树行；若后续把手柄放进行内，必须用 `moved` 标志拦截 click |
| localStorage 不可用 | 复用 `showFlashWarn`，提示“仅本页有效” |
| 换页/重复初始化重复绑定 | 新 JS 注册进 `initPage()`，用 `data-bound` 幂等 |
| 树 CSS 以 `.tree` 为祖先限定，弹层复制只取 `innerHTML` → 作用域丢失 | 复制整棵 `.tree`（`cloneNode`），改 `id`/`data-kids` 后挂载；禁「只拷 innerHTML」 |
| 触屏误触行而不是箭头 | 弹层箭头 40×40、`pointer:coarse` 主树 36×36；但**放大触控区不改变交互逻辑**，语义问题必须回样式作用域/JS 契约层找 |
| 手柄列在“现状”模式破坏 grid | 现状模式改回两列；方案 A 才用三列 |
| 弹层被 sticky/overflow 祖先裁切 | 挂 body 级，fixed/absolute 相对视口/预览壳 |
| 手机返回键 | `pushState` + `popstate`；Escape 同步 |

## 5 实施落点（确认后）

| 文件 | 内容 |
|---|---|
| `ui_assets.py` | `.split` 宽度变量、`.resizer`、`.is-resizing`、缩进封顶、路径行、`⋯` 行样式、手机弹层/操作面板（按单一来源放公共层） |
| `render.py` | `_COMMON_JS` 新增 `initSplitResizer` / `initCategorySheet` 并注册进 `initPage()`；`build_category_manage_section_html` 的行结构（`⋯`、封顶、路径行） |
| `config_pages/reports.py` | 页头“分类”入口、弹层挂载点（如放公共层则仅传参） |
| `tests/` | 新增结构/交互门禁：手柄与 grid 列契约、`⋯` 不参与宽度竞争、手机弹层全树保留、`pointer:coarse` 隐藏手柄 |

## 6 验收（硬性 #17）

1. 桌面：整页加载 → 拖拽 → 双击复位 → 键盘微调 → 刷新后宽度记忆。
1b. 桌面定位：连续点 3 个不同层级分类，`window.scrollY` 恒为 0、`documentElement.scrollHeight == innerHeight`、左树 `top` 不变；目标块距右栏顶部 8px 且高亮；切换 1440×900 / 1280×640 / 1600×1000 不产生整页滚动；≤1024px 回退整页滚动（内联 height 清空）。
2. 5 级长名称：展开到第 5 级，名称两行、计数/`⋯` 可见；切“现状”对比截断。
3. 手机 390px：打开弹层 → 全树可见 → 选中并定位 → 关闭 → 再次打开；`⋯` 操作面板；Escape/背景点击。
4. 组合序列：先拖宽 → 再展开深层 → 再切手机预览 → 再切回桌面，宽度与展开态不串味。
5. 门禁：`test_ui_tokens.py`、`test_render.py`、`htmlcheck.py`、内联 JS `node --check`；改完 `codegraph sync`。

## 7 后续 TODO（不在本期）

- **TAGS 体系**（用户 2026-11-16 提出，模型未定）：需先定义标签模型、与分类的关系（替代/并列）、批量打标、权限与可见性、搜索与统计口径；确认前不预留半成品字段，后续单独开 spec。
- 树内搜索/路径搜索、展开全部/折叠全部可作为后续增强。

## 8 裁决记录

- 2026-11-16：用户在「方案 A / B / C」中选择 **A**；明确“报表列表的业务价值是全局观展示，面包屑逐级展示会存在无法把握全局的问题”。因此手机端弹层保留全树，不采用逐级钻取作为主模型。
- 2026-11-16：用户建议“整个菜单区域宽度拖拽 + 小屏/移动端弹层解决选择与移动调整”；本设计采纳，并补充 `pointer:coarse` 预设宽度作为触屏替代方案。
