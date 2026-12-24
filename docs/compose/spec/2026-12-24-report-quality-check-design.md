> 状态: 生效
> 关联知识库: [INDEX.md](../knowledge/INDEX.md) · [03-report-transform.md](../knowledge/03-report-transform.md) · [04-config-data.md](../knowledge/04-config-data.md) · [06-ui-interactions.md](../knowledge/06-ui-interactions.md) · [07-cache-scheduler-audit.md](../knowledge/07-cache-scheduler-audit.md)
> 取代关系: 本设计不取代既有 spec；复用现有报表执行、多结果集、连接池代理、定时任务与 UI v2 体系。
> 交互确认素材: `docs/compose/spec/2026-12-24-report-quality-check-confirm.html`

# 报表质量检测设计

## 1 需求

对单个报表或批量报表执行质量检测：

1. **可用性检查**：真实执行报表 SQL，检查 MySQL 是否报错。
2. **慢检测**：分别评估**连接时间**与**运算时间**，阈值可统一设置，也可按连接池覆盖。
3. **检测粒度**：报表存在多个子表（多结果集/多语句）时，**按每个子表/语句分别检测与记录**；子表中混入写入动作语句时单独识别，绝不误执行。
4. **检测范围**：支持全部报表、分类、指定报表；含写入动作的报表强制排除于批量与计划任务之外。
5. **计划任务**：一组规则（范围 + 阈值）可加入现有定时任务。
6. **结果查看**：界面查看每次运行结果、每报表及各子表明细；写报表在用户实际执行时自动记录检测结果。

## 2 决策

| # | 决策 | 理由 |
|---|------|------|
| D1 | 状态集合：`ok / slow / error / timeout / skipped_write`；`error` 区分 `connect` / `query` 阶段并保存错误码/原文；`timeout` 单列并计入不可用/异常汇总 | 可用性、慢、超时、跳过语义互斥且可汇总 |
| D2 | **连接时间 `connect_ms`** = 新建连接到连接可用的耗时（含 TCP/代理隧道/认证），每个报表一次；**运算时间 `exec_ms`** = 每条语句从发送到取完其结果集的耗时，按子表/语句分别计量；不含缓存、筛选、排序、页面渲染 | 与用户对“链接时间 / 运算时间”的划分一致，且支持多子表分别评估 |
| D3 | 主动检测使用**全新独立连接**，不复用连接池，以测得真实建连耗时；复用连接池配置解析与代理连接实现（`mysql_proxy.py` / `query_executor.py`），在 `query_executor.py` 增加绕过连接池的新连接入口与逐语句计时执行入口 | 池连接会让连接时间接近 0；逐语句计时才能定位到具体子表 |
| D4 | 阈值两级：**全局唯一默认值**（代码兜底 + `/quality` 设置界面可改）+ **连接池级覆盖**（每个连接池可选「使用全局默认值」或「自定义值」，可随时切回默认）；默认模式下每次检测动态读取当前全局值，不复制快照 | 满足统一设置与个别连接池差异，默认值变更实时生效 |
| D5 | 全局默认兜底：`connect_slow_ms=1000`、`exec_slow_ms=3000`、`probe_timeout_sec=60`、`max_concurrency=1`、`retention_days=90`；连接池只覆盖前三项；并发与保留天数仅全局 | 行为可控，避免检测压库 |
| D6 | **语句级写分类**：复用 `_split_sql_statements` 拆分报表 SQL；逐条判定为 `read`（SELECT/SHOW/DESCRIBE/EXPLAIN 且无 INTO OUTFILE）、`session`（仅会话级 `SET @变量` / `CREATE/DROP TEMPORARY TABLE`，无持久副作用）或 `write`（其余持久写：DML/DDL/CALL/INTO OUTFILE 等，沿用 `sql_has_persistent_write` 语义）；只要存在任一 `write` 语句，整份报表即判定为写动作报表 | 子表可能混入写入语句；语句级分类避免漏判与误执行 |
| D7 | **写动作报表硬排除**：批量、规则、计划任务均不包含写动作报表，不提供“包含写报表”选项；单报表主动检测入口对写动作报表禁用；会话级语句不构成写动作报表 | 检测绝不触发写操作；无法批量发现写报表故障为已接受的安全取舍 |
| D8 | 写动作报表改为**执行时自动检测**：在 `report.py` 的 `execute_report` 真实 MySQL 执行分支埋点，逐语句记录；覆盖用户触发的真实执行（报表页执行/刷新/导出/API），排除缓存命中、未保存 SQL 预览、定时/保活自动执行；`allow_write=0` 被写保护拦截不记录 | 安全前提下保留写报表及其子表的故障与耗时历史 |
| D9 | **多子表检测**：按语句顺序在同一连接内依次执行，保留会话状态（如 `SET @变量`/临时表）依赖；每条产生结果集的读语句对应一个子表（`result_index`、列名、耗时、状态）；不产生结果集的会话/写入语句也记录其语句耗时与结果（写入语句标明 `write`），失败语句定位到具体语句与子表；任一子表失败 → 报表整体失败，慢检测按每个子表独立判定 | 检测真正基于每个子表，而非只测整份 SQL |
| D10 | 混合写报表策略：整份报表不进批量/规则/计划任务；用户真实执行时按语句/子表逐项记录，写入语句单独标记「写入动作（实际执行）」，读子表明细正常展示；写语句失败/回滚时同时标注事务已回滚 | 不因部分读子表而冒风险执行写语句；保留执行时的完整可见性 |
| D11 | 结果**不存配置库、不使用 SQLite**，改存文件（JSON）；目录可配置（`app_config.quality.storage_dir`，默认项目根 `quality-results/`），采用临时文件 + 原子重命名；写报表执行时检测按单事件独立小文件，避免并发追加同一文件（SMB 友好） | 避免数据库膨胀与 SMB 下 SQLite 读取异常 |
| D12 | 设置 `retention_days` 可配置；提供「清理 N 天前数据」一键操作（默认填当前保留天数）与自动清理节拍；仅清理结果存储目录内过期文件 | 控制磁盘占用 |
| D13 | 检测规则存配置库：`quality_rules`（名称、范围类型 all/category/reports、启用）+ `quality_rule_reports` 绑定表；全局设置存 `quality_settings` 单行表 | 规则可复用与管理 |
| D14 | 计划任务**扩展现有 `report_schedules`**：新增 `task_type`（默认 `report`，质量检测为 `quality`）与 `quality_rule_id`；复用间隔/每日时间、静默窗口排除、错过补偿、失败熔断、手动触发、审计；现有报表任务不变 | 复用成熟调度机制，不另起调度体系 |
| D15 | 手动/批量运行异步执行：提交即创建 `running` 运行记录并预先写入全部报表明细占位（`pending`），后台队列按 `max_concurrency` 逐项刷新为 `running` → 结果；详情页先列出全部待检测报表，轮询 `/quality/run/status` 局部更新（保留用户已展开的 `details` 状态），完成后明确显示「本次检测已完成」；服务重启时将残留 `running` 标记为 `interrupted` | 批量/全量检测耗时长，不能阻塞 HTTP 请求；用户能看到完整进度与视觉变化，不被重载强行折叠 |
| D16 | 检测不读也不写 L1/Redis/静态缓存；不替换现有报表执行语义；主动检测执行包裹事务并始终 `ROLLBACK`（不设置 `SESSION TRANSACTION READ ONLY`，避免 MySQL 1792 误杀会话级临时表/变量语句）；复用 `query_executor` 语句拆分与占位符转换语义保证报错与真实执行一致 | 避免检测结果被缓存短路、避免副作用，同时不误报会话级语句 |
| D17 | UI 新增 `/quality` 质量检测中心（侧栏「分析」组），含运行历史、运行详情（报表展开到子表明细）、检测规则、检测设置、执行时检测记录；报表详情页单报表入口为 GET 结果页 `/quality/report?id=N`（只读查看最近结果，不自动触发检测），发起新检测需显式点击该页或运行详情中的「开始检测/重新检测」按钮；`/config/reports` 批量入口；`/config/pools` 阈值覆盖配置；`/config/scheduler` 任务类型适配 | 与既有页面入口和导航体系一致；隔离「看结果」与「触发检测」，避免查看历史结果时反复产生新运行 |

## 3 数据与存储模型

### 3.1 配置库表（SQLite / MySQL 双引擎迁移）

1. **`quality_settings`**（单行，id=1）
   - `connect_slow_ms`、`exec_slow_ms`、`probe_timeout_sec`、`max_concurrency`、`retention_days`
   - `updated_at`、`updated_by`
   - 缺行/缺字段时回退代码兜底默认值。
2. **`quality_rules`**
   - `id`、`name`（唯一）、`scope_type`（`all` / `category` / `reports`）、`category_id`、`enabled`、`created_at`、`updated_at`
3. **`quality_rule_reports`**
   - `rule_id`、`report_id`（PK），按 `schedule_reports` 模式维护；删除报表时清理绑定。
4. **`connection_pools` 新增列**
   - `quality_use_default`（1=使用全局默认，0=自定义）
   - `quality_connect_slow_ms`、`quality_exec_slow_ms`、`quality_probe_timeout_sec`
   - 切回默认只改 `quality_use_default=1`，不删除自定义列（便于再次切换），但生效值始终取全局动态值。
5. **`report_schedules` 新增列**
   - `task_type`（默认 `report`，新增 `quality`）
   - `quality_rule_id`（可空）

### 3.2 结果文件存储

```text
<quality-storage-dir>/
  runs/<YYYY-MM-DD>/<run_id>/
    meta.json        # 运行汇总、触发方式/触发人、规则名、开始/结束时间、状态、各状态计数
    results.json     # 每报表检测结果：report_id/name、pool_id、connect_ms、report_status、
                     # 生效阈值、skipped_write、statements/subtables 明细
  runtime/<YYYY-MM-DD>/<timestamp>-r<report_id>.json
                     # 写报表执行时检测的单条记录：报表级结果 + 逐语句/子表明细
```

单报表结果结构（`results.json` 元素 / runtime 文件）：

```json
{
  "report_id": 12,
  "report_name": "销售日报",
  "pool_id": 3,
  "status": "error",
  "connect_ms": 118,
  "connect_slow": false,
  "effective": {"connect_slow_ms": 1000, "exec_slow_ms": 3000, "probe_timeout_sec": 60},
  "has_write": false,
  "statements": [
    {"seq": 1, "kind": "session", "result_index": null, "status": "ok", "exec_ms": 12},
    {"seq": 2, "kind": "read", "result_index": 0, "columns": ["日期", "金额"],
     "status": "ok", "exec_ms": 860, "result_rows": 30},
    {"seq": 3, "kind": "read", "result_index": 1, "columns": ["渠道"],
     "status": "error", "exec_ms": 45, "error_stage": "query",
     "error_code": 1054, "error_message": "Unknown column 'amount'"}
  ]
}
```

- 子表 = `result_index` 非空的 `read` 语句记录；`session`/`write` 语句仅记录语句级耗时与状态，不占子表序号。
- 子表状态为 `ok/slow/error/timeout`；写入语句在 runtime 记录中 `kind=write` 且可带实际执行状态/耗时；批量/规则中写动作报表整份记为 `skipped_write` 不执行。
- 写入均先写临时文件再原子 rename；读取容忍损坏文件并跳过/显示异常。
- 运行记录编号不依赖数据库自增，使用时间戳 + 随机短标识，避免并发冲突。
- 自动清理：复用调度器节拍按 `retention_days` 清理过期日期目录，或质量页访问时惰性触发；手动清理按输入天数删除。

### 3.3 生效阈值解析

`resolve_quality_thresholds(conn, pool_row)`：
- 若连接池 `quality_use_default=1` 或未配置：实时读取 `quality_settings`（缺省回退代码默认值）；
- 否则使用连接池自定义三项值（字段为空时回退全局值并校验保存）。
- 检测明细记录本次生效值，仅作历史解释，不写回配置。

## 4 执行流程

### 4.1 主动检测（批量 / 规则 / 单报表 / 计划任务）

1. 解析范围：
   - 单报表：仅无 `write` 语句的报表；含写入语句报表入口禁用。
   - 规则/批量：按规则范围取报表，逐条拆分分类语句；存在任一 `write` 语句即整份排除，计数 `skipped_write` 仅作提示，不连接不执行。
2. 创建运行记录（文件），状态 `running`，加入后台执行队列（并发受 `max_concurrency` 限制）。
3. 对每个纯读/会话级报表：
   - 取连接池配置与生效阈值；缺失连接池 → `error`（配置阶段）。
   - 新建独立连接并计时 `connect_ms`（超时按 `probe_timeout_sec`）；连接失败/超时 → `error/timeout`（stage=connect）。
   - 按语句顺序在同一连接内执行，逐语句计时 `exec_ms`，保留会话状态；不读写任何缓存；不应用筛选排序分页。
   - 每条读语句取结果集并记录为子表（`result_index`、列名、耗时、状态、生效阈值）；`exec_ms` 超过阈值 → 该子表 `slow`；否则 `ok`。
   - 任一语句报错 → 该语句及报表 `error`（stage=query，保存错误码/原文）；超时 → `timeout`；失败后停止后续语句，已执行子表保留明细。
   - 报表整体状态取最严重级别：`error/timeout > slow > ok`；连接慢计入报表级慢标记。
   - `finally` 关闭连接并确保回滚。
4. 每条结果写入/更新运行汇总；全部完成后状态 `completed`。

### 4.2 写报表执行时检测

- 在 `report.py` 的 `execute_report` 真实 MySQL 执行分支增加测量与记录入口（仅对含 `write` 语句且非预览、非系统自动执行的用户触发执行）。
- 复用逐语句计时执行入口，记录实际 `connect_ms`、每条语句/子表的 `exec_ms`、状态与错误信息；写入语句单独标记 `kind=write`；若失败导致事务回滚，记录中标注已回滚。
- 写入 `runtime/` 独立文件；不影响原执行结果、事务提交与缓存行为。
- `allow_write=0` 被写保护拦截时不执行，不产生记录。

## 5 UI

- `/quality`（侧栏「分析」组「质量检测」）：
  - 运行记录：时间、触发方式、规则、报表数、子表数、正常/慢/失败/超时、跳过写报表数、状态、查看详情；支持勾选、全选、全不选、批量删除运行记录（运行中记录不可删除）；
  - 单报表结果页 `/quality/report?id=N`：报表页「质量检测」入口为 GET 链接，仅查看该报表最近一次检测结果与历史记录，不自动触发检测；无历史时显示空态；发起新检测必须显式点击「开始检测/重新检测」提交 `POST /quality/run`；写报表显示执行时检测记录且不提供主动检测入口；页面提供返回原报表与面包屑；
  - 运行详情：提供「← 返回报表：报表名」（单报表来源）、「重新检测」（显式触发）与「← 返回质量检测」入口，并展示报表面包屑；汇总 + 报表列表（报表名、整体状态、连接耗时、子表数、操作展开）；从报表详情页发起的单报表检测保留来源报表，顶部提供「← 返回报表：[名称]」与面包屑（同时保留返回质量检测入口），避免导航链路断层；开始即列出全部待检测报表（等待检测/检测中/正常/慢/失败/超时随进度原位更新）；展开后显示每个子表/语句明细：序号、子表名/列名、类型（读/会话/写入）、状态徽标、连接耗时（报表级）、运算耗时、生效阈值、错误信息；轮询状态接口局部刷新并保留展开状态；完成后显示明确「本次检测已完成」标识；
  - 检测规则：列表、新建/编辑/删除、范围选择、立即检测、加入计划任务；
  - 检测设置：全局默认阈值、硬超时、并发数、保留天数、清理 N 天前数据按钮（输入 0 等价于清理全部历史数据，确认文案区分全部清理；负数拒绝）；
  - 执行时检测：写报表执行时记录列表，展开查看逐子表/语句明细。
- 报表详情页：纯读报表显示「质量检测」GET 链接进入 `/quality/report?id=N` 查看结果（不直接发起检测）；含写入语句报表按钮禁用并提示执行时自动记录。
- `/config/reports` 批量条：新增「质量检测」，自动排除含写入语句报表并提示排除数量。
- `/config/pools` 表单：质量检测阈值区（使用全局默认值，实时展示当前生效值 / 使用自定义值，可切换回默认）；提供「检测连接耗时」按钮，连续 3 次仅建立连接、不执行查询并展示最短/平均建连耗时，供用户调整连接慢阈值参考（结果不落库）。
- `/config/scheduler`：任务类型选择与徽标，质量检测任务选择规则而非绑定报表。

## 6 非目标

- 不新增外部调度器、不引入新依赖、不使用 SQLite 或数据库表存储检测结果。
- 不对含写入语句的报表做任何批量或计划检测；不执行写语句做主动检测。
- 不修改现有报表执行、缓存、导出、API 语义。
- 不提供质量检测 HTTP API（首期仅 Web UI 与内部调度）。

## 7 验收要点

- 连接时间与运算时间分开计量且不受缓存影响；新连接不计入连接池复用。
- 多子表报表按每条读语句/子表分别给出耗时、状态、错误；任一子表慢/失败准确反映到报表汇总；会话级前置语句（`SET @变量`/临时表）可正确执行且不被当作子表或写报表。
- 含写入语句的报表（包括读子表与写语句混合）整份排除于批量/规则/计划任务，且不连接不执行；单报表检测入口禁用；用户真实执行时按语句/子表记录，写入语句明确标记。
- 全局默认修改后，“使用默认值”的连接池实时生效；“自定义值”连接池不受影响；可切回默认。
- 写报表用户真实执行后产生执行时检测记录，缓存命中/预览/系统定时不产生。
- 默认值与连接池覆盖迁移在 SQLite/MySQL 双引擎下可用。
- 结果文件原子写入、可列出历史、保留天数可设、一键清理 N 天前数据生效。
- 质量检测任务可通过现有调度器按间隔/每日运行并更新上次状态；现有报表任务回归正常。
- UI 交互覆盖整页、换页态、第二/三次操作与组合序列（含展开子表、二次展开/筛选/切换），门禁与测试全绿。
