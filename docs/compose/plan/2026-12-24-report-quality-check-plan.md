# 报表质量检测 实施计划

> 状态: 已完成
> 对应 spec: ../spec/2026-12-24-report-quality-check-design.md
> 最后更新: 2026-12-24

## 任务清单
- [x] T1 结果存储模块：新增 `quality_store.py`（结果目录配置、原子写入、运行记录/明细/执行时记录读写、列表、按天数清理；缺失/损坏文件容错），默认目录 `quality-results/` 并加入 `.gitignore`
- [x] T2 配置库变更：`config_db.py` 新增 `quality_settings`、`quality_rules`、`quality_rule_reports` 表；`connection_pools` 增加质量检测覆盖字段；`report_schedules` 增加 `task_type`/`quality_rule_id`；同步 SQLite/MySQL 迁移与 DAL，删除报表时清理规则绑定（验收：双引擎迁移与 DAL 单测，见 `tests/` 新增用例）
- [x] T3 检测核心：新增 `quality_check.py`（阈值解析：代码兜底 → `quality_settings` → 连接池覆盖；语句拆分与逐条分类 read/session/write；`query_executor.py` 增加绕过连接池的新连接入口与逐语句计时执行入口；按每个子表/语句记录耗时与状态、连接/运算分开计时、硬超时、错误/超时分类、只读事务 + 始终回滚、含写语句报表整份排除、后台执行队列与并发限制、重启残留 `running` 标记 `interrupted`）（验收：单元测试覆盖多子表计时、子表慢/失败定位、会话级语句、写语句混入整份排除、超时、异常分类、动态阈值）
- [x] T4 执行页埋点：`report.py` 的 `execute_report` 真实 MySQL 执行分支增加写报表执行时检测记录（逐语句/子表计时与错误，写入语句单独标记，事务回滚标注；排除缓存命中/预览/系统自动执行，`allow_write=0` 拦截不记录），不改变原执行与缓存语义（验收：测试覆盖多子表成功/失败/慢、混合写报表与排除条件）
- [x] T5 页面与路由：
  - `server.py` 增加 `/quality` 路由（置于宽正则前）；
  - 新增 `quality_page.py` 或 `config_pages/quality.py` 实现 `/quality`、运行详情（报表展开到子表/语句明细）、规则增删改/立即检测、设置保存、清理 N 天前数据、执行时检测记录；
  - `render.py` / `ui_assets.py` 增加页面构建与必要交互脚本（复用现有 `build_*` 与令牌，不新造 CSS/布局）；
  - 报表详情页单报表入口（含写入语句报表禁用）、`/config/reports` 批量入口、`/config/pools` 阈值覆盖区、`/config/scheduler` 任务类型适配（涉及调度核心模块与 `config_pages/scheduler.py`）；
  - UI 实现严格对齐已确认的 `docs/compose/spec/2026-12-24-report-quality-check-confirm.html`
  （验收：`tests/test_ui_tokens.py`、`tests/test_render.py`、`tests/htmlcheck.py` 与新增页面用例）
- [x] T6 调度接入：调度核心模块与 `config_pages/scheduler.py` 支持 `task_type=quality` 与 `quality_rule_id`，到期执行调用质量检测规则并复用现有失败熔断/手动触发/静默窗口/审计（验收：调度器测试覆盖质量任务与原有报表任务回归）
- [x] T7 知识库与文档同步：更新 `docs/compose/knowledge/INDEX.md`、`docs/compose/knowledge/03-report-transform.md`、`docs/compose/knowledge/04-config-data.md`、`docs/compose/knowledge/06-ui-interactions.md`、`docs/compose/knowledge/07-cache-scheduler-audit.md`、`learn/sqlreport-kb/course-state.md` 与当日架构图（按 `.dsh/skills/system-architecture-map/SKILL.md`）
- [x] T8 收尾：`codegraph sync` 后 `pendingChanges` 全 0；L0/L1/L2 测试证据写入执行记录；清理临时产物；`scripts/agent/session_cost.py --check`

## 验证计划
- L0：新增质量检测单测（`tests/test_quality_check.py`、`tests/test_quality_store.py`、`tests/test_quality_page.py`，含多子表/混合写语句展开与筛选用例）+ UI 门禁 `tests/test_ui_tokens.py`、`tests/test_render.py`、`tests/htmlcheck.py`
- L1：`config_db`、`report`、调度器、`config_pages` 相关既有测试集
- L2：`python -m unittest discover -s tests/ -t . -v`（代码冻结后一次）
- 索引：`codegraph status` 的 `pendingChanges` 全 0

## 执行记录
- 实际新增单测集中在 `tests/test_quality_check.py`（存储、多子表计时、写报表排除、动态阈值/池覆盖、执行时记录、规则与调度、页面渲染）。
- L0/L1：`tests.test_quality_check`（10 tests OK）；`tests.test_config tests.test_pool_proxy tests.test_scheduler_db tests.test_scheduler_extra tests.test_scheduler_http tests.test_render`（536 tests OK）；`tests.test_ui_tokens`（55 OK）；`tests.test_html_structure`（21 OK）；`tests.test_server`（66 OK）。
- L2：`run-logs/l2-quality-check-final-<时间戳>.log`，`Ran 3427 tests ... OK (skipped=4)`。
- 偏差：旧测试手工 DDL 缺质量列时，`update_pool_quality_config` 在默认模式下跳过写回以保持兼容；同步更新 `tests/test_base.py` DDL 与 `tests/test_b9_moves.py` 函数计数、`tests/test_mysql_mock.py` 删报表清洗顺序断言。
- 索引：`codegraph sync` → `Already up to date`；`codegraph status` 显示 `✓ Index is up to date`。
- 架构图：更新 `docs/compose/reports/2026-12-24-system-architecture-map.html` 并 `scripts/agent/arch_facts.py --embed` 写入新事实块。
- 追加（连接耗时参考）：`/config/pools` 表单质量阈值区新增「检测连接耗时」按钮与结果区，`POST /config/pools/test-latency` 连续 3 次新建连接、不执行查询，返回最短/平均建连耗时（AJAX JSON，不落库）。
- 追加（运行记录批量删除）：运行记录表支持勾选、全选、全不选、批量删除；`POST /quality/runs/delete` 调 `quality_store.delete_runs`，运行中记录跳过不删，非法 run_id 拒绝。
- 追加（批量运行体验）：运行创建时预写全部报表 `pending` 明细，逐项更新 `running`→结果；详情页先列出全部待检测报表，轮询 `/quality/run/status` 局部更新并保留已展开 `details`，完成后显示「本次检测已完成」；移除 `SESSION TRANSACTION READ ONLY`，修复会话级语句被 MySQL 1792 误杀。
- 追加（查看与触发隔离）：报表页「质量检测」改为 GET 链接进入 `/quality/report?id=N` 单报表结果页（只读查看最近结果/历史，不再自动触发检测）；发起新检测必须显式点击「开始检测/重新检测」POST `/quality/run`；运行详情提供显式「重新检测」按钮与返回原报表入口。
