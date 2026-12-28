# 报表页 · 结果变换 · 导出 · 护栏

> 函数签名、行号、调用链一律以源码与 `codegraph` 为准（硬性 #18）；本卷只留**三端共用语义、判定规则与约定**。

## 报表执行核心 `report.execute_report`

输入 `report_id/sql/pool/page/page_size/sorts/filters/refresh/active_index/cache/force_rebuild/read_timeout/nested_filter`，输出 `ReportResult`（多结果集 `results=[{columns,rows,total}]` + `active_index/page/page_size/cache_info/truncated`）；签名见 `report.py`。

`cache_info.source` 表示**本次取数来源**（`mysql` / `process` / `redis` / `redis_fallback`），不是「是否写了缓存」的账本；`snapshot_written`（仅 `mysql` 分支）标记本次是否同时写了 L2 快照。

流程要点：

1. **写护栏在读缓存之前**：`allow_write` 缺省按 0（新建表单）/ 存量缺字段按历史契约当 1；`report is None` 裸调用**不拦**；护栏通过后**含持久写 SQL 仍令 `skip_cache_read`**——热快照不得短路写执行，每次真实跑库，缓存回填照常。
2. **写判定分两个函数**：`sql_contains_write`（从严，服务权限与警示）与 `sql_has_persistent_write`（精确，只服务缓存门槛与静态护栏）。会话级语句（`CREATE`/`DROP TEMPORARY TABLE`、`SET @用户变量`）与 CTE 里的 `REPLACE()`/`INSERT()` 字符串函数调用**不再**跳缓存读（两者对纯读 CTE 共用 `_with_statement_has_write`，结论必须一致）。
3. **读白名单不豁免写文件**：`SELECT … INTO OUTFILE` / `INTO DUMPFILE` 写的是 **MySQL 服务端磁盘**，首关键词虽是 SELECT 也必须判写；判定挂在**相邻关键词对** `(INTO, OUTFILE|DUMPFILE)` 上并插在读白名单分支**之前**（关键词集合用 `codegraph node sql_contains_write` 核对）。
4. 优先 Redis 快照（`prefer_cache`）→ 否则查 MySQL → 写回快照（分布式锁）；预览 SQL 与配置不一致**不写 Redis**。
5. L1 `QueryCache` 进程缓存全量行。**全量输出护栏**：`allow_all_output=0` 且 `max_rows>0` → 截断并置 `truncated`；`_cache_matches_limit_policy` 拒绝「已截断但当前要全量」的旧缓存。
6. 内存顺序：**`transform_rows`（= `filter_rows` → `filter_rows_nested` → `sort_rows` 的单一实现）** → `select_columns` → 分页。报表页、导出、API **三处必须走这同一个函数**（B7-4 收口；曾三处各写一遍）。

Web 路径 `read_timeout=30`；调度器/API 默认不设（防长查询被截）。`force_rebuild=True` 仅调度保活「先算后换」，用户路径勿传。

### URL 参数

```text
GET /report[?id=&page=&page_size=&sort=&dir=&f_=&op_=&cols=&result=&nested_filter=&flash=]
（`page_size` **仅 UI 分页**，上限 `MAX_UI_PAGE_SIZE=1000`，必须在 handle_request 与 refresh_cache **两个入口**都夹紧；**不适用** API 翻页与导出全量 —— B6-7）
POST /report  action=refresh_cache
POST /report/preview   sql_query / id / pool_id / allow_write（hidden+checkbox 取最后值）
```

嵌套示例（须 URL 编码）：`{"op":"and","conditions":[{"col":"姓名","op":"contains","value":"张"}]}`
- 字段比较：叶子可带 `value_type`（缺省 `literal`）：`field` 表示 `value` 为另一列列名；`expr` 表示 `value` 为安全表达式（仅列名/数字/`+ - * / % // ( )`/一元正负，AST 白名单无 `eval`）。例：`{"col":"A","op":"gte","value":"B","value_type":"field"}`、`{"col":"A","op":"gt","value":"B*2","value_type":"expr"}`。

三端错误差异：nested 非法 → 页面 flash 后继续；导出 400；API 400 结构化。

## 筛选语法（全系统统一）

实现 `result_transform.parse_filter_expr`，文案 `filter_help.py`（报表页 + 审计页 + 条件构建器），两者必须对齐（`tests/test_filter_help.py` 钉死）。

- 操作符：`contains/notcontains`（**不敏感**）、`eq/neq`（**敏感**、fullmatch、通配仍可用）、`gt/lt/gte/lte`（数值 / ISO 日期 / 日期时间，不可比**静默跳过**；日期/日期时间支持 `YYYY-MM-DD`、`YYYY-MM-DD HH:MM[:SS[.fff]]`、`T` 分隔，年月日/时分秒可非零填充如 `2026-1-1 0:0:0`，纯日期与日期时间混比时按当日 00:00:00；时区混比按墙上时间）、`isempty/notempty`。
- 值表达式：`*` → `.*`；英文逗号 **OR**（有裸逗号才 strip+丢空段，**无逗号不 strip**）；`\*` `\,` `\\` 转义（逗号前连续 `\` 奇数=字面逗号）。
- 多列之间 **AND**；未知列/操作符静默跳过；空多值（`" , "`）→ 条件忽略。
- `invalid_numeric_filters` → 仅报表页 flash。
- 嵌套：`filter_rows_nested` + `validate_nested_filter`；`resolve_expression` 支持 `now()/today()/yesterday()/tomorrow()/date_add/date_sub`（`now()` 实际返回**今天日期**串；单位可带引号，`year` 月末裁剪）。
  **前端帮助里的日期解析是它的 JS 镜像**：`filter_help._NF_HELP_JS` 的 `nfHelpResolve`（+ 帮助分区 `_NESTED_FILTER_EXPR_SECTIONS`）。改支持语法/返回值必须**同一任务**改后端、JS 镜像与帮助文案三处，否则预览会与真实筛选不一致。
  **前端帮助（2026-12-04）**：入口 `.nf-help-btn`（`ƒx`）在值输入框内，值类型=字段/操作符=为空不渲染；L1 浮层（PC）或底部抽屉（触屏）按 `.nf-help-sec[data-ops][data-vtypes]` 过滤并实时预览；示例 `data-fill` 覆盖 `nfHelpTarget`；L2 为 `.side-panel`/全高抽屉 + 搜索。内容源 `_NESTED_FILTER_EXPR_SECTIONS`，样式 `.nf-help-*`，E2E `scripts/ui-v2/e2e/nested-help-check.mjs`。
- `column_indices(display_cols, all_columns) -> list[int]` 是列序映射的单一实现；**不要**再手写 `{name: idx ...}` + 列表推导（B7-4 已收口）。

## 导出（`export.handle_export`）

```text
/export?id=N[&format=json][&charset=utf8|gbk][&zip=1]
        [&smart_quotes=1,2,4][&json_no_quotes=1]
        [&target=file|table|text][&marker=quote|formula|html][&text_guard=1]
        [&f_*/op_*/sort/nested_filter/cols/result=...]
```

| 项 | 行为 |
|----|------|
| 默认 | CSV + **gbk** 字符集；GBK 剥 BOM（仅 CSV）——**必须用 `lstrip("\ufeff")`，不得用 `replace`**（后者会吃掉单元格数据里合法出现的 U+FEFF，B8-3）。**JSON 恒 UTF-8**（RFC 8259，与 `/api/*` 一致）：解析后强制 `charset="utf8"`，ZIP 内 `.json` 同样是 UTF-8，面板选别的字符集会被忽略 |
| 变换顺序 | 查询 → 选结果集 → **先 max_rows 截断** → 筛选 → 排序 → 列 |
| **数据来源** | 走 `report.execute_report`（**复用 L1 进程缓存 / L2 Redis 快照**）；`report_id=None` 时保留旧的直连分支 |
| 写护栏 | 403 `WRITE_DENIED_MESSAGE`（在调用 `execute_report` **之前**判定，不依赖其 `PermissionError`） |
| 截断载体 | 头 `X-Export-Truncated`；CSV 尾注释；JSON `_meta.truncated`（报表名恰为 `_meta` 时跳过 JSON 标记），取自 `ReportResult.truncated` |
| ZIP | tempfile → ZIP_DEFLATED → 读回；内 `{报表名}.csv\|json` |
| ZIP 落盘安全 | **磁盘落点名必须与报表名解耦**（用常量 `payload<ext>` / `payload.zip`），`arcname` 才传原名——报表名用户可控，直接当落点名会让 `/export?zip=1` 写到 tmpdir 之外（CWE-22，2026-10-10 B3 修）。门禁 `tests/test_b3_export_zip_safety.py` |
| smart_quotes | 1 十进制、2 科学计数法、4 千分位；`json_no_quotes=1` ≡ 全开；Decimal 仅去小数尾零 |

- 导出 CSV：**QUOTE_ALL + BOM + `\n`**；API CSV：**QUOTE_MINIMAL + CRLF + 仅 pretty BOM**（勿混用）。
- 共用序列化：`export.rows_to_csv`（导出 / API / 审计）。
- **CSV 公式中和默认关闭**（B6-8）：`rows_to_csv(..., sanitize_formula=False)` 为默认，**默认输出字节必须逐字节不变**；启用时以 `= + - @ \t \r` 开头的单元格加 `'` 前缀（防 Excel/WPS 当公式/DDE 执行），仅导出对话框勾选生效。
- **中和精化（2026-10-29）**：`sanitize_csv_formula` 对**纯数字豁免**——`-5`、`-1234.56` 不再加 `'`（否则 Excel 里求和得 0）；`= + - @` 的其余情况（`=cmd|...`、`+86 138...`）照旧中和。
- **剪贴板出口（`target`）**：`file` 下载（默认）/ `table` 粘贴进表格 / `text` 原文。`table` 出 **TSV**：TAB 分隔、CRLF、QUOTE_MINIMAL、无 BOM、无截断尾注、末行不留换行；**格内 TAB 换空格**（Excel 会吞 TAB），格内换行靠引号还原；数字裸输出。`text` 与文件同内容，只去 BOM 与截断尾注，恒 UTF-8；`table` 忽略 `format/charset/zip/smart_quotes`。
- **文本标记（`marker`，仅 `table`）**：`quote`（默认，`'000123`）/ `formula`（`="000123"`）/ `html`（服务端回 JSON + `as_text` 矩阵，前端套 `mso-number-format`）；文件导出恒用 `formula`（CSV 里撇号会原样显示）。**实测**：撇号粘进 Excel/WPS 会**显示出来**；HTML 粘贴后前导零丢失、公式被求值成 `#REF!`——两者仍保留为可选项，默认按需求方拍板取 `quote`。依据 `docs/compose/reports/2026-10-29-excel-paste-marker-probe.md`。
- **长编号/前导零（`text_guard=1`）**：纯数字且（前导零 或 ≥16 位）才转文本；<16 位交给 Excel 当数值（15 位内不丢精度，`1E+15` 只是显示）。
- **剪贴板响应**：`table`/`text` 回 `text/plain; charset=utf-8`，`marker=html` 回 `text/html; charset=utf-8`（直接是 `<table>` 片段，**不塞 JSON**）；无 `Content-Disposition`，带 `X-Export-Rows/Cols/Chars`；错误分支在 `server._handle_export` 按 `target` 分流回纯文本，**不走 HTML 错误页**（否则前端 fetch 拿到整页 HTML）。
- **前端脚本位置**：剪贴板交互（`initExportClipboard`）在 `report._FOOTER_GLUE`，由 `initReportPage()` 幂等调用；**不得写进 `<main>` 里的弹窗 HTML**——无刷新换页是 innerHTML 替换，`<main>` 内脚本要靠 `_reinitAfterSwap` 重建才执行，写在那儿会漏绑 submit（2026-10-29 实测：HTML 模式没被拦截，浏览器直接打开了 `/export` 的响应）。
- **验收状态（2026-10-29）**：`http://IP` 下的 `execCommand` 路径用户已实测通过（HTML 模式可正常写入剪贴板）；**https 反代下的 `navigator.clipboard` 路径与 `="..."` 公式外壳的粘贴观感仍待实测**。撇号可见、HTML 失效有截图证据（`docs/compose/reports/2026-10-29-excel-paste-marker-probe.md`）。

## 写操作护栏（PH-05）

```text
report.allow_write 与 sql_contains_write(sql)
  → execute_report: PermissionError（缓存读之前）
  → export: 403
  → api: PermissionError → 403 WRITE_DENIED
  → 静态 .json 生成/hit 再拦一次（并集：权限判定 + 持久写判定，不是替换）
  → 允许时页面 WRITE_ALLOWED_BANNER
文案: report.WRITE_DENIED_MESSAGE / WRITE_ALLOWED_BANNER
执行失败错误引导: report._ERROR_GUIDES → error_guide(...) → render_sql_error_section(...)
```

**执行失败错误引导（2026-10-19，spec 确认稿 `2026-10-19-error-guide-edit-entry-confirm.html`）**：所有执行失败（含写拦截、连接池缺失、数据库错误码、预览）统一走 `render_sql_error_section(friendly, raw, report_id=..., error=e, guide_key=...)`，版式三段式「查询执行失败：发生了什么 / 可能原因 / 如何解决」+ 统一收尾句（【编辑】链接，`target=_blank`）+ 右侧 `.flash-actions` 里的「编辑报表」按钮 + `<details>` 折叠原始错误。文案字典 `_ERROR_GUIDES`（`{title, cause, fix}`，数字键**不自带 message**，主文案运行时取 `_DB_ERRNO_HINTS` 防两处漂移；`write_denied` 直接引用常量；`unknown` 兜底用 friendly）。`error_guide` 选择优先级：显式 `guide_key` > `PermissionError` → `write_denied` > `_error_errno()` 命中的数字词条 > `unknown`。`report_id<=0`（预览）不出入口。API/导出是 JSON/纯文本，仍只回 `WRITE_DENIED_MESSAGE` 常量，引导只在页面渲染层。**新增错误类型 = 加一条 `_ERROR_GUIDES` 词条（用户不懂程序，要给「最精准的解决方案」，不是只抛错误）。**

`sql_contains_write`：首词 SELECT/SHOW/DESC/EXPLAIN=读（**例外 `INTO OUTFILE`/`INTO DUMPFILE` 判写**）；首词 WITH 时只扫**写动词集** `_WITH_WRITE_VERBS`（**不含 `SET`**）且要求动词**后面不紧跟 `(`**（紧跟 `(` = `REPLACE()`/`INSERT()` 字符串函数，判读）——与 `sql_has_persistent_write` 共用 `_with_statement_has_write`，两函数对纯读 CTE 必须同结论；其余（含 `SET`、未知首词）从严当写。2026-10-19 修：报表 17（WITH 里含 `LENGTH(REPLACE(t.ancestors, ',', ''))`）曾被判写而拒执行。

**保存归一（表单层，三链路单点）**：`config_pages.reports._parse_report_form` 里 `allow_write = 用户勾选 if sql_contains_write(sql_query) else 0` —— 纯读报表永远落 0（开关对其空转，只会招出徽标噪音），含写时以用户勾选为准。add/edit/copy 共用本函数，`db.add_report/update_report` **不做**该判定（测试与脚本直调 db 的语义不变）。

**报表标识单一来源（2026-12-28）**：`render.build_report_badges_html`（API 摘要 `build_report_api_summary`）为 `/report` 与 `/config/reports` 两视图唯一标识逻辑；报表管理仅追加连接池/分页，报表中心有的不能少。顺序：写状态 → 定时 → 保活 → 缓存 → API。
- 写状态三态：只看「SQL 含写」×「allow_write」——纯读无写标 / 含写拒绝=黄「禁止写」/ 含写放行=红「写操作」；禁只看 allow_write 单值（旧「写护栏」曾误标 9/10 纯读报表）。
- 定时：仅启用中任务出黄「定时」（`config_pages/categories.py` 按 enabled 过滤）；旧 ⏰/♻ 图标 `build_schedule_flags_badge_html` 退役。保活：绿「保活」。
- 缓存（报表管理反向同步，带时间）：`缓存 {h}h` / `缓存 永久` / `不缓存`；卡片 `.badge`、列表 `.cfg-chip`。
- API：`🔌 {n} 个接口 ({n}启用 / {n}禁用)` + 明细 title，无接口 `—`。
门禁：`tests/test_report_badges_parity.py`（三视图逐字比对 + 变异 RED→GREEN）。

**写报表执行时质量检测（2026-12-24）**：`execute_report` 对含持久写语句报表的真实用户执行（非预览、非 `force_rebuild`）用 `execute_mysql_query_timed` 逐语句计时，记录 connect/各子表状态与错误到质量检测结果文件（`quality_check.record_runtime_check`）；不改变原事务/缓存语义。多子表主动检测按逐语句 `classify_sql_statement` 分类（read/session/write），详见 `docs/compose/spec/2026-12-24-report-quality-check-design.md`。

## 多结果集

`active_index` / `result` 切换 tab；`result_mode=all` 在 API 下为 JSON 数组，**CSV 不支持 → 400**。
多结果集报表的当前规则 JSON / 规则预设带 `"result": idx` 关联子表格（单结果集不写该键）；应用预设 302 重建 URL 时整段替换当前规则并切到关联子表格。

## 报表规则预设（`report_presets`）

报表页规则页签可把当前 `filters/sorts/columns/nested_filter/result` JSON 命名保存；保存/改名/删除/批量删除走 `POST /report/preset/save|rename|delete|delete-batch`（JSON 响应，仅改预设表，不跳转/不刷新/不改当前 URL 与规则）；应用走 `GET /report?id=N&apply_preset=ID` → `_report_url_with_rules` 302 用预设规则整体替换（唯一改变视图的动作）。`POST /report` 兼容动作 `save_preset|rename_preset|delete_preset|apply_preset`（前三者同样返回 JSON）。DAL 与级联见 04 卷，UI 结构见 06 卷。

## 预设 / 模板 / Markdown

- `preset_cases`：DEBUG 导入夹具；upsert 不删多余行。
- `json_template`：`{{data}}` 单结果 / `{{results}}` 全结果键集不同；校验须传 `keys`；`render_template` 同按 `keys` 拒绝键集外占位符。
- `markdown_render.render_markdown`：消毒 HTML 单一来源；mermaid 预提取；memo/描述共用；属性值须 HTML 转义。报表页 mermaid 须「页卡可见」时才渲染（隐藏容器里渲染会退化成空图并打 `data-processed`），失败模式见 `docs/compose/knowledge/06-ui-interactions.md`。
  - 渲染前 `_preprocess_src`：fenced code 原文不动；无配对闭合标签的 ASCII `<tag>`（如 SQL 占位符 `<id>`）转义为 `&lt;tag&gt;` 字面文本。
  - `_normalize_lists` 补列表边界：列表项前补空行、4+ 空格缩进压到顶格、顶格正文出现时结束列表；缩进 ≥4 的续行仍属于列表项。否则「正文 + 紧跟的 `- `/`1. `」与「列表项 + 紧跟的顶格正文」都是 lazy continuation：前者退化成文字，后者被吞进上一个 `<li>` 让两组列表粘连（2026-12-09「口径来源/前端列头」段根因）。
  - sanitize 错误恢复：void 标签在跳过态仍输出、结束标签向下找同名项并弹出其上未闭合项。根因（2026-12-09 报表备注 BUG）：`<id>` 被 markdown 当 raw HTML 透传且无 `</id>`，非法标签永久留在跳过栈，吞掉其后所有 `<br>`/`</p>`，表现为「后半段换行丢失 + 列表消失」。

## 调度排除 ≠ 嵌套筛选

`scheduler.exclusions`：`op` 大写 `AND/OR` + `children`；评估失败按**不排除**执行。与 `nested_filter`（`and/or` + `conditions`）结构不同，勿混用。

## transform 实现要点（有测试锁定）

- `_parse_numeric_or_date` 快速路径**必须含 `Decimal`**（MySQL `DECIMAL` 列返回 `decimal.Decimal`），并保留 `isfinite` 检查；`bool` 单独先判掉。
- `_try_float` 走 `int`/`float` 快速路径；**`bool` 不特判**（既有 `float(True)==1.0`）。
- `sort_rows` / `_ordered_by_column`：每个排序键**一趟**完成 None/数值/文本三分区；稳定排序与「从低优先级到高优先级」调用约定不变。
- `filter_rows`：**保持链式多趟，不要单趟化**（实测单趟化更慢）。
- **多值筛选必须合并为单条 alternation**（`_compile_alternation`，B5-1）：原「每单元格逐个 `any(rx.search(...))`」的 generator+多次正则开销大；合并后实测单值 2.5×、三值 3.7×（100k 行），结果严格等价。等价前提：`_segment_regex` 只产 `re.escape` 字面量与 `.*`，结构上**不含裸 `|`**。**禁止**改用 `str.lower() in`（Unicode 折叠语义与 `re.IGNORECASE` 有边界差异）。
- 排序分区语义：数值（含数值字符串）恒在文本之前（不随方向翻转）；`None` 恒最后；稳定排序——由 `tests/test_result_transform_perf.py` 钉死。

改这几处时先跑 characterization 测试确认绿，改完必须仍绿；错误模式是**静默换行序**。

## 派生态缓存（C-3，`report.CachedResult.derived`）

- L1/L2 缓存的是**全量未筛选未排序**数据，故每次请求都要重跑 filter+sort；`derived` 缓存「已筛选已排序的全量行」，键为 `(filters, sorts, nested_filter)` 规范化元组 + 结果集下标。
- **挂在 `CachedResult` 上而非独立全局缓存** → 零失效逻辑：L1 每次 `set` 新建对象，旧对象连同派生态一起回收；派生态绝不会比 L1 活得久。
- **分页切片不缓存**，每次现算（`O(page_size)`）；翻页只有 page 变 → 命中率高。
- **仅在 `not skip_cache_read` 时启用**：真持久写报表每轮数据都变、`force_rebuild` 是「先算后换」，复用派生态都会返回旧行序（`skip_cache_read` 由 `sql_has_persistent_write` 决定，会话级脚本与 CTE+函数名报表**恢复**复用）。
- LRU 上限 `_DERIVED_CACHE_MAX` 组合/报表；`derived` 绝不进序列化路径。

## 统一筛选 / 排序 / 输出语义（三处调用方一致，禁止单边修改）

- **值匹配表达式**：`result_transform.parse_filter_expr`（`*` 通配、英文逗号「或」、`\` 转义）；**筛选语法三件套**：改语法必须同改 `parse_filter_expr` + `filter_help` + `test_filter_help`。
- **嵌套筛选**：URL 参数 `nested_filter`（JSON），`validate_nested_filter` 校验。
- **全量输出护栏**：`max_rows` 与截断标记在报表页 / 导出 / API 必须行为一致。
- **审计页关键字**共用同一套匹配语义（`audit_page` / `audit_db`），改语义要全链路对齐测试。
- **分页/排序/筛选 URL 解析**在 `report.py`（`parse_filters` / `parse_sorts` / `parse_nested_filter` / `parse_result_index` / `parse_result_names` / `parse_freeze`）。
- **冻结列 `freeze=N`（Web 展示态，不影响导出/API 数据）**：`parse_freeze` 非负整数、越界 clamp 到当前显示列数、非法忽略；规则 JSON 用 `"freeze_cols": N`（`build_current_rules_dict` / `applyRulesJson` / `_report_url_with_rules` 应用预设时映射为 URL `freeze=N`）；`report.py` 各 URL 构造与隐藏域透传，`_handle_refresh_cache` 回跳保留。`build_table_header_html` 的排序链接与 `build_controls_bar_html` 分页/重建缓存/导出均带 `freeze`。
- 改任一处前先看本卷「transform 实现要点」与「派生态缓存」两节——这些函数上有测试锁定的优化，不可凭直觉重写。

## 易踩坑

1. **禁止**在 export/api 重写匹配语义。
2. `humanize_db_error` / `render_sql_error_section` 各只定义一次（B7 已去重，`tests/test_b7_dedup.py` 锁死）；改其中任一都要同步 `tests/test_trust_baseline.py` 与 `tests/test_error_guide.py` 的断言。
3. 截断在筛选**之前**——筛后 N 行 ≠ 导出 N 行。
4. 三端写护栏同文案同条件；导出必须传 `report_config` 给 `execute_report`，否则**全量输出护栏失效**。
5. 导出改走 `execute_report` 后会读写进程级 L1 缓存——写导出测试必须清 `report._query_cache`，否则读到别的用例的 mock 数据。
