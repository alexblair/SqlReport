# 2026-12-28 report?id=2 线上 4 秒刷新性能分析（含 FRPC 代理链路）

> 性质：只读诊断分析，未改生产代码/数据；临时探针脚本位于 `/tmp/opencode`，用完即弃。

## 1. 结论摘要（含 2026-12-28 09:20 根因修正）

- **4 秒的主因是 7826 行 × 35 列（≈2.5 MB）结果集经 FRPC/SOCKS5 链路回传约 2.0 秒**；借助 `EXPLAIN ANALYZE` 与非缓冲游标（`buffered=False`）拆分证实：**MySQL 服务端执行仅 47–50 ms（高负载样本 187 ms）**，此前「SQL 服务端执行约 2.0 秒」是把 `buffered=True` 的客户端收包时间误算进了 `cur.execute()`，特此更正。
- 有效传输带宽约 **2.2 MB/s**（1 MB/1000 行样本 455 ms；100 KB/1000 行样本 42 ms）；改用 C 扩展 `CMySQLConnection`（经本机 TCP→SOCKS5 转发器）也仅从 2072 ms 降到 1785 ms（约 14%），说明瓶颈在链路带宽/中继开销而非纯 Python 解码。
- 代理链路（本机 SOCKS5 → FRPC STCP → frps 中继 → ZJJTOFFICE → 阿里云 RDS）冷建连 **68–70 ms**、池化后探活 **10 ms**；`frpc.toml` 已启用 `transport.useCompression = true`，压缩不是缺失项。
- 其余时间主要在 **5.6 MB Redis 快照序列化/读写（145 ms 写 + 132 ms 读反序列化）**、HTML 渲染（15–55 ms）、约 0.3 MB 响应体经 nginx/公网传输与浏览器解析。
- 缓存命中时生产服务实测 **60–86 ms**；问题只发生在缓存未命中或点击「重建缓存」的强制重建路径。
- 因此下面两项 SQL 改写（字典 join 合并、`out_change` 预聚合）属于**毫秒级**清理，不是秒级提速；真正的大头是缩减结果集体积或绕开/加速 FRP 传输。

## 2. 完整链路与实测分段

配置来源（本地开发配置库 `sqlreport_config` 与线上一致）：报表 #2「完整的订单详情_排除交易关闭36_基座表」→ 连接池 #1「咸渔台只读-online」`rm-bp1p025cg7h3px72b.mysql.rds.aliyuncs.com:3306` / `online_project_sywz` / `sywz_online_read`，启用代理 → 代理 #2「浙江建投台式机」SOCKS5 `127.0.0.1:6016`；`prefer_cache=1`、`cache_ttl_hours=24`、`default_page_size=20`、`allow_all_output=1`、`max_rows=100000`。

```text
浏览器 → nginx(/alexblair/windir/nginx/conf/alexblair_synology_me_999.web.daynote.on.conf
                + /alexblair/windir/api/web-report-8101.conf)
       → 生产服务 127.0.0.1:8101 (server.py:443 _handle)
       → 配置库池 _connect_mysql_config (query_executor.py:349) + 认证复用 self._req_conn (server.py:474)
       → report.py:3497 handle_request → report.py:2481 render_report_page
       → report.py:1848 execute_report(..., read_timeout=30)
       → 缓存判定/失效 (report.py:1898-1951)
       → query_executor.py:596 create_mysql_connection → mysql_proxy.py:450 connect_with_proxy
       → 本机 127.0.0.1:6016 (frpc visitor-ZJJTOFFICE_zwww_sock5-6016)
       → frps 192.168.199.4:12306 (STCP 中继；conf/frps.toml tcpMux=true, maxPoolCount=5)
       → ZJJTOFFICE frpc (115.238.59.242) → SOCKS5 → 阿里云 RDS
       → query_executor.py:1028 execute_mysql_query → 7826 行 × 35 列
       → Redis 快照 5.6 MB 回填 + L1 QueryCache → report.py:2582 _build_report_html (288-321 KB)
```

实测（2026-12-28 09:03–09:05，本仓库 `venv` 通过线上只读账号 + 本机 6016 代理测得）：

| 分段 | 实测值 | 说明 |
|---|---|---|
| 冷建连（SOCKS5 + FRP + MySQL 握手） | 68.3 / 69.6 ms | `mysql_proxy.py:353 open_proxy_tunnel` |
| 池化热连接（借出探活 `ping`） | 10.1 / 10.9 ms | `query_executor.py:466 _is_alive`，即单轮代理 RTT 约 10 ms |
| `cur.execute`（`buffered=True`，含客户端收包） | 1937.8 / 1973.5 / 2017.2 ms | 曾误判为「服务端执行」，实为服务端执行 + 全量收包 |
| `EXPLAIN ANALYZE` 服务端实际执行（顶层算子） | 187 ms（高载） / 47–50 ms（`buffered=False` 拆分） | SQL 执行不是主瓶颈 |
| `cur.fetchall`（`buffered=False`，真正的 FRP 回传 7826×35 ≈ 2.5 MB） | 1968.2 / 2200.5 ms | **主瓶颈**；纯 Python 驱动 ≈2072 ms、C 扩展 ≈1785 ms |
| 完整 `report.handle_request` 冷链路（禁用 Redis 防污染） | 2165.1 / 2331.1 ms | `_build_report_html` 54.9 / 21.2 ms；命中 L1 仅 22.1 ms |
| Redis 快照序列化 / 反序列化 | 144.8 / 131.6 ms | 5,603,935 字节，不含 Redis SET/GET 网络耗时 |
| 生产 HTTP `/report?id=2`（8101，缓存命中） | 60–86 ms | 首次由 Redis 回填 L1 时 312 ms；响应体 288–321 KB |

合成：~2.0 s 结果回传 + 0.05–0.19 s SQL + 0.07 s 冷建连 + 0.15 s Redis 写 + 渲染/公网/浏览器 ≈ 3.5–4.2 s，与 UI 上「4 秒左右」吻合。

## 3. SQL 执行计划（EXPLAIN / EXPLAIN ANALYZE 证据）

`EXPLAIN` 主查询共 19 行，其中 11 处 `type=ALL` 全表扫描、2 处 `Using temporary`、多次 `Using join buffer (hash join)`；但 `EXPLAIN ANALYZE` 显示总执行仅 47–187 ms，主要算子实际耗时如下：

- `t_store_order t`：ALL，约 3704 行，`Using where`（`status NOT IN(36)` 无索引）
- `t_store_order_product tp`：ALL，约 8665 行，hash join（关联键 `store_order_id` 无索引）
- `t_sell_order so`：ALL，约 3725 行，hash join（`store_order_no` 无索引）
- `oc`（`t_order_out_product_num_change`）派生表：ALL，约 1701 行，`Using temporary`（`GROUP BY order_no`）
- `bamu_sys_dict` 被 5 次独立 ALL 扫描（每次约 440 行，5 个字典维度各自 hash join）
- `d_buyer` 派生表内 `t_disposer t`：ALL，约 1780 行
- 无 `LIMIT`，最终返回 7826 行 × 35 列（原始文本约 2.5 MB，JSON 快照 5.6 MB）

## 4. FRPC 代理链路评估

- **已做连接复用**：`query_executor.py` 用户查询池 + 配置库池保活底层 raw 连接，走代理时 `_ProxyMySQLSocket.open_connection` 建成的 SOCKS5/STCP 隧道随连接一并复用；因此冷建连仅 ~69 ms，后续仅 ~10 ms ping。上一个 session 关注的「链接复用是否 FRPC 可实现」在应用层已落地，FRPC 自身只做 TCP 流转发。
- **FRP 侧实测证据**：`/alexblair/windir/softwares/frp/conf/log/frpc-VM-UBT.log` 在 09:03–09:05 有 `visitor-ZJJTOFFICE_zwww_sock5-6016` 新建 STCP 连接记录；`/alexblair/windir/softwares/frp/conf/log/frps-HYROOT.log`（截至 08:51 的同步片段）显示该代理存在大量短连接（~60 ms 间隔 `get a user connection` → `join connections closed`），说明并发/短连接场景会频繁申请工作连接。
- **FRPS 配置**：`/alexblair/windir/softwares/frp/conf/frps.toml` 仅单端口 12306、`transport.tcpMux=true`、`transport.maxPoolCount=5`、TLS 强制关闭、`log.level=debug`（400 MB 级日志，既有磁盘写入开销）。
- 结论：FRP 传输 2.5 MB 结果集耗时 ~2 秒是主瓶颈；`transport.useCompression = true` 已在 `/alexblair/windir/softwares/frp/conf/dist/ZJJTOFFICE/frpc.toml:39` 开启。多用户并发时仍需防止工作连接反复新建与排队（应用端 `query_executor.py:446 _POOL_MAX_SIZE=8`，`server.py:1123 ThreadingHTTPServer` listen backlog 默认 5）。

## 5. 提升建议（按修正后的收益排序，待确认后再实施）

### P0 — 缩减结果集体积 / 传输路径（预计省 1.0–2.0 s）
1. 若业务允许，给报表 #2 加时间范围或 `LIMIT` 分批，或裁剪 35 列中的冗余列（例如重复计算的「动态物资款（基于出库）」与「订单物资款」、空列 `"" a`），直接减少经 FRP 回传的 2.5 MB 与 5.6 MB Redis 快照。
2. 评估把 SqlReport（或只读实例）部署到能直连 RDS 的主机上，或换更短链路（如 `xtcp` 点对点），绕开「本机→frps→ZJJTOFFICE→RDS」的 ~2.2 MB/s 瓶颈；纯换 C 扩展仅省约 14%。
3. SQL 索引与第 6 节两项改写合计为**毫秒级**收益，作为 SQL 清理项而非秒级提速手段。

### P0' — SQL 清理（毫秒级，详见第 6 节）
1. 字典 join 合并 / 应用层字典缓存：省约 1–2 ms 扫描（5×440 行 → 163 行一次取数）。
2. `out_change` 改用已建索引的 `store_order_id` 或预聚合：省约 3–5 ms 临时表物化。
3. 其余索引（`t_store_order`、`t_store_order_product`、`t_sell_order`）可降 hash join CPU，但服务端总执行仅 47–187 ms，上限有限。

### P1 — 缓存与页面（预计再省 0.2–0.6 s）
1. 保持 `prefer_cache=1` + 24h TTL，用已有定时任务 refresh-ahead（`force_rebuild`「先算后换」）在后台刷新大报表，用户请求只吃热缓存（60–86 ms）；避免频繁点「重建缓存」。
2. 评估对 5.6 MB Redis 快照启用压缩（如 zlib/lz4）或减少缓存列，降低序列化 145 ms + 反序列化 132 ms + 网络写入；需实测 CPU/耗时权衡。
3. 页面响应体 288–321 KB（表格行约 60 KB，其余为内联 JS/CSS/示例数据与控件），可评估瘦身以降低公网传输与浏览器解析耗时。

### P2 — FRP / 并发层（预计省 30–150 ms，不作为主攻）
1. 保持应用侧连接池复用；关注 `_POOL_MAX_SIZE=8` 与 `transport.maxPoolCount=5` 的配比，并发高时适当上调 frps 工作连接池上限，降低 STCP 工作连接反复新建。
2. 若 ZJJTOFFICE 到 frps 链路稳定（当前单轮 RTT 约 10 ms），可评估 `xtcp` 点对点直连省去 frps 中继一跳，须测试 NAT 穿透与失败回退 stcp。
3. `ThreadingHTTPServer.request_queue_size`（默认 5）在并发重建时可能排队，可适度上调。
4. `frps.toml` 当前 `log.level=debug` 产生 400 MB/日级日志，稳定性确认后可降为 `info` 减少磁盘 IO。

### P3 — 可观测性
- 现有 `report.py:2027` 的 `runtime_capture` 只对写报表记录 `connect_ms` + 逐语句 `exec_ms`；建议为读报表慢路径补一段可选分段计时日志（`connect_ms` / `execute_ms` / `fetch_ms` / `redis_ms` / `render_ms`），后续 4 秒问题可直接从日志归因。

## 6. P0' 两项详解（基于线上只读库实测）

### 6.1 5 个字典 join 合并 / 应用层字典缓存

现状：主查询对 `bamu_sys_dict` 做了 5 次独立 `LEFT JOIN`（别名 `d_order_status`、`d_order_process_status`、`d_disposal_level`、`dcat`、`d_material_unit`），`EXPLAIN` 中 5 行 `type=ALL`（每次 440 行 + `Using where; Using join buffer (hash join)`），`EXPLAIN ANALYZE` 每次扫描实际 0.21–0.29 ms，合计约 1.3 ms。表结构只有 `PRIMARY(id)`，无 `(code, dict_key, is_sealed, is_deleted)` 索引；5 个目标 code 的有效行共 **163 行**（`order_status` 44、`order_process_status` 52、`disposal_level` 5、`material_category` 11、`material_unit` 51）。

**关键正确性陷阱（已实测）**：`bamu_sys_dict` 在 `(code='material_unit', dict_key='m2', dict_value='m2', is_sealed=0, is_deleted=0)` 上存在**一条完全重复记录**，导致主结果由 7793 行放大到 7826 行（33 个 `material_unit='m2'` 的物资行被复制）。任何 `GROUP BY code, dict_key` 或 `DISTINCT` 去重都会静默丢掉 33 行（实测 7793 行、结果摘要不一致）。

- **方案 A（SQL 内一次取数，保留重复行）**：用 `UNION ALL` 构造派生表（或 CTE + `/*+ MATERIALIZED */` 提示 / `GROUP BY code, dict_key, dict_value, id` 阻止派生表合并），把 5 次过滤扫描合并成一次物化，再让 5 个别名通过自动索引 `<auto_key0>` 关联：
  ```sql
  WITH dict_map AS (
      SELECT code, dict_key, dict_value, 0 AS is_sealed, 0 AS is_deleted
      FROM bamu_sys_dict
      WHERE code IN ('order_status','order_process_status','disposal_level',
                     'material_category','material_unit')
        AND is_sealed = 0 AND is_deleted = 0
      /* MySQL 8.0.36 默认会内联 CTE 回 5 次扫描，须加 MATERIALIZED 提示
         或改用 5 段 UNION ALL / GROUP BY code,dict_key,dict_value,id */
  )
  ... LEFT JOIN dict_map d_order_status ON d_order_status.code='order_status' AND t.status=d_order_status.dict_key ...
  ```
  实测：朴素 `WITH` 被优化器合并，`EXPLAIN` 仍为 5 次 `bamu_sys_dict` ALL 扫描、耗时无改善；必须强制物化才有效。收益约 1–2 ms。
- **方案 B（应用层字典缓存，改动较大）**：额外执行一条小查询 `SELECT code, dict_key, dict_value FROM bamu_sys_dict WHERE code IN (...) AND is_sealed=0 AND is_deleted=0`（163 行，约 10 ms），在进程内或 Redis 缓存（需字典变更失效机制），从主 SQL 移除 5 个字典 join 及其 5 个 `dict_value` 输出列，在 `report.py:2194 _transform_rows` 层按 `(code, dict_key)` 回填「订单状态 / 订单流程状态 / 新旧程度 / 材料品类 / 材料单位」，保留 `IFNULL(d_material_unit.dict_value, tp.material_unit)` 回退语义，并显式决定是否保留重复行造成的 33 行放大。
- 结论：两种方案均只能省毫秒级 SQL CPU；由于 SQL 仍需输出原始状态/单位码列，对 2.5 MB 回传体积几乎无影响。

### 6.2 `out_change` 预聚合

现状：派生表对 `t_order_out_product_num_change` 全表 `GROUP BY order_no` 后按 `out_change.order_no = t.order_no` 哈希连接：
```sql
LEFT JOIN (
    SELECT oc.order_no, sum(oc.change_fee) change_fee
    FROM t_order_out_product_num_change oc
    GROUP BY oc.order_no
) out_change ON out_change.order_no = t.order_no
```
表结构：1717 行、1717 个不同 `order_no`、1717 个不同 `store_order_id`，索引只有 `PRIMARY(order_out_product_num_change_id)` 和 **`union_idx(store_order_id)`**，没有 `order_no` 索引；所以 `EXPLAIN` 为 `DERIVED oc ALL + Using temporary`，`EXPLAIN ANALYZE`：`Table scan on oc 0.625 ms` + `Aggregate using temporary table 3.1 ms` + `Materialize 4.93 ms`，再以 hash join 关联主表。另实测 100% 的 `oc` 行与 `t.store_order_id` + `t.order_no` 匹配，但有 2105 个订单在 `oc` 中无记录，`LEFT JOIN` 语义必须保留。

- **方案 A（纯 SQL 改写，已实测等价）**：把派生表分组键和 join 键改为**已有索引**的 `store_order_id`（SELECT 与 `CASE WHEN out_change.order_no IS NULL` 的输出引用同步替换），结果 7826 行、MD5 摘要与基线完全一致：
  ```sql
  LEFT JOIN (
      SELECT oc.store_order_id, sum(oc.change_fee) change_fee
      FROM t_order_out_product_num_change oc
      GROUP BY oc.store_order_id
  ) out_change ON out_change.store_order_id = t.store_order_id
  ... CASE WHEN out_change.store_order_id IS NULL THEN NULL ELSE t.total_summary + out_change.change_fee END ...
  ```
  `EXPLAIN` 从 `oc ALL + Using temporary` + hash join 变为 `oc index(union_idx)`（无临时表）+ `out_change ref(<auto_key0>)`（约 10 行/键）。实测省约 3–5 ms。
- **方案 B（物化汇总表）**：在可写主库建 `t_order_out_product_num_change_summary(store_order_id PRIMARY KEY, order_no, change_fee, updated_at)`，由写入路径或调度任务增量维护，主 SQL 直接 `LEFT JOIN ... ON t.store_order_id = s.store_order_id`（PK eq_ref），彻底去掉 `GROUP BY` 与临时表；需要 DDL + 写侧维护，线上只读库账号无法直接实施。
- **方案 C（应用层预取+缓存）**：单独执行一条小查询 `SELECT order_no, SUM(change_fee) FROM t_order_out_product_num_change GROUP BY order_no`（1717 行，实测约 11 ms）并缓存，主 SQL 移除 `out_change` 派生表，在 `_transform_rows` 里按 `order_no` 查表计算「动态物资款（基于出库）」与「订单物资款」（须保留 `NULL` 与「无变更行」的同义处理）。减少一次派生表物化与一次 hash join，同样为毫秒级收益。
- 结论：方案 A 零成本、零语义变化，优先；方案 B/C 是为彻底消除聚合，收益仍只有几毫秒，不解决 2 秒传输瓶颈。
