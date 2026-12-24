> 状态: 已实施（2026-12-24，含同日需求修订：代理集中配置）
> 关联知识库: [01-architecture.md](../knowledge/01-architecture.md) · [04-config-data.md](../knowledge/04-config-data.md) · [06-ui-interactions.md](../knowledge/06-ui-interactions.md) · [INDEX.md](../knowledge/INDEX.md)
> 取代关系: 本设计不取代既有 spec；与现有 MySQL 连接池设计并存，仅新增可选代理层。
> 交互确认素材: `docs/compose/spec/2026-12-24-mysql-proxy-confirm.html`

# MySQL 连接可选代理与集中代理配置设计

## 1 需求

现有 MySQL 数据源可能只能经由 HTTP / SOCKS 代理访问，且同一代理应被多个连接池复用：

1. 提供**集中代理配置**页面维护代理参数（名称、HTTP/SOCKS5、主机、端口、用户名、密码）；
2. 连接池只管理「是否启用代理」+「选择其中一个可用代理」，不再逐个填写代理参数；
3. 删除已被连接池选择的代理时，自动解除绑定（连接池保留并改为不使用代理）；
4. UI 可检测代理可用性（集中代理页/连接池页均可不落库测试），并可测试整条 MySQL 链路。

## 2 决策

| # | 决策 | 理由 |
|---|------|------|
| D1 | 新增 `proxies` 表集中保存代理；`connection_pools` 只存 `proxy_enabled` + `proxy_id` | 一次配置多处复用；池表单简化为勾选+下拉 |
| D2 | 保留旧内联 `proxy_*` 列仅作迁移兼容，不再从 UI/DAL 写入；迁移 19 建 `proxies` + `proxy_id`，旧内联配置按（类型/主机/端口/用户/密码）**去重**迁入并回填绑定，无效旧配置将 `proxy_enabled` 置 0 | 不丢失已配置数据；解决同一代理被重复配置问题 |
| D3 | `get_pool` / `get_all_pools` LEFT JOIN `proxies` 输出代理字段与 `proxy_name` | 连接层（`query_executor`）与列表/池键透明复用现有 `proxy_config_from_dict`/`proxy_signature`，无需散落查询 |
| D4 | `delete_proxy` 先 `UPDATE connection_pools SET proxy_id=NULL, proxy_enabled=0 WHERE proxy_id=?`，再删代理；flash 披露解绑连接池数 | 满足「代理删除自动解除绑定」，连接池保留且安全回退直连 |
| D5 | 支持 `http`（HTTP CONNECT，Basic 认证可选）与 `socks5`（无认证/用户名密码 RFC 1929；目标地址 IPv4/IPv6/域名）；`mysql_proxy.py` 只用标准库 | 覆盖「HTTP 或者 SOCK 代理」，不新增依赖 |
| D6 | 代理路径用纯 Python `MySQLConnection` 子类重写 `_get_connection()`；未启用代理保持原 `mysql.connector.connect(...)` | C 扩展不能换 socket；保持既有直连路径与 mock 兼容 |
| D7 | `proxy_signature()` 进入 `_pool_key` / `_config_pool_key` | 代理配置变化后不复用旧出口连接 |
| D8 | 集中代理页 `/config/proxies`（列表/新增/编辑/复制/移动/删除/测试）；`POST /config/proxies/test` 填目标走 `test_proxy`，留空走 `probe_proxy_service` | 管理入口集中；无目标也可先检测代理服务/认证 |
| D9 | 连接池表单 `proxy_enabled` checkbox + `proxy_id` 下拉；启用时必选有效代理；`/config/pools/test` 走所选代理，`/config/pools/test-proxy` 用所选代理测到池 host:port 的隧道 | 用户只需管理开关与选择；校验统一 `proxy_config_error` |
| D10 | `config_db[]` 条目继续支持内联 `proxy_*` 字段（app_config 入口，不改 UI） | 配置库本身在受限网络时也可走代理 |

## 3 数据与迁移

- `proxies`：`id, name UNIQUE, proxy_type, proxy_host, proxy_port, proxy_user, proxy_password, sort_order`。
- `connection_pools` 新增 `proxy_id INTEGER`（可空）；旧 `proxy_type/proxy_host/proxy_port/proxy_user/proxy_password` 列保留兼容。
- 同步三处：`config_db._SQLITE_SCHEMA` / `_MYSQL_SCHEMA`、双方幂等迁移 18+19、`tests/test_base.py` 及自建测试 DDL；迁移 19 建表/加列/去重迁移旧内联配置，幂等。

## 4 UI 交互

- **集中代理页 `/config/proxies`**：列表显示名称、类型+地址、认证（用户名/无认证）、关联连接池、操作（上移/下移/编辑/复制/删除）；新增/编辑表单含名称、类型、主机、端口、用户名、密码，以及「检测代理可用性」区（可选测试目标主机/端口 + 测试代理按钮，AJAX `/config/proxies/test`，结果原位显示）。
- **连接池页**：表单只显示「使用代理访问 MySQL」勾选项与「可用代理」下拉（选项显示 `名称（HTTP/SOCKS5 host:port）`，空态引导去 `/config/proxies/add`）；未勾选时代理区 `.hidden` 隐藏；保留测试代理/测试连接按钮，结果原位显示、不刷新页面。
- 代理密码永不回显；编辑/复制留空沿用已存密码；删除确认披露将自动解除绑定的连接池数量；连接池列表显示 `代理 {名称} · {类型} {host}:{port}` 徽标（仅启用且有绑定）。

## 5 安全

- 代理密码与数据库密码不回显、不进 flash、不进审计 `before/after_value`；池键中密码以 SHA-256 摘要参与签名。
- 代理错误只含状态码/回复码与主机端口，不输出凭据；代理主机/用户名/密码拒绝换行符注入 HTTP 头。

## 6 非目标

- 不实现 SOCKS4/SOCKS4a；不做代理链或全局默认代理；不为 `config_db` 增加网页入口；不修改 NGINX/缓存/查询语义。

## 7 验收

- L0：`tests/test_mysql_proxy.py`（HTTP/SOCKS5 握手、认证、拒绝、测试代理、池键/连接工厂）、`tests/test_pool_proxy.py`（集中代理 DAL/迁移 19 去重/自动解绑、`/config/proxies` CRUD/测试、连接池下拉绑定与测试路由）；
- L1：`tests.test_config`、`tests.test_db`、`tests.test_render`、`tests.test_ui_tokens`、`tests.test_trust_baseline`、`tests.test_mysql_mock`、`tests.test_mysql_pool`、`tests.test_b2_config_conn_reuse`、`tests.test_b9_moves`；
- L2：收尾全量 `python -m unittest discover -s tests/ -t .` 一次；`codegraph sync` 后 `pendingChanges` 全 0。
