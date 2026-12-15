# 静态缓存文件超期扫描 实施计划

> 状态: 已完成
> 对应 spec: ../spec/2026-12-15-static-cache-expiry-sweep-design.md
> 最后更新: 2026-12-15

## 任务清单
- [x] T1 `static_cache.py`：抽出生成文件判定共用函数 + 新增 `is_expired`（验收：既有 `test_static_cache*`，新增用例覆盖 TTL 边界/版本不符）
- [x] T2 `api_handler.py`：暴露 `compute_static_config_version` 与 `is_endpoint_public` 公开别名（验收：既有版本算法测试不变）
- [x] T3 `scheduler.py`：新增独立节拍扫描 + `run_static_cache_sweep`，挂 `_tick_loop`（验收：`tests/test_static_cache_sweep.py`）
- [x] T4 知识库同步：`07-cache-scheduler-audit.md`、`05-api.md`、`INDEX.md`、`course-state.md`（验收：文档预算门禁）
- [x] T5 收尾：L0/L1/L2、`codegraph sync`、`session_cost.py --check`、清理临时产物

## 验证计划
- L0：`python -m unittest tests.test_static_cache_sweep -v`（落 `run-logs/`）
- L1：`python -m unittest tests.test_static_cache tests.test_static_cache_extra tests.test_scheduler_extra tests.test_scheduler_core -v`
- L2：`python -m unittest discover -s tests/ -t . -v`（代码冻结后一次）
- 索引：`codegraph status` 的 `pendingChanges` 全 0

## 执行记录
- L0：`run-logs/l0-static-cache-sweep-*.log`，`Ran 11 tests ... OK`
- L1：`run-logs/l1-static-sweep-*.log`，`Ran 256 tests ... OK`
- L2：`run-logs/l2-full-20261215-182941.log`，`Ran 3344 tests in 49.036s ... OK (skipped=4)`
- 偏差：测试辅助函数曾把 `.json` 后缀补两次（`demo.json.json`）导致 3 条 RED，根因确认为测试代码；改为按 URL key 写入后 L0 全绿。实现代码未因此修改。
