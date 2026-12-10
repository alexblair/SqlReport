> 状态: 已实施（方案：服务端注入启用接口清单 + 浏览器端串行探测；用户 2026-12-10 确认确认稿，同日落生产）

# API 接口探针页（免登录）设计

> 关联知识库: [02-routing-auth.md](../knowledge/02-routing-auth.md) · [05-api.md](../knowledge/05-api.md) · [INDEX.md](../knowledge/INDEX.md)
> UI 确认稿: [2026-12-10-api-probe-confirm.html](./2026-12-10-api-probe-confirm.html)
> 用户裁决（2026-12-10）：① 接口列表由服务端自动生成（不是独立 HTML 手填）；② 401/403 判为「正常·仅连通」；③ 公开且正常接口提供「查看真实数据」按钮；④ 页面适配手机 / pad；⑤ 地址固定 `/api/checkall`（便于外网映射）；⑥ 做成系统外**完全独立页面**，去掉一切需登录/后台的元素，简单轻巧。

## 1 目标

给运维/对接方一个**免登录**页面，依次探测当前所有启用 API 的可用性，用颜色区分正常与异常；带鉴权接口因浏览器无凭据，只测连通性。

## 2 实现

| 层 | 位置 | 职责 |
|----|------|------|
| 路由 | `server.py` `ROUTES`: `GET ^/api/checkall$`（auth=否, db=是，**排在 `^/api/` 之前**） | 分发到 `_handle_api_probe` |
| 页面 | `api_probe.py` `build_page(conn)` | 输出**自包含 HTML**：内联 CSS/JS/令牌，无侧栏、无公共资产、无会话 Cookie |
| 清单 | `api_probe.collect_endpoints(conn)` | 只取 `enabled=1`；`auth` = 有启用 Key 或旧 `api_key` 非空 |
| 探测 | `_PROBE_JS`（浏览器端） | 串行 GET、状态分类、数据展开、响应式 |

- 接口清单注入 `<script type="application/json" id="probe-endpoints">`，`</` 转义；JS 内 `esc()` 后才写 `innerHTML`。
- 独立页：不依赖 `render`/`ui_assets`/侧栏/会话；外网检查者未登录也能完整加载与探测。
- 前缀三选一：`location.origin` / `https://alexblair.synology.me:999/` / 自定义（仅 http(s)）。完整地址 = 去尾斜杠前缀 + `url_path`，附 `_probe=时间戳`。
- 请求：`GET`、`credentials:'omit'`、`cache:'no-store'`、8s 超时；不经服务端代理。

## 3 状态判定（颜色）

| 状态 | 色 | 条件 |
|------|----|------|
| 正常 | 绿 | HTTP 200 + 有效数据（`data` 数组/数组/有效响应体），注明数据行数 |
| 正常·仅连通 | 蓝 | 401/403 且接口需鉴权——接口存活，浏览器无凭据 |
| 异常 | 红 | 网络失败/超时/跨域被拦/404/5xx/空响应/HTML 登录页/`ok:false`；详情写明原因 |
| 待检测 / 检测中 | 灰 / 紫 | 串行逐行更新 |

「查看数据」按钮只在**无需鉴权且状态为正常**时出现：展开本次检测实际收到的响应原文（>512KB 截断并提示），不二次请求；收起/展开可重复，PC 与移动端语义一致。

## 4 响应式（硬性 #25）

≤1024px 表格转卡片：同一套 DOM 与按钮，只变排列与触屏热区（查看数据按钮 42px 整行宽）。无换页态（单页无刷新交互），确认稿已覆盖首屏与重复开合。

## 5 依据与踩坑

- 依据优先级：用户当次指示 > 本 spec > 知识库分卷；历史设计图仅取证。
- 踩坑：`ensure_api_prefix` 入参是不含 `/api/` 的后缀，不能用于已带 `/api/` 的存储路径（会得到 `/api/api/...`，空串还抛异常）——清单里只补前导斜杠。
- 测试：`tests/test_api_probe.py`（路由注册、启用过滤与鉴权标记、页面注入与转义、JS `node --check`）。
