# 课程状态 · SqlReport 代码知识库

- slug: `sqlreport-kb`
- 模式: document（源 = 仓库代码 + AGENTS.md + README-CN + explore 报告）
- 目标能力: compose 代理能独立定位功能/UI/逻辑入口，按共享语义改代码而不重造轮子
- 状态更新: 章节边界维护

## 课程地图

| # | 章节 | 产物 | 状态 |
|---|------|------|------|
| 0 | 索引初始化 | codegraph 索引（`.codegraph/`，计数见 `README.md`） | 完成 |
| 1 | 架构与配置 | `01-architecture.md` | 完成 |
| 2 | 路由与鉴权 | `02-routing-auth.md` | 完成 |
| 3 | 报表与变换 | `03-report-transform.md` | 完成 |
| 4 | 配置数据层 | `04-config-data.md` | 完成 |
| 5 | API | `05-api.md` | 完成 |
| 6 | UI 交互 | `06-ui-interactions.md` | 完成（ui-redesign / UI v2 重写后，页面地图口径见 06 卷与 ui-v2 spec） |
| 7 | 缓存调度审计 | `07-cache-scheduler-audit.md` | 完成 |
| 8 | 测试与坑 | `08-testing-conventions.md` | 完成 |
| 9 | 代理工作流 | `09-agent-workflow.md` | 完成 |
| 10 | Token 预算 | `10-token-budget.md` | 完成（硬性 #20） |

入口：`docs/compose/knowledge/README.md` + `INDEX.md`。

**文档结构约定**：`AGENTS.md` 只留最小集（硬性约束 + §0 路由表 + 环境命令 + 收尾检查单）；特定任务流程全文在本库分卷，新增前先判归属。

## 概念掌握表

| 概念 | 状态 | 复习点 |
|------|------|--------|
| codegraph 优先检索 + 改完必 sync（硬性 #18/#19） | mastered | 出现「先 grep 后 explore」时 |
| ROUTES 首次匹配 + needs_db 边界 | mastered | 新 URL |
| Session 滑动 + 限流 + next 白名单 | mastered | 改登录 |
| result_transform 单一语义 | mastered | 改筛选 |
| 写护栏三端 + 静态 `.json` 再拦 | mastered | 改 allow_write |
| allow_write 保存归一与报表标识唯一来源 | mastered | 改报表保存/两页标识：`render.build_report_badges_html` + `tests/test_report_badges_parity.py` |
| 导出默认 gbk、先截断后筛 | mastered | 改导出 |
| 双引擎迁移三处同步 | mastered | 改表 |
| API Key 语义（公开 vs 全禁）、CORS 空≠允许 | mastered | 改鉴权/跨域 |
| API 关联报表切换：GET 重载初始化、保存才迁移 `report_id` | mastered | 改端点表单/归属；切换动作禁止写库（05 卷「管理 UI」） |
| render 单一来源 + 嵌套 form；站点标识默认预览当前配置（data URI）+ 旧库首次迁移 | mastered | 新 UI |
| ui-redesign / UI v2「石墨·鸢尾」布局与组件口径 | mastered | 改页面布局/组件/CSS 前读 06 卷与 visual-spec |
| vendor hash = CSS+JS 拼接哈希 | mastered | 改 CSS/JS |
| L1/L2/L3 + 保活先算后换（ahead=0 不触发≠到期重建） | mastered | 改缓存 |
| 静态文件生命周期：建立(miss落盘)→存活(NGINX直出/应用hit)→失效(配置变更/超期扫描删文件)→重建(首次访问回源)；超期判定与 `try_read` 共用 `resolve_generation_file`，只删公开端点 | mastered | 改 static_cache / scheduler 扫描 / NGINX 静态优先时 |
| scheduler exclusions ≠ nested_filter | mastered | 改调度 |
| 审计 type（含 `cors` 拦截诊断） | mastered | 改审计 |
| unittest 入口 + `-t .` 隔离（硬性 #8） | mastered | 跑全量测试时 |
| 测试范围递进 + 分段全量防超时 + 禁反复全量 | mastered | 改测试流程 |
| 同一问题失败 2 次停手、根因优先再改（硬性 #12） | mastered | 调试卡住时 |
| UI 先可交互 HTML 确认、严格按确认稿（硬性 #17） | mastered | 设计稿/UI 优化 |
| 嵌套筛选三层值帮助：入口显隐、L1 过滤+预览、L2 搜索、`nfHelpTarget` | mastered | 改 filter_help / 嵌套构建器 / 帮助样式时；预览 JS 与 `resolve_expression` 同步 |
| 空规则/无配置时【应用嵌套筛选】= 无操作（根分组空不报错、不提交）；仅「有内容但子分组空」拦截 | mastered | 改 nfValidate / applyNestedFilter 时；E2E `nested-empty-apply-check.mjs` |
| 条件切换的值控件形态由 DOM 重建负责（JSON 同步 ≠ 重绘；`nfSetOp` 恒 `nfRender()`） | mastered | 改嵌套筛选值控件/操作符；V8 探针 RED→GREEN |
| BUG 先第一性原理 + 根因自证：分层 → 可观测预测 → 最小探针 RED→GREEN（硬性 #24） | mastered | 现象「改了没变化」/只改变手感时 |
| PC 与移动端交互意图一致（差异仅承载方式）；两端都测，列允许理由（硬性 #25） | mastered | 任何交互/BUG 复查；弹层/滚动容器差异时 |
| `cache_info.source` / `snapshot_written` 取数来源标注 | mastered | 改缓存徽标时 |
| 派生态缓存（C-3）挂 `CachedResult`、零失效 | mastered | 改 transform / 加缓存层 |
| 导出并入三层缓存（C-4） | mastered | 改导出 |
| MySQL 连接池：`close()` 归还语义、`read_timeout` 进池键 | mastered | 改 query_executor |
| MySQL 代理：集中 proxies 表、连接池 proxy_id 绑定、删代理自动解绑、`proxy_signature` 进池键、纯 Python 连接 | mastered | 改 mysql_proxy / config_pages/proxies / pools |
| `Decimal` 必须进 isinstance 快速路径 | mastered | 改 result_transform |
| `filter_rows` 单趟化反而更慢 | mastered | 想优化 filter 时 |
| 测试进程会连生产 Redis（无隔离时） | mastered | 写涉及缓存的测试时 |
| 断言「隔离是否生效」的测试不能自己 import tests | mastered | 写环境守卫类测试时 |
| 写判定分工：`sql_contains_write` vs `sql_has_persistent_write` | mastered | 动 allow_write / 缓存 / 静态护栏；WITH 共用 `_with_statement_has_write` |
| 执行失败错误引导：`_ERROR_GUIDES` → `error_guide` → `render_sql_error_section` | practiced | 新增报错/改报错页时；三段式（发生什么/可能原因/如何解决）+【编辑】入口；数字键主文案取 `_DB_ERRNO_HINTS` 防漂移 |
| 静态护栏是**并集**（权限判定 + 持久写判定） | practiced | 改静态分支条件时 |
| `INTO OUTFILE`/`INTO DUMPFILE` 属持久写 | mastered | 改写判定关键词时 |
| 端到端压测噪声约 ±6%，收益须用隔离 A/B | practiced | 做性能对比时 |
| 全量测试治理：慢用例治因 → 后台起跑 → 预算红线 | practiced | 新增慢用例时；数据见 `docs/compose/reports/test-fullrun-perf-20261020.md` |
| 报表规则预设（`report_presets`，`result_index` 子表格关联） | mastered | 规则页签/预设 CRUD；应用走 302 重建 URL |
| 报表数据表交互（吸顶/全文/前缀冻结） | mastered | `freeze=N` / `freeze_cols`、视口 flex、`initReportPage` 重放 |
| Markdown 渲染：`render_markdown` 转义/列表边界/sanitize 未闭合恢复 | mastered | 改备注/描述渲染时；`<id>` 毒化栈、列表项粘连 |
| 质量检测：逐子表/语句计时、含写报表整份排除、执行时记录、结果文件存 `quality-results/`；设置边界/清理按钮随 `retention_days` 回显 | mastered | 改 quality_check/store/page 或池阈值、调度 task_type 时 |

## 复习队列

- 若将来把「临时表名追踪」纳入写判定（会话级 DML 目标为本脚本内建的临时表），需先补单测再改 spec 结论。

## 下一步（可选）

1. 改完代码 `codegraph sync`（硬性 #19，本机无守护进程自动同步）。
2. 改共享语义时按 `INDEX.md`「共享语义」表全链路搜调用点。

## 状态块

```text
slug=sqlreport-kb
chapters=0..10 done
kb=<repo>/docs/compose/knowledge/   # 仓库根相对；主目录可变，勿写死绝对路径
index=codegraph ok（计数与版本以 docs/compose/knowledge/README.md 为准）
sources=code+AGENTS+README+explore agents
gaps=none blocking
last_sync=2026-12-28（审计修复批次；前次 12-24 质量检测同库）
```

> 变更史归档在 `docs/compose/reports/` 与各 spec；本文件只保留当前状态。
