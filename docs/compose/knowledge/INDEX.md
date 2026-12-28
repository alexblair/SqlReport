# 模块地图 · 路由 · 页面 · 共享语义

> 现状事实（模块 / 路由 / 页面 / 共享语义）的唯一索引。**不是任务查证入口**——新任务先看 `docs/compose/spec/` 最新生效 spec，「该读哪一卷 / 改完必更新哪一卷」看仓库根 `AGENTS.md` §0。
> 函数、行号、调用链一律以 `codegraph`（硬性 #18）与源码为准，本卷只留路由与约定。

## 1. 模块职责表

单包扁平布局，**无 monorepo**，入口只有 `server.py`。

| 模块 | 职责 |
|------|------|
| `server.py` | HTTP 入口、`ROUTES`、鉴权中间件、vendor 静态 |
| `config.py` | `/config*` 路由解析、跨实体共享助手、表单入口分发；**页面与 CRUD 实现已拆到 `config_pages/`**（branding/users/pools/categories/scheduler/api_endpoints/reports），`config.py` 末尾再导出以保持 139 个符号名兼容 |
| `config_pages/` | 按实体的配置页实现（B9-2 拆分，含 pools/proxies/users/reports/categories/scheduler/api_endpoints/branding）；调用期取共享助手 |
| `config_db.py` | 配置库 DAL、双引擎 schema/迁移 |
| `db.py` | 兼容转发层（仅 re-export；新代码直连 `config_db`/`query_executor`） |
| `report.py` | 报表页、分页排序筛选 URL 解析、`execute_report` |
| `result_transform.py` | **纯函数**筛选/排序/列选择（页/导出/API/预设共用） |
| `filter_help.py` | 筛选语法帮助文案单一来源 |
| `export.py` | CSV/JSON/ZIP 导出 + 剪贴板出口（`target` 取 table / text，TSV 或原文） |
| `api_handler.py` | `/api/*`、Key、CORS、静态 `.json`、预设/模板 |
| `api_probe.py` | `/api/checkall` 免登录独立探针页：注入启用接口清单 + 浏览器端串行探测/数据展开 |
| `query_executor.py` | MySQL 事务多语句、有界连接池、`sql_contains_write` / `sql_has_persistent_write` |
| `mysql_proxy.py` | HTTP CONNECT / SOCKS5 代理隧道、集中代理配置校验/签名、代理路径纯 Python MySQL 连接、`test_proxy` / `probe_proxy_service` 可用性检测 |
| `render.py` | **全站 UI 单一来源**（`build_*`/图标辅助/页壳）；CSS/JS 大常量已外移到 `ui_assets.py`（B9-1），`render._X` 名字仍可用 |
| `ui_assets.py` | 七个 UI 静态字串常量（BASE_CSS/COMMON_CSS/MD_CSS/3 个 JS/EXCL_EDITOR_JS）；纯字面量容器，**不得加逻辑** |
| `quality_check.py` | 质量检测核心：逐语句/子表计时与状态、含写语句报表整份排除与执行时记录、规则范围解析、后台队列 |
| `quality_store.py` | 质量检测结果文件存储（JSON、原子写、列表、按天清理、不使用 SQLite） |
| `quality_page.py` | `/quality` 质量检测中心：运行记录/详情、规则、设置、执行时检测 |
| `redis_cache.py` | L2 Redis 快照、分布式锁 |
| `static_cache.py` | API `.json` 静态文件缓存 |
| `scheduler.py` | 进程内定时任务线程 |
| `auth.py` | PBKDF2 密码、Session、登录限流 |
| `audit_db.py` / `audit_page.py` | 审计库与审计页（含 CORS 拦截诊断日志） |
| `branding.py` | 站点标识 / favicon（实例本地 SQLite） |
| `app_config.py` | `app_config.json` + DEBUG 深合并 |
| `preset_cases.py` / `json_template.py` | 预设导入、API JSON 模板 |
| `markdown_render.py` | 备注等 Markdown → HTML（含 mermaid） |
| `file_permissions.py` | 产出文件属主/权限 |

## 2. 路由总表（`server.py` `ROUTES`，顺序首次匹配）

| 方法 | 模式 | auth | db | handler |
|------|------|------|----|---------|
| GET | `^/favicon\.ico$` | 否 | 否 | `_handle_favicon` |
| GET/POST | `^/login$` | 否 | 否 | 登录页/提交 |
| GET | `^/health$` | 否 | 否 | `_handle_health` |
| GET | `^/api/checkall$` | **否** | 是 | `_handle_api_probe` → `api_probe.build_page`（须先于 `^/api/`） |
| GET | `^/?$` | 是 | 否 | 首页 → `/report` |
| GET | `^/logout$` | 是 | 否 | `_handle_logout` |
| GET/POST | `^/config/api-endpoints$` | 是 | 是 | 独立 API 管理页 |
| GET | `^/config/reports$` | 是 | 是 | 报表列表 |
| POST | `^/config/reports/memo-preview$` | 是 | 否 | 备注 Markdown 预览 |
| POST | `^/config/api-endpoints/description-preview$` | 是 | 否 | 接口说明预览 |
| GET | `^/config/categories$` | 是 | 是 | 分类页 |
| POST | `^/config/site-branding$` | 是 | 是 | 品牌保存 |
| * | `^/config($|/)` | 是 | 是 | `_handle_config` → `config.handle_request`（含调度/池/用户子页） |
| * | `^/report($|/)` | 是 | 是 | `_handle_report` → `report.handle_request` |
| * | `^/export($|/)` | 是 | 是 | `_handle_export` → `export.handle_export` |
| * | `^/quality($\|/)` | 是 | 是 | `_handle_quality` → `quality_page.handle_request` |
| * | `^/api/` | **否** | 是 | `_handle_api` → `api_handler.handle_api_request` |
| * | `^/audit($|/)` | 是 | **否** | `_handle_audit` → `audit_page` |

- 静态：`/static/vendor/<name@ver>/<file>` 白名单直出（无鉴权）+ 扩展名 MIME 白名单。
- 新 URL **必须**进 `ROUTES`，注意与更宽正则（如 `/config($|/)`）的先后。

## 3. 页面地图（用户可见 · UI v2 重构后）

| 路径 | 内容 |
|------|------|
| `/login` | 登录；失败限流 5 次/5 分钟；过期提示 + `next` 白名单 |
| `/` | 302 → `/report` |
| `/report`（无 id） | **报表中心**：搜索 + 最近查看 + 左分类树 + 右报表卡片 |
| `/report?id=` | 报表详情：五页签（数据/规则/接口/调试/备注）；数据页独立快筛行、多结果集 segment、分页恒显；规则双卡+规则预设卡（保存/应用/改名/删除）、调试磁贴、备注卡片；字段设置（独立工作区：已显示列带首行数据 + 未显示字段墙）/排序抽屉、导出对话框、缓存状态行、护栏横幅 |
| `/report/preview` | POST 预览未保存 SQL |
| `/export?id=N` | CSV/JSON/ZIP 导出 + 剪贴板 `target=table` / `target=text`（详情页导出对话框发起） |
| `/config` | 概览仪表盘：统计磁贴、快捷入口、系统状态/导入演示数据（DEBUG）、站点标识独立行、首部署引导 |
| `/config/proxies*` | **集中代理配置**列表/表单：名称、HTTP/SOCKS5、主机/端口/账号/密码；复制/移动/删除（删除自动解绑连接池并披露数量）、测试代理（可选目标；支持 `/config/proxies/test`） |
| `/config/pools*` | 连接池**独立列表页** + 表单（含「关联报表」＝渲染层按 pool_id 分组，不改 DB；只选择是否启用代理 + 下拉绑定集中代理、测试连接/测试代理/复制/移动/破坏半径披露；列表代理徽标） |
| `/config/users*` | 用户**独立列表页** + 表单（users 表无 role 字段，按平权管理员实义渲染；会话清理/禁删自身） |
| `/config/reports*` | 报表配置：搜索 + 左分类树右报表表 + 批量条 + 列表/卡片双视图开关（localStorage 记忆，两视图共享勾选） |
| `/config/reports/add\|{id}/edit\|copy` | 分区表单（基础/SQL/缓存与护栏/调度与保活）+ sticky 保存底栏；表单下接口列表联动 |
| `/config/api-endpoints` | API 列表（统计 + 关联报表下拉 + 新建；主行 + 展开区卡片、路径徽标）+ 端点表单分区 + Key 区（表单内含「关联报表」切换下拉，二次确认后 GET 重载、保存前不落库） |
| `/config/scheduler` | 定时任务**列表主导**：7 列单表，**无第二张执行表**（历史到审计日志查询）；全局停用横幅 |
| `/config/scheduler/new`、`/{id}/edit` | 任务独立表单页（`?edit=N` 兼容；`?report_id=N` 仅新建生效）；排除规则可视化树 + 源码 JSON 模式 |
| `/config/categories` | 重定向 `/config/reports#sec-categories` |
| `/config/site-branding` | 站点标识 POST |
| `/quality` | 质量检测中心：运行记录/详情（报表展开子表/语句）、检测规则、检测设置、执行时检测 |
| `/quality/report?id=N` | 单报表质量检测结果页（GET 只读查看最近结果/历史；显式「开始检测/重新检测」才触发新运行；写报表仅看执行时记录） |
| `/audit` | 审计日志：导出/清理 + 统一筛选条与表格（裸排无 card） |
| `/health` | JSON 健康检查 |
| `/api/checkall` | **免登录独立 API 探针**（零侧栏/零公共资产，可外网部署）：前缀三选一 + 串行检测启用接口 + 状态色标 + 公开正常接口「查看数据」；≤1024px 切卡片布局 |
| `/api/...` | 数据 API；`...json` 静态变体 |
| `/favicon.ico` | branding 三模式 |

## 4. 共享语义（改一处必须全链路对齐）

| 语义 | 单一来源 | 调用方 |
|------|----------|--------|
| 筛选值匹配 | `result_transform.parse_filter_expr` | report / export / api / audit |
| 嵌套筛选 | `parse_nested_filter` + `validate_nested_filter` | report / export / api |
| 排序/列选择 | `sort_rows` / `select_columns` | report / export / api |
| 冻结列展示态 | `report.parse_freeze` + `render.build_table_header_html(freeze_param)` + `ui_assets.py` `#reportDataTable .frozen` | report（`freeze=N` / 规则 JSON `freeze_cols`） |
| 筛选帮助文案 | `filter_help.py`（普通筛选 + 嵌套「值怎么写」三层；日期解析 JS `nfHelpResolve` 与 `result_transform.resolve_expression` 同语义） | report / audit |
| 写护栏文案 | `report.WRITE_DENIED_MESSAGE` 等 | report / export / api / config 编辑 |
| MySQL 集中代理与隧道 | `mysql_proxy.py`（`proxy_config_from_row` / `proxy_config_error` / `proxy_signature` / `open_proxy_tunnel` / `test_proxy` / `probe_proxy_service` / `connect_with_proxy`） | `config_pages/proxies`、`config_pages/pools`、`query_executor`、`config_db` 条目 |
| 执行失败错误引导 | `report._ERROR_GUIDES` → `error_guide` → `render_sql_error_section`（三段式 + 【编辑】入口） | report 页面所有失败出口；新增错误类型时补词条 |
| 质量检测阈值与子表判定 | `config_db.resolve_quality_thresholds`（动态默认/连接池覆盖）、`query_executor.classify_sql_statement` / `execute_mysql_query_timed` | quality_check / quality_page / report 执行时记录 / pools 表单 |
| 质量检测结果存储 | `quality_store`（JSON 文件、原子写、按天清理；不写配置库/不使用 SQLite） | quality_check / quality_page |
| allow_write 保存归一 | `config_pages.reports._parse_report_form`（纯读强制 0，含写以勾选为准） | config add/edit/copy 三链路 |
| 报表标识与 API 摘要 | `render.build_report_badges_html` + `build_report_api_summary`（两页共用；无接口不渲染 API 徽标，有接口显示「🔌 N 个接口」+ 悬浮明细） | report 报表中心 / render 报表管理列表与卡片 |
| 缓存保活触发与 0 语义 | `scheduler.run_keepalive_tick` + `snapshot_remaining_ttl`（需 keepalive_enabled=1、ahead>0、启用定时任务、prefer_cache=1、TTL>0、Redis 可用；`ahead=0` = 不触发，非到期后重建）；编辑页文案 `config_pages/reports.py`、批量 `config.handle_batch_cache` / `config_db.batch_update_report_keepalive` | 报表编辑页 / 报表列表批量条 / 调度器 |
| 报表标识（统一） | `render.build_report_badges_html` + `build_report_api_summary`：写状态三态 / 定时 / 保活 / 缓存带时间 / API 摘要，固定顺序；报表管理额外追加连接池/分页 | `/report` 报表中心卡片 + `/config/reports` 列表与卡片视图 |
| 用户可见术语（缓存/品牌等） | `docs/compose/spec/ui-redesign-visual-spec.md` §5 术语表 | render 缓存徽标/横幅、标题 |
| 全量输出护栏 | `allow_all_output` + `max_rows` | report / export / api |
| 静态缓存生成文件判定 / 失效 | `static_cache.resolve_generation_file`（`try_read` 与 `is_expired` 共用）→ `static_cache.invalidate`（删稳定 + 全部 `.v*.json`）；调度器 300s 扫描只处理公开端点 | api_handler / scheduler / NGINX 静态优先回源 |
| 页面骨架/CSS/JS | `render.render_page_header/footer`、`_NAV_GROUPS`（侧栏三态收缩 + `set_request_user`）、`_BASE/_COMMON_*`（设计令牌）；hash 含 CSS+JS | 全站 |
| 表单 flash/302 模式 | 各 `handle_*` 返回 `(code, url, headers)` | config / report |

## 5. 审计 type（速查）

| type | 谁写 | 说明 |
|------|------|------|
| `operation` | auth / config CRUD / 部分调度 | 配置与登录类 |
| `web_access` | `server._log_web_access` | 已登录页面访问 |
| `api` | `server._log_api_call` | API 调用（≠ api_handler 内 logging） |
| `scheduler` | `record_operation(log_type=…)` | 定时任务链 |
| `cors` | `api_handler._log_cors_denied` | API 请求命中端点但 CORS 策略未放行时的拦截诊断（仅记录被拦截，记录来源域名/IP/原因） |

## 6. 路由处理链速查

`server._handle`：路径归一 + `/static/vendor` 白名单 → `ROUTES` 首次匹配 → `needs_auth`（session / 302 login）→ `needs_db`（`get_config_db`，audit 除外）→ 各 `handle_*` → `_send_html` / `_send_redirect`（刷新 Session Cookie）→ `_log_web_access` / `_log_api_call`。细节见 `02-routing-auth.md`。

## 7. 索引与检索

读/分析代码**强制先走 `codegraph`**，查不到才降级 grep/read（硬性 #18）；改完 `.py`/`.js`/`.mjs` **必须 `codegraph sync`**（硬性 #19）。命令表、降级白名单、实测坑见 `09-agent-workflow.md`；`.codegraph/` 已 gitignore，当前计数见 `README.md`。

**跨会话记忆**：仓库根 `MEMORY.md`（Rules + Discovered），每轮开工前必读；不属分卷。
