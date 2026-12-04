# 2026-12-04 GitHub 同步变更记录（基线 9e08993）

> 状态：本次同步提交后生效
> 基线：`9e08993 feat(export): 导出新增「复制到剪贴板」（表格 / 原文）与长编号文本化`（2026-10-29）
> 范围：基线之后工作区内的全部未提交变更（功能代码、测试、E2E、知识库、spec/report、代理规则）
> 结论：无数据库 schema 迁移；已有嵌套筛选 JSON 与 API 接口数据向后兼容。

## 1. 变更概览

| # | 变更 | 面向用户 | 主要验证 |
|---|------|----------|----------|
| 1 | 报表配置分类树与分栏重做 | 深分类可读、左栏可调宽、PC 右栏独立滚动、移动端完整树弹层 | `test_ui_tokens.py`、`test_render.py`、E2E/实测记录 |
| 2 | 嵌套筛选增强 | 字段/表达式比较、日期时间比较、复制一行、三端「值怎么写」帮助 | `test_nested_filter*.py`、`test_datetime_filter_compare.py`、E2E |
| 3 | 空规则点【应用嵌套筛选】修复 | 不再弹「存在空分组」，不提交、不改规则 | 单测 V8 探针 RED→GREEN、E2E |
| 4 | API 接口关联报表切换 | 表单内切换报表、二次确认、保存前不落库、预览跟随目标报表 | `test_api_report_switch.py` |
| 5 | CORS 拦截审计 | 新增 `cors` 审计类型，审计页可筛选 | 全量测试、审计页渲染 |
| 6 | 工程规则与文档同步 | 硬性 #24/#25、文档预算、架构图/知识库 | `test_doc_budget.py`、`arch_facts.py` |

## 2. 用户可见变更

### 2.1 报表配置 `/config/reports`：分类树与分栏

- **PC 左栏可拖拽调宽**：220–420px，默认 300px，按页面记忆到 `localStorage`；双击复位 300px；手柄支持 ←/→（16px）、Home/End 与 `aria-valuemin/max/now`。
- **深分类可读**：每级缩进 12px，第 4 级起封顶不再累加；深层行名称最多两行，并显示完整分类路径；操作入口改为行尾常显 `⋯`。
- **PC 右栏独立滚动**：分栏高度按视口计算，页头、左树固定，仅右栏列表滚动；分类定位只滚右栏容器，不再 `scrollIntoView` 牵动整页。
- **移动端完整树**：底部弹层展示全树（非逐级钻取），`⋯` 菜单提供编辑、新增子分类、上移/下移、删除；「新增分类」自动预填父分类。
- **修复**：移动端 `⋯` 菜单因父容器隐藏而不可见；PC 定位时整页滚动。

关联文档：`docs/compose/spec/2026-11-16-report-tree-resizable-design.md`、`docs/compose/reports/2026-11-16-report-tree-scroll-fix.md`。

### 2.2 嵌套筛选（规则页签）

- **字段比较**：值类型新增「字段」，可逐行比较两列（含 `contains`/`notcontains`/`eq`/`neq`/大小比较）。
- **表达式比较**：值类型新增「表达式」，支持列名、数字、`+ - * / % //` 与括号，例如 `B*2`、`单价*数量`；后端用 AST 白名单求值，不使用 `eval`，非法语法/未知列/除零返回不可比并跳过该行。
- **日期时间比较**：普通筛选与嵌套筛选均支持 `YYYY-MM-DD HH:MM[:SS[.ffffff]]`（空格或 `T` 分隔），允许 `2021-01-01 0:0:0` 这类非零填充；纯日期与日期时间混比按当日 00:00 归一。
- **复制一行**：每条叶规则行尾新增按钮，深拷贝并追加到同组末尾（根层与任意嵌套组），追加后滚动定位并短暂高亮。
- **「值怎么写」帮助**：值输入框内 `ƒx`，按当前操作符/值类型过滤内容；PC 为锚定浮层、触屏为底部抽屉；「完整语法」PC 右侧抽屉、触屏全高抽屉，支持搜索与示例一键填入；解析预览覆盖 `now()`/`today()`/`yesterday()`/`tomorrow()`/`date()`/`date_add`/`date_sub`。
- **空规则修复**：报表规则被清空或从未配置时，根分组为空；点【应用嵌套筛选】**静默无操作**——不弹「存在空分组」、不提交表单、不改 URL/规则。仅有内容但某子分组为空时仍提示修正。
- **兼容性**：`value_type` 可省略，缺省按 `literal` 处理，旧 `nested_filter` JSON 无需迁移。

关联确认稿：`2026-11-26-nested-filter-field-compare-confirm.html`、`2026-12-04-nested-filter-copy-row-confirm.html`、`2026-12-04-nested-filter-expr-help-confirm.html`。

### 2.3 API 接口关联报表切换

- 新增/编辑接口表单增加「关联报表」下拉；切换时二次确认明确会丢弃的报表相关配置。
- 切换后按新报表重新初始化页面：重置字段/筛选/排序/嵌套筛选/结果集模式与索引/JSON 模板；保留接口身份、输出格式、缓存、CORS、行数等通用设置；**保存前不写库**。
- 保存时迁移接口归属（`report_id` 更新），并把 `report_id` 纳入静态缓存影响字段，自动失效重建 `.json` 缓存。
- 「真实数据预览」在切换未保存时按目标报表执行；API Key 管理仍按接口当前归属报表命中。
- 列表页「+ 新建接口」旁提供报表选择，不再写死首张报表。

### 2.4 CORS 拦截审计

- 新增审计类型 `cors`：仅当请求带 `Origin` 且不在端点 `allowed_origins` 白名单（或白名单为空）时记录。
- 记录来源域名、拦截原因、HTTP 方法/路径/状态、客户端 IP；审计页类型下拉新增「CORS 拦截」，详情展示原因与请求信息。
- 放行请求不写该类型日志；写入失败只记 warning，不影响 API 响应。

## 3. 工程、规则与文档

- `AGENTS.md`：新增硬性 #24（BUG 第一性原理 + 根因自证）与 #25（PC/移动端交互意图一致）；硬性 #17 验收补充根因探针证据；文档预算与清理表述压缩。
- `MEMORY.md`：同步 #24/#25、右栏独立滚动、Superpowers 卸载与文档位置等长期结论。
- `.gitignore`：仅调整 SDD 工作区注释措辞，规则不变。
- 知识库：更新 02/03/05/06/07/09 与 `INDEX.md`、`course-state.md`；当日架构图行数同步。
- 测试与门禁：新增/调整嵌套筛选、日期时间比较、API 报表切换、UI 资产哈希、文档预算约束编号等断言。
- 新增报告：`docs/compose/reports/2026-11-02-ubt-upgrade-venv-python-broke.md`（系统升级导致 venv 失效的根因与修复实录，文档资产）。
- 本次同步同时更新双 README（`README.md` / `README-CN.md`）的功能表、页面说明与 API 切换说明。

## 4. 兼容性与升级注意

- **无数据库迁移**：`config_db.update_api_endpoint` 仅增加可选 `report_id` 参数；审计表 `type` 为文本，新增 `cors` 值无需改表。
- **旧数据可用**：历史 `nested_filter` 无 `value_type` 时按 `literal`；历史 API 接口 `report_id` 不变。
- **缓存**：接口切换报表保存后自动失效对应静态缓存；无需手工清理。
- **前端行为**：分栏宽度只存浏览器本地，换设备回默认 300px；移动端/触屏不提供拖拽，改用底部弹层。
- **升级后建议**：浏览器硬刷新一次以加载新的 CSS/JS 资产哈希。

## 5. 验证记录

- 全量单元测试：`Ran 3305 tests in 49.177s`，`OK (skipped=4)`，exit 0。
- 定向测试：嵌套筛选构建器/字段比较/日期时间比较/API 报表切换/UI 令牌/文档预算/渲染结构均通过。
- 空规则应用修复：Node V8 探针 RED（改前返回「存在空分组」）→ GREEN；真实浏览器 E2E 空状态 `alerts=[] submits=0`，合法条件 `submits=1`，空子分组仍拦截，换页与 390px 移动端一致。
- `codegraph sync` 后索引为 up to date；`arch_facts.py --prev` 输出 `NO_CHANGE`。

## 6. 主要文件索引

**生产代码**
- `render.py`、`ui_assets.py`、`filter_help.py`：分类树/分栏、嵌套筛选构建器与三层帮助、API 表单、审计页。
- `result_transform.py`：字段/表达式比较、日期时间解析与比较、表达式校验。
- `config_pages/reports.py`、`config_pages/api_endpoints.py`、`config.py`、`config_db.py`：分类父级预填、关联报表切换与归属迁移、缓存失效字段。
- `api_handler.py`、`audit_db.py`：CORS 拦截检测与 `cors` 审计。

**测试 / E2E**
- `tests/test_nested_filter_builder_ui.py`、`test_nested_filter_field_compare.py`、`test_datetime_filter_compare.py`、`test_api_report_switch.py`、`test_ui_tokens.py`、`test_doc_budget.py` 等。
- `scripts/ui-v2/e2e/nested-copy-row-check.mjs`、`nested-help-check.mjs`、`nested-empty-apply-check.mjs`。

**文档**
- 双 README、`docs/compose/spec/2026-11-16-report-tree-resizable-design.md`、`docs/compose/spec/2026-11-26-nested-filter-field-compare-confirm.html`、两份 `2026-12-04-nested-filter-*-confirm.html`、`docs/compose/reports/2026-11-16-report-tree-scroll-fix.md`。
