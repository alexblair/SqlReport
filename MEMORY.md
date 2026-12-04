# MEMORY — SqlReport 项目记忆

> 本文件是**跨会话记忆**，每轮开工前必读。**只放两类**：① 用户直接纠正/指示（含不可违背的禁忌）；② 不可从代码或约束推断的环境事实。
> **准入判据**：新条目默认**不进本文件**——能进 `AGENTS.md` 硬约束或 `docs/compose/knowledge/*` 分卷的，一律进那边（单一来源）。
> **淘汰判据**：已被分卷/硬约束覆盖、或已失效过期的条目**立即删**；同类条目合并；长条目只留不可推断的要点 + 指路。
> **策展时机**：本任务改过本文件或 `AGENTS.md` → 收尾**顺手删过期/重复条目**（不是顺手加内容）。
> **门禁兜底**：`tests/test_doc_budget.py` 校验本文件的体积、条数、每条归属标记与重复行；`AGENTS.md` 同样受体积与条数门禁约束。
> `AGENTS.md` 是**主入口，只留「不读就会做错」的结论**：加任何内容前必须先等量压缩或把细节移进分卷，**不许抬上限**。

## Rules（用户纠正 / 指示）

1. **证据分级铁律（用户铁律）**：程序化断言 > 数值输出 > 图像内容，UI 判断只用前两者。**`read_image` 预览会返回错位图像（与文件声明 sha 不符）→ 一次即止**，改用 CDP 取几何/计算样式；**禁止用未验证截图下 CSS 结论**（判据见 `06-ui-interactions.md`「取证成本纪律」）。
2. **改 UI 先代码层定位，浏览器取证按需（用户 2026-10-09 指示）**：Chrome/CDP 证据最硬但最慢（十秒~分钟级）；能代码层定性的不截图；需要运行时计算样式/几何/交互证据时才起浏览器，且**一次会话批量验完**，禁止"改一行截一次图"。
3. **依据冲突或需求歧义，先问不猜（用户指示）**：用户要求与「最新依据」冲突、或卡点是「以哪版为准」（选择/裁决）而非技术未知时，**停下问一个选择题**（1 次调用，不自我怀疑兜圈、不擅自取舍；反例：改 UI 时执着对比历史 shot 图）；**需求歧义直接问比写咨询文档快**；裁决按「当次指示 > AGENTS.md > 最新生效 spec > 旧 spec/plan」，**历史设计图只是取证**。
4. **文档分层铁律（用户 2026-09-29 纠正）**：`AGENTS.md` 只放「每次任务都要读」的最小集（硬约束 + 入口路由 + 环境命令 + 收尾检查单）；「只在特定任务才需要」的全文进分卷。**新内容默认进分卷**，只有「不读就会做错且每次都遇到」才进 AGENTS.md。
5. **技术未知先自检索，咨询文档仅作兜底（用户 2026-10-10 更新）**：报错/API 用法/库行为等**技术未知不等轮次，先 `web_search`（要正文再 `web_fetch`）**；**自己搜 2–4 次仍无解**（内网资料/人类账号/业务裁决）才产出**自包含**《咨询文档》交用户（模板 `docs/compose/consult/TEMPLATE.md`）：目标、项目背景与技术约束、现象带实测数值、逐轮尝试与效果、精确 query、答案格式与禁忌——对方无法访问本仓库。用法见 `09-agent-workflow.md`「网页检索纪律」（硬性 #23）。
7. **版本线纪律（用户指示）**：`V1` 冻结（GitHub ruleset `V1-freeze`，id 24514074）、`V2` 为默认分支承接后续提交；**禁止向 V1 推送**；切换口径唯一来源 `docs/version-switch-guide.md`。
6. **todo 清单随做随回填（用户 2026-10-20 指示）**：`todo_write` 一旦建立，每完成一项**立即**标 `completed`，交付前不得残留（放弃项显式说明）。反例：7 项全做完却一直显示 6 项待处理，被用户当场发现；已固化进 `AGENTS.md` 收尾检查单第 5 条。
8. **改 `render.py`/`report.py`/`config.py` 后必须重启服务再验（实测 2026-09-30）**：外链公共 CSS/JS 走内容哈希目录 + 进程级 URL 缓存（`_COMMON_ASSET_URLS`），不重启看不到变化；交付前提醒用户硬刷新。
9. **用户可感知输出先核对事实；报错必须给「最精准的下一位动作」，不能只抛异常（用户 2026-10-13 / 2026-10-19 指示，后段原话）**：① 照抄确认稿必须做结构 diff（`grep -c 'class="X"'` 对比生产渲染数量，不一致先问/先改结构）；② 徽标必须表达「事实 × 配置」——报表卡片写状态 = 「SQL 是否含写」×「allow_write」（纯读无标 / 含写拒绝=黄 / 含写放行=红），仅看 `not allow_write` 11 张误报 9 张；保存按 SQL 事实归一（纯读强制 0）；③ 「用户是不懂你的程序的，你需要给他最精准的解决方案，引导他解决问题，而不是仅仅抛出错误」——失败页统一三段式 + 就地【编辑】入口（新窗口），文案入 `report._ERROR_GUIDES`，新功能同步补词条。
11. **线上库操作须限定范围；用户给的「某类操作没问题」前提必须实证（用户 2026-10-10 指示）**：线上 config 库（MySQL 3307）**只允许动用户指定报表（reports=43）或自建临时报表，禁止碰其他报表**（自建临时报表用完自清）；用户前提与语句级/日志证据冲突时**以证据为准并回报差异**——本次「已知新建报表未报错」不成立：日志里 id=43 刚建（14:53:07）即单删 500（14:53:44）。
12. **文档资产位置铁律：一切以 `docs/compose/` 为起点（用户 2026-10-10 指示）**：仓库根**不得**新增文档目录或陈旧副本——`.superpowers/` 是历史 SDD 脚本硬编码的 scratch（无配置可改），**一旦出现即归档结论到 `docs/compose/reports/` 并删除**；`AGENTS.md` 为唯一依据。全局 Superpowers 已卸载，不依赖其技能（成因见 `docs/compose/reports/2026-10-10-sdd-workspace-migration.md`）。
13. **跑测试的前置条件（用户 2026-10-10 纠正）**：**全量/全局测试只在「参与了功能与代码的修改」或「独立测试任务」时才跑**；纯文档/规则/注释类改动**不跑测试**（最多跑直接覆盖该文件的门禁且只跑那一个）。反例：仅改 `.md` 却跑两次全量 `discover`（一次丢 `Ran N` 证据、一次日志被 SIGTERM）。详见 `08-testing-conventions.md`「何时才跑测试（前置门槛）」。

## Discovered（环境事实）

- **DSH 会话记录可直接读（复盘数据源，实测 2026-10-06）**：`~/.dsh/sessions/--<cwd 的 / 换成 ->--/session-*/session.v4.jsonl.zstd`，用 `zstd -dc` 解压（本机无 python `zstandard`）。每条 `assistant/message` 带真实 `usage`；会话标题在 `~/.dsh/storages/session_projcache/sessions/<id>.json` 的 `record.rows.title.val`；按会话统计用 `scripts/agent/session_cost.py`。
- **每步注入的提示词来源（实测 2026-10-06，2026-11-10 更新）**：项目根 `AGENTS.md`（已入库）与全局 `/root/.dsh/AGENTS.md`（仓库外，若存在则每步重发并计入上下文成本）。全局 Superpowers 已卸载，本项目不依赖其技能，按 `AGENTS.md` 与 `docs/compose/knowledge/*` 执行。
- **外部已起的 8099 实例本会话看不见也重启不了（实测 2026-10-05）**：bash 跑在 `bwrap --unshare-pid` 里，`pgrep`/`ss -ltnp` 看不到宿主 `server.py`，`./test_env.sh restart` 会以"端口被本命名空间外进程占用"拒绝。要验证改动就另起隔离实例：产物与配置都放 `run-logs/` 内，`DEBUG_CONFIG_FILE` 指向该配置，`scheduler.enable=false` 避免与宿主双跑定时任务，`redis.key_prefix`/`audit_db`/`static_cache` 也都指向该目录。
- **codegraph（本机 v1.4.0，实测 2026-10-06）**：**只索引 `.py` 与 `.js`/`.mjs`**，`.md`/`.json`/`.html`/`.css`/`.sh` 一律不索引（这些直接 grep/read）；`explore` 按代码词匹配，**纯中文问句 0 命中**（不是降级 grep 的理由）；**无守护进程、无自动同步** → 改完代码手动 `codegraph sync`；`codegraph index` 全量重建**必须在单条命令内跑完**（后台起会被沙箱杀掉、卡在 `state=indexing`，需 `codegraph unlock`）。命令表见 `09-agent-workflow.md`。
- **`edit` 锚点是闭区间（实测 2026-10-09）**：`anchor_from..anchor_to` 的锚点行本身会被替换，`replace_with` 必须写回锚点行内容；大段替换不确定时整文件 `write` 一次更省。
- **无头 Chrome 取证配方（实测 2026-10-09）**：命令行一次性模式 `--screenshot`/`--dump-dom` 在本容器**必挂**（`--headless=old` 是唯一稳定的一次性模式）；**不能用 `subprocess(capture_output=PIPE)`**（fork 出的子进程不关管道 → 假挂起到 timeout）；`--window-size`/`--virtual-time-budget` 与 `--screenshot` 同用也挂。稳定路线是 `--headless=new` + `--remote-debugging-port` + CDP（Node24 内置全局 `WebSocket` 即可连），但 **Chrome 须受管后台启动**、**CDP server 随 shell 退出被回收（禁跨命令复用）**。已封装为 `scripts/ui-v2/e2e/probe_computed_style.py`。
- **UI 取证的三个必踩坑（实测 2026-10-12，一次会话白跑了 6 轮）**：① **`server.py`、Chrome、e2e 脚本必须在同一条 bash 里起**（`--unshare-pid` 下跨调用看不见也杀不掉旧进程；`fuser`/`ss` 也无效）；② **8099 上可能赖着旧进程**，它照旧代码服务而不报绑端口错 → 验证改动**一律换新端口**（如 `PORT=8130`）+ `BASE=` 覆盖；③ **HTML 的 `<style>` 快照会滞后**：新增的 `__pycache__` 之外还有进程级 `_COMMON_ASSET_URLS` 缓存，**必须重启服务再验**，否则会在「改了却没生效」上兜圈（症状：页面里资产 hash 仍是旧值、新加的 `data-*` 属性不出现）。另外 `/tmp` 在每次调用间是独立 tmpfs，脚本产物**写 `run-logs/`**。
- **本地 debug 栈可直接用（实测 2026-10-05）**：调试配置是工作树里的 `app_config.debug.json`（gitignore），也是 `app_config.py` 的默认路径——不设任何环境变量即生效（Redis db0/前缀 `sr_debug`、sqlite `config.debug.db`、数据池指向 `127.0.0.1:3307/sqlreport_test`）。**`app_config.debug.json1` 是用户故意保留的切换副本（2026-10-20 确认），`scripts/perf/*.py` 用 `DEBUG_CONFIG_FILE=app_config.debug.json1` 指向它**；`.gitignore` 写 `app_config.debug.json*` 兜住所有副本（含真实 Redis 密码，严禁提交）；`DEBUG_CONFIG_FILE` 只在要换配置时设。
- **`run-logs/` 里的克隆副本会污染静态分析门禁（实测 2026-10-06，2026-10-20 复核）**：`IGNORE_DIRS`（`tests/bug_hunt/static_analyzer.py:38`）现已含 `run-logs`/`perf-logs`，这两个目录下的 `.py` 不再被扫；但 `git clone`/`worktree` 副本仍**一律放仓库外**（放进来会拖慢扫描、也可能踩其他门禁），不要为此放宽门禁。
- **`git update-index --chmod=±x <file>` 会把工作树内容重读进索引（实测 2026-10-05）**：用它修权限位噪音时会把该文件**全部未提交改动**一并暂存 → 提交后在干净检出上自测失败。正确做法：先精确暂存（`git add -p` / `git apply --cached`），权限位改用 `git update-index --chmod=-x --cacheinfo 100644,$(git rev-parse HEAD:<path>),<path>`；改完必须用 `git worktree add --detach <dir> HEAD` 验证「干净检出 HEAD 能自绿」。
- **GitHub 操作慢时用本机代理 `http://127.0.0.1:6012`（用户指示 2026-10-05）**：直连 `git clone` 极慢；设 `https_proxy`/`http_proxy`/`all_proxy` 后 API 秒级返回。**clone 类命令一律加 `timeout` 并放后台作业**。
- **GitHub 分支改名的重定向只覆盖网页/API，不覆盖 git refspec（实测 2026-10-05）**：`main` 改名 `V1` 后 `git ls-remote origin main` 为空、老 clone 的 `origin/main` 永不更新（假「Already up to date」）。冻结旧线的可核查依据是 `GET /repos/{o}/{r}/rules/branches/<branch>` 与真实 push 被拒（`GH013`）；**`git push --dry-run` 不触发规则检查，不能当冻结证据**。
- **浅克隆切分支必须先补 refspec（实测 2026-10-05）**：`git fetch origin V1` 只写 `FETCH_HEAD`，紧接 `checkout V1` 报 `pathspec ... did not match`；正确 `git fetch --depth 1 origin V1:refs/remotes/origin/V1 && git checkout -B V1 origin/V1`（见切换指南 Q10）。浅克隆往返切换时 `status` 报 diverged 属噪音。
- **硬性 #24/#25（2026-11-16 用户指示）**：修 BUG 先第一性原理+根因自证；PC↔移动端交互意图必须一致。
- **导出剪贴板默认标记 = 撇号（用户拍板 2026-10-29）**：三种标记（撇号/公式外壳/HTML）都做成导出选项，默认撇号——尽管实测 Excel/WPS 粘贴后撇号可见；同类「默认值与实测冲突」不再自行取舍。
- **`/config/reports` PC「定位滚动」= 右栏自身滚动（用户 2026-11-16 两次纠正）**：页头/左树固定、`window.scrollY` 恒 0，定位只滚 `.split-main`，禁 `scrollIntoView`；≤1024px/手机才回退整页。
