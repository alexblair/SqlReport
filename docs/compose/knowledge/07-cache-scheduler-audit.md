# 缓存 · 定时任务 · 审计

## L1 进程缓存（`report.QueryCache`）

- 键约 `(report_id, sql_query)`；TTL ~300s  
- 存全量多结果集；内存分页/筛选在此之上  
- `force_rebuild` 跳过读；截断策略经 `_cache_matches_limit_policy`

## L2 Redis（`redis_cache`）

| 概念 | 说明 |
|------|------|
| `ReportSnapshot` + `_SNAPSHOT_VERSION=2` | JSON 快照；Decimal 标记；v1 淘汰 |
| `compute_config_version(sql, pool_id)` | 进键；改 SQL/pool 自然 miss |
| `build_snapshot_key` / `build_lock_key` | `{prefix}:snapshot:{rid}:{ver}` / lock |
| `RedisConnectionManager` | 连接 + 15s 健康检查 + 携带 token 的快照锁；单例双检锁，不可用时按 `_HEALTH_CHECK_INTERVAL` 退避自愈 |
| 保活 | 剩余 TTL < ahead → `force_rebuild` **先算后换** |

配置：`redis.enable` 默认关；`key_prefix` `sr`；`default_ttl_hours`。  
`redis_available()` False → 上层**静默降级**，不当异常。
`enable=False` 时 `get_redis_manager()` **必须返回 `None`**（未启用 ≠ 连不上）；运行期不可用会按退避自愈，不需重启（B6-1）。
快照锁（B6-2）：`set(key, token, nx=True, ex=600)` **原子**获取；`release_lock` 必须**比对本实例 token** 才删，不得盲删（否则锁过期后被他人接管时，原持有者会删掉别人的锁，互斥退化为重复全量查询）。`_LOCK_TIMEOUT=600` 须覆盖最慢合法报表（调度器/API 不限超时）。

## L3 静态 API 缓存（`static_cache`）

见 `05-api.md`。`enable` 默认 true；`try_read` 校验版本+TTL(mtime)；`resolve_generation_file` 是生成文件判定（有对象 meta→稳定文件，无 meta→版本文件）的单一来源，`try_read` 与 `is_expired` 共用；`write_versioned_file` 无 meta 模板端点；`invalidate` 删稳定+全部 v*；`record_invalidated` 仅展示不参与命中（`_last_invalidated` 有界 512，读写均持 `_last_invalidated_lock` —— B6-6）。

**超期扫描（2026-12-15）**：NGINX `location ^~ /api/` 的 `try_files $uri @backend` 是静态优先，文件在就直出、请求到不了应用 → 应用侧 TTL/版本判定无机会执行。调度器新增独立节拍扫描：按 `resolve_generation_file` 判定生成文件 + `is_expired`（版本不符/生成文件缺失/TTL 超期均失效，`ttl=0` 跳过），对**公开端点**调用 `static_cache.invalidate(url_path)` 删文件；下次访问 NGINX 落空回源，应用按 miss 重建并记审计。受鉴权保护端点跳过（回源会 401，应走保活重建）。详见 `docs/compose/spec/2026-12-15-static-cache-expiry-sweep-design.md`。

## 定时任务（`scheduler`）

- **进程内 daemon 线程** + `ThreadPoolExecutor`；无外部调度器  
- `get_scheduler_config`：`enable` 默认 false、`tick_seconds=10`、`workers=2`  
- 生命周期：`start_scheduler_from_config` / `shutdown_scheduler` / `get_scheduler` / `trigger_manual`  
- **全局停用语义（2026-12-28 文案对齐）**：`scheduler.enable=false` 不启动自动调度，页面横幅/副标题写明「不会自动执行，仍可手动立即执行」；`trigger_manual` 降级一次性 `ReportScheduler(workers=1)` 同步执行，成功 flash 为中性「任务已执行，结果见「上次结果」」  
- 任务=DB 行：`upsert_schedule` + `schedule_reports`；管理页 `/config/scheduler`  
- 任务类型（2026-12-24）：`task_type=quality` + `quality_rule_id` 复用同一调度循环，`_execute_schedule` 分支调用 `quality_check.execute_rule_sync`；不绑定报表、不要求 `schedule_reports`  
- 类型：interval / daily（`compute_next_run`）  
- **排除规则**（静默窗口）：叶子 `dow/tod/date/date_range`，`AND/OR` + **`children`**（大写 op，**≠ nested_filter 的 conditions**）  
- `evaluate_exclusions`：解析失败 → **False + warning（按不排除执行）**  
- 多报表按 `order_index`；单绑定失败不中断整包  
- 熔断：`fail_count ≥ config_db.MAX_FAIL_COUNT`（默认 5）自动停派发；手动触发不受限且成功重置。**权威值在 `config_db`**（阈值 SQL 由它执行），`scheduler.MAX_FAIL_COUNT` 引用同一对象；**所有阈值 SQL 必须用 `?` 传参**，写死数字会形成「改常量不生效」的假 BUG（B8-6）
- misfire：启动扫描 interval 合并 / daily skip|run_once；**启动扫描与 tick 派发共用 `config_db.get_due_schedules`**（不得各写一份带阈值的 SQL）
- 执行：`execute_report(..., force_rebuild=True)`；成功回写 Redis+L1  
- 保活 tick：剩余 TTL < ahead → rebuild + 联动 `rebuild_static_endpoint_file`；**按独立节拍 `_KEEPALIVE_INTERVAL_SECONDS=300` 跑**（曾随 tick_seconds=30 每轮全量扫，`_next_keepalive_at` 是死字段；B4-1 修）；连接必须 try/finally 包住（曾无外壳，SELECT 抛异常即泄漏）
- **保活完整触发条件（2026-12-28 文案与代码对齐）**：`keepalive_enabled=1` + `keepalive_ahead_seconds>0` + 关联至少一个 `enabled=1` 且 `fail_count<MAX_FAIL_COUNT` 的定时任务 + `prefer_cache=1` + `cache_ttl_hours>0` + Redis 可用 + 快照剩余 TTL（按 `updated_at + ttl_hours*3600 - now` 估算）< ahead。`ahead=0` = **不触发保活**（并非「到期后重建」，到期后仍由首次请求自然 miss 重建）；建议 ahead ≥ 600 秒以免错过 300 秒扫描节拍。单报表编辑页勾选保活时 ahead=0 自动补 600；批量 `POST /config/reports/batch-cache` 支持 `keepalive_switch` / `modify_keepalive_ahead` / `keepalive_ahead_seconds` → `config_db.batch_update_report_keepalive`（不改即保持原值；启用保活自动写入默认 600 秒）
- 静态超期扫描 tick：`_STATIC_SWEEP_INTERVAL_SECONDS=300`，`_maybe_run_static_cache_sweep` → `run_static_cache_sweep`；删超期静态文件让 NGINX 回源触发惰性重建（与保活「覆盖写回、延寿」互补）；`log_type=scheduler`、`action=expire_static_cache`
- 审计：`log_type=scheduler`；任务级开关默认关  
- 质量检测（2026-12-24）：`quality_check` 按语句/子表计时；主动检测用全新连接、不读写缓存、事务回滚（不设 SESSION READ ONLY，防 1792 误杀会话语句），含 `write` 语句报表整份跳过不执行；写报表在 `execute_report` 真实用户执行时逐语句记录（`force_rebuild`/预览不记）；运行先写全部 `pending` 明细，详情页轮询 `/quality/run/status` 局部更新并保留展开态，完成后显示「本次检测已完成」；结果 JSON 文件存 `quality-results/`，`retention_days` 自动/手动清理；`quality_store` 只接受单一路径段且不含 glob 元字符的 `run_id`（防路径穿越/通配删除）；设置表单 min/max 与 `update_quality_settings` 校验一致，清理默认回显 `retention_days` 原值（0→清理全部历史数据，按钮随输入动态更新）  
- **任务永久停摆**（曾：`_run_schedule` 的取连接在 `try:` **之外**，抛异常时 `finally` 不执行 → `sid` 永留 `_running` → 每轮 `run_tick` 都 `continue` 跳过且无告警；B4-2 修，取连接移入 try + `conn=None` 判空关闭）  
- worker **自建配置库连接**  
- 页面 `refresh_cache`：主动失效 L1/Redis/该报表静态 API（与保活先算后换不同）

## 审计（`audit_db` + `audit_page`）

| API | 说明 |
|-----|------|
| `record_operation` | 业务统一入口；空 user 跳过；失败 warning |
| `insert_audit_log` | 底层插入 |
| `query/count/export_audit_logs` | 筛选分页导出 |
| `rotate/delete_audit_logs` | 轮转/条件删除 |
| `get_recent_schedule_events` | 调度最近事件 |

类型：`operation | web_access | api | scheduler | cors`（见 02 卷）。其中 `cors` 为 CORS 拦截诊断日志，仅在 API 请求携带 `Origin` 且端点 CORS 策略未放行时记录（来源域名/IP/原因），通过请求不记录。  
keyword 共用 `parse_filter_expr`（字段：`action OR entity_name OR http_path OR session_user`）。  
路径：`audit_db` 统一走 `app_config.get_audit_db_config`（默认 `audit.db`，类型异常安全回退；`retention_days` 0=永久）。  
页面入口：`audit_page.handle_audit_request`（每次先轮转；POST clean；GET export=csv / 分页）。

## 三层数据流

```
/report 或 /api 或 /export
  → execute_report
      force_rebuild 或 含持久写? 跳过读（写报表禁缓存短路，2026-09-25）
        ├ 门槛用 sql_has_persistent_write（精确）：会话级语句（CREATE/DROP
        │  **次关键词为 TEMPORARY** 的临时表、SET @用户变量）与 CTE 内
        │  REPLACE()/INSERT() 函数调用
        │  不算持久写 → 可放行缓存读（2026-09-30）
        └ 权限侧另用 sql_contains_write（从严）：allow_write 拦截/警示、导出与
           API 403、静态护栏**并集**（2026-10-05 追加禁静态化）
      → L1 QueryCache + 截断策略
      → L2 prefer_cache && redis_available → get_snapshot(config_version)
      → miss → 锁 → MySQL（连接期或查询期失败 → 过期快照兜底
        redis_fallback，fresh=False；兜底也失败才抛）
        → set_snapshot + L1（L1 条目不标来源：数据来自 MySQL → source=None，命中报 process）
      → L1 条目上的派生态 memo（C-3，2026-09-29）：按
        (filters, sorts, nested_filter) 缓存「已筛选已排序的全量行列表」，
        分页切片不缓存。与 L1 同生共死，不是新的一层
  → `cache_info.source` = **本次取数来源**（2026-10-05 起）：
      `mysql` 本次真查库（`snapshot_written` 标是否同时写了 L2 快照）|
      `process` 命中 L1（条目数据来自 MySQL）|
      `redis` 命中 L2 快照，或 L1 条目继承自 L2 |
      `redis_fallback` 查库失败 → 过期快照兜底（`fresh=False`）
      （徽标文案由 render.build_cache_badge_html 映射：实时查询 / 本地缓存 / 缓存快照）

scheduler tick → force_rebuild 预热 L2 + 静态 .json
```

**导出（`/export`）自 2026-09-29（C-4）起并入上述链路**——改前它自带连接直查
MySQL、完全绕过三层缓存，10 万行导出 1519.7ms；并入后 359.2ms。
详见 `03-report-transform.md`。

**派生态缓存（C-3）不属于三层中的任何一层**，它是挂在 L1 `CachedResult` 上的
请求级 memo，只在 `not skip_cache_read` 时启用（写报表与 force_rebuild 都
不复用），LRU 上限 8 组合/报表。详见 `03-report-transform.md`。

## 易踩坑

1. 三层 TTL 语义不同（秒 / 小时 / mtime+版本）  
2. 保活 vs 页面 refresh 行为不同  
3. 排除树损坏 → 按不排除跑（可能执行）  
4. 删除报表要清调度绑定（FK 不可靠）  
5. 审计失败不阻断业务——「没日志」先看 warning
6. 静态文件超期扫描只处理公开端点；受保护端点回源会 401，必须走保活重建而不是删除文件  

---
最后核对：explore-2/3 报告
