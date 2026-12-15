> 状态: 已实施（2026-12-15 同日落地；L0 11 绿 / L1 256 绿 / L2 3344 绿）

# 静态缓存文件超期扫描设计

> 关联知识库: [07-cache-scheduler-audit.md](../knowledge/07-cache-scheduler-audit.md) · [05-api.md](../knowledge/05-api.md) · [INDEX.md](../knowledge/INDEX.md)
> 取代关系: 本设计不取代既有 spec；与保活（refresh-ahead）设计并存，二者互补。
> 用户裁决（2026-12-15）：静态文件由本程序生成、NGINX 只读；需要进程定时检查超期并删除，重建在超期后第一次访问时触发。用户确认生命周期流程图无歧义，据此执行。

## 1 问题与裁决

NGINX 的 `location ^~ /api/` 用 `try_files $uri @backend` 静态优先：文件存在即直出，不进 8101；因此应用侧 `try_read` 的 TTL/版本判定没有执行机会，文件会长期陈旧，且该请求不落应用日志。

已有机制均不能覆盖此缺口：① 惰性 TTL 只在请求到应用时生效；② 配置变更失效是人工触发；③ 保活重建需 `keepalive_enabled=1` + 启用任务 + Redis，且它**覆盖写回、刷新 mtime**，是延寿而非清理。

裁决：**新增一条「定时扫描 → 删除超期文件 → 首次访问惰性重建」的路径**，与保活并存，不替代它。

## 2 决策

| # | 决策 | 理由 |
|---|------|------|
| D1 | 超期文件**删除**（`static_cache.invalidate`），不主动重写 | 删除后 NGINX `try_files` 落空 → 回源 → 应用按 miss 全量重建；同时该请求进入审计日志，一并解决日志不可见 |
| D2 | 独立节拍 `_STATIC_SWEEP_INTERVAL_SECONDS=300`，挂在 `scheduler._tick_loop`，沿用「先推时间戳再跑」的异常保护 | 与保活同构；不跟 `tick_seconds=30` 每轮全扫 |
| D3 | 超期判定 = `now - mtime(生成文件) > cache_ttl_hours*3600`；`ttl_hours<=0` 跳过；版本不符 / 生成文件缺失而稳定文件仍在也判失效 | 与应用 `try_read` 同一口径（生成文件：有对象 meta → 稳定文件，无 meta → 版本文件），避免两处漂移 |
| D4 | 删除必须走 `static_cache.invalidate(url_path)`（稳定文件 + 全部 `.v*.json`） | 只删稳定文件会出现「NGINX 回源但应用命中版本文件仍返回旧内容」 |
| D5 | 受鉴权保护的端点跳过删除并记录告警 | 删除后无 key 请求会在静态分支前 401，不会触发重建；这类端点应走保活重建 |
| D6 | 删除写 `log_type="scheduler"`、`action="expire_static_cache"` 审计 | 复用既有审计 type，审计页可按定时任务筛选 |
| D7 | 复用单一实现：配置读取走 `db.get_all_api_endpoints`/`db.get_report`，版本算法由 `api_handler` 暴露公开别名，生成文件判定由 `static_cache` 暴露共用函数 | 遵守「禁止重复造轮子」，防止判定口径分叉 |

## 3 状态机（设计口径）

```
不存在 ──首次访问/被删除/超期被扫──► [MISS → 全量重算 → 原子写回] ──► 已生成
已生成 ──NGINX 命中文件──► 直出（不进应用、不判 TTL）
       ──直连应用且 HIT──► 返回内容，mtime 不变
       ──直连应用且 MISS──► 覆盖写回，mtime 刷新
       ──配置变更──► invalidate 删除 ──► 不存在
       ──保活重建──► 覆盖写回，mtime 刷新（延寿，非删除）
       ──【本次新增】定时扫描判超期──► invalidate 删除 ──► 下次访问回源重建
```

## 4 非目标

- 不改 NGINX 配置（静态优先是既定部署形态，本次从应用侧补齐失效机制）；
- 不改 `cache_ttl_hours` 语义（0=永不过期）；
- 不清理手工放入缓存目录、且配置库查不到端点映射的孤儿文件（口径未定，保持跳过）；
- 不改动保活重建的触发条件与审计口径。

## 5 验收

- L0：`tests/test_static_cache_sweep.py`（生成文件判定 / TTL 边界 / 扫描删除 / 受保护端点跳过 / 独立节拍）；
- L1：`tests.test_static_cache` + `tests.test_scheduler_extra` + `tests.test_scheduler_core`；
- L2：收尾全量 `discover -s tests/ -t .` 一次；
- 收尾：`codegraph sync` 后 `pendingChanges` 全 0。
