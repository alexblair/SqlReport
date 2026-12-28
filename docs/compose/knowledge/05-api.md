# 报表即 API

## 入口

```text
handle_api_request(conn, path, method, headers, body, query_params, client_ip)
  → (status, body, headers)   # api_handler.py:55
```

- 前缀 `/api`（兼容无尾斜杠历史形态）；路由正则 `^/api/`
- GET / POST / OPTIONS；**不走 Session**

## 处理顺序（勿打乱）

1. 规范化 path，`_lookup_endpoint`（`url_path=? AND enabled=1`）
2. GET 且以 `.json` 结尾且原 path 未命中 → 剥后缀重查（`static_base`）
3. 无端点 → 404 + logging
4. OPTIONS → 204 + CORS（不跑业务鉴权体）
5. `_validate_api_key` → 401
6. POST Content-Type=json 且 body 非空解析失败 → 400；**空 body 回退预设**
7. 静态分支条件全满足 → `_handle_static_request`；否则 `_run_normal_api_request`
8. `logging.info("[API] ...")`

鉴权**始终在**静态分支之前；静态分支内**再拦写护栏**（防旧文件绕过）。

## API Key 鉴权（`_validate_api_key` :684）

```
_endpoint_valid_keys:
  表内 enabled=1 列表优先
  表有记录但全禁用 → 拒绝一切
  表无记录 → 回退 endpoint.api_key 旧列；旧列也空 → 公开放行
provided = Authorization: Bearer | ?api_key=
hmac.compare_digest 逐个比
```

Key 格式：`sk-` + `token_urlsafe(32)`。

## CORS（`_build_cors_headers` / `_get_cors_denial_reason`）

- `allowed_origins` **空 → 不设任何 CORS 头**（浏览器跨域被拦，≠允许全部）
- 含 `*` → `Allow-Origin: *` + `_CORS_BASE`
- 白名单：Origin 精确命中才回显；未命中 `{}`
- `_CORS_BASE`：Methods GET,POST,OPTIONS；Headers Content-Type,Authorization；Max-Age 86400
- 诊断审计：请求命中端点且携带 `Origin`、但 CORS 策略未放行时，`_log_cors_denied` 写入 `audit_logs.type=cors`（仅拦截；记录来源域名/IP/拦截原因及请求路径方法），用于排查跨域被拦截问题

## 查询与覆盖

| 来源 | 可覆盖 |
|------|--------|
| 端点预设 | filters/sorts/nested_filter/row_limit/columns/output_format… |
| POST body | filters/sorts/page/page_size/limit/columns/format |
| GET query | page/page_size/limit/format/columns |
| 请求 nested_filter | **优先于**预设；GET `query_params` 已由 `parse_qs` 解码一次，不得再 `unquote` |

- `fetch_all`：端点 `allow_fetch_all=0` 时忽略；开启页大小 `10**9`，`full:true`
- `refresh=1`：绕过 L1/L2 直查 MySQL
- `row_limit` 兼作默认 `page_size`（>0 则用，否则 20）
- 非法预设 nested_filter 运行期视为无（不阻断）

## 输出

| 模式 | 说明 |
|------|------|
| 默认 JSON | `{data,total,page,page_size,total_pages[,truncated][,full][,meta]}` |
| CSV | `rows_to_csv` QUOTE_MINIMAL + CRLF |
| result_mode=all | JSON 数组；**CSV → 400** |
| 模板 | `json_template.render_template`；失败 warning 回退默认 |
| 智能引号 | `serialize_smart_quotes` |
| 写拒绝 | 403 `WRITE_DENIED` |

## 静态 `.json` 缓存

```
GET xxx.json
  → resolve_file_path 防穿越
  → 报表有 pool
  → allow_write=0 且写 SQL → 回退普通链路 / 拒绝静态化（权限，沿用 sql_contains_write）
  → 或 报表 SQL 含**持久写** → 同样拒绝静态化（2026-10-05 并集追加：
    静态命中不执行任何语句，会让写被整个 TTL 短路；会话级脚本报表仍允许静态化）
  → try_read(config_version, ttl)
       hit → 200 + X-Static-Cache: hit
       miss → rebuild_static_endpoint_file → 原子落盘 → miss 头
```

- `config_version` = MD5(sql|pool|端点变换|smart_quote_flags|allow_all_output|max_rows)
- 端点无 `{{meta}}` 模板 → **版本化文件名** `*.v{ver8}.json` 判定
- 权限根：`{static_cache.dir}/api`（`file_permissions` 只管这里）
- 配置变更：`config_db._invalidate_api_static_cache*`
- 超期：调度器每 300s 扫描（`static_cache.is_expired`，判定口径与 `try_read` 共用），对公开端点 `static_cache.invalidate` 删稳定+版本文件；NGINX 静态优先规则落空后回源，由首次访问按 miss 重建。受鉴权保护端点跳过（回源 401，改走保活重建）。详见 `docs/compose/spec/2026-12-15-static-cache-expiry-sweep-design.md`
- NGINX 的 `try_files $uri @backend` 只按文件是否存在直出，不判 TTL/版本、忽略 query string；所以代理路径下应用日志只在「回源重建」那次出现

## 日志双轨

| 符号 | 落点 |
|------|------|
| `api_handler._log_api_call` | 仅 `logging.info` |
| `server._log_api_call` | 审计库 `type=api`，`session_user=api_key:...|anonymous` |

补充：`api_handler._log_cors_denied` 在 CORS 策略拦截时写审计库 `type=cors`（诊断用途，仅拦截不记通过）。

## 管理 UI

- 报表编辑：端点表单 / Key 管理（**Key 区必须在主 form 外**）
- 独立页 `/config/api-endpoints`（R2-D：page-head+新建按钮；列表 `div.api-row` 主行+`api-more` 展开区，收全量/静态 URL 与说明）
  - 「+ 新建接口」旁的**关联报表下拉**决定进入哪张报表的新增表单（`localStorage.sr_new_api_report_id` 记忆上次选择），不再写死首张报表
- 端点表单「关联报表」下拉（新增/编辑共用）：切换先 `confirm` 警示配置丢失，确认后仅 GET 重新载入（新增→目标报表 new，编辑→目标报表 edit），**未点「保存」/「保存并关闭」前不落库**
  - 编辑态路径报表 ≠ 接口当前 `report_id` 即视为「切换待保存」：按新报表重置报表相关配置（`columns/filters/sorts/nested_filter/result_mode/result_index/json_template`），保留身份（id/name/url_path）与通用设置；切回原报表则恢复原配置
  - 保存以表单 `report_id` 为准：`handle_api_endpoint_add` 直接按目标报表新建；`handle_api_endpoint_edit` 通过 `update_api_endpoint(report_id=…)` 迁移归属（`report_id` 属缓存影响字段，触发静态缓存失效）
  - 切换未保存时「真实数据预览」按表单 `report_id` 执行（`original_report_id` 仅用于归属校验），同样不落库；Key 区仍按接口当前归属报表投递
- 报表详情「接口」页签（R2-D 组2b）：`build_api_urls_section_html` **委托** `build_api_endpoints_list_html(return_to=…, desc_full=True, wrap_section=False)`，与列表页同一实现，toggle 回跳默认 `/report?id=N`
- 存储 URL 一律 `/api/` 前缀（`_normalize_api_url_path`）

## 探针页（`/api/checkall`，免登录独立页）

- 路由：GET `/api/checkall`（**必须排在 `^/api/` 通配之前**），`needs_auth=False`、`needs_db=True`，`_handle_api_probe` → `api_probe.build_page(conn)`。
- **完全独立页面**：不调用 `render_page_header/footer`，无侧栏/导航/账户/公共 CSS-JS/Cookie；自带内联 CSS/JS 与全部设计令牌，可脱离后台会话部署到外网——未登录的可用性检查不会因后台组件取不到数据而受影响。
- `collect_endpoints(conn)` 只取 `enabled=1`；`auth` 判定 = 有启用 Key 记录或旧 `api_key` 列非空（对齐 `_endpoint_valid_keys`：`表有记录全禁用 → 拒绝`，故禁用 Key 不算公开）。`url_path` 存储层已是 `/api/...`，这里只补历史数据的前导斜杠——**禁再调 `ensure_api_prefix`**（它以「无 /api/ 后缀」为入参，会得到 `/api/api/...`）。
- 接口清单注入 `<script type="application/json" id="probe-endpoints">`（`</` 转义防提前闭合）；JS 内接口名/路径先 `esc()` 再进 `innerHTML`。
- 浏览器端**串行** GET：`credentials:'omit'`、`cache:'no-store'`、`_probe=时间戳` 防缓存，8s `AbortController` 超时；无服务端代理，跨域失败按「异常」呈现。
- 判定：200 + 有效数据 = **正常（绿）**，仅公开接口出现「查看数据」按钮（展示本次响应原文，>512KB 截断）；401/403 = **正常·仅连通（蓝）**（仅鉴权接口）；连不上/超时/跨域/404/5xx/空响应/HTML 登录页/`ok:false` = **异常（红）**，详情写明原因。
- 响应式：≤1024px 表格→卡片，同一 DOM、同一按钮与展开语义（硬性 #25）。
- 依据：spec `docs/compose/spec/2026-12-10-api-probe-design.md`，确认稿 `docs/compose/spec/2026-12-10-api-probe-confirm.html`。

## 易踩坑

1. 无 Key 记录+旧列空 = 公开 ≠ 表有记录全禁用
2. 改端点影响字段必须失效静态缓存
3. Key 比较禁止 `==`
4. `.json` 剥离防端点 URL 本身以 `.json` 结尾误伤
5. patch 日志时分清两套 `_log_api_call`

---
最后核对：explore-1 报告 + api_handler 源码
