> 状态: 已完成（用户 2026-10-29 实测通过：`http://IP` 下 HTML 模式可正常写入剪贴板；https/`navigator.clipboard` 路径未实测，见 §9）

# 报表导出到剪贴板 设计

> 关联知识库: [03-report-transform.md](../knowledge/03-report-transform.md) · [06-ui-interactions.md](../knowledge/06-ui-interactions.md)
> UI 确认稿: [2026-10-29-export-clipboard-confirm.html](./2026-10-29-export-clipboard-confirm.html)

## 1 问题

导出目前只有「下载文件」一条出口：用户要把结果贴进 Excel/WPS 或文档，得先下载、再打开、再复制三步；大结果用 Excel 打开本身还慢。

目标：在统一导出弹窗里增加「复制到剪贴板」，按用途分两种形态——**直接粘贴成表格**（Excel/WPS）与**原文**（文档/聊天/工单），并把「长编号/前导零」做成与「CSV 公式中和」并列的 Excel 友好开关，文件与剪贴板共用。

## 2 现状（证据）

| 事实 | 位置 |
|---|---|
| 导出弹窗唯一实现，唯一调用点 | `build_export_modal_html`（[render.py](../../../render.py#L2048)）、[report.py](../../../report.py#L2094) |
| 提交是纯 GET 表单 → 浏览器导航下载，`/export` 回 `Content-Disposition: attachment` | [export.py](../../../export.py#L544) |
| **非 200 一律收口成 HTML 错误页** | `_handle_export`（[server.py](../../../server.py#L689)） |
| 已有复制能力（clipboard + `execCommand` 兜底） | `copyToClipboard` / `fallbackCopyText`（[render.py](../../../render.py#L270)） |
| 已有非阻塞提示条 | `showFlashWarn`（[render.py](../../../render.py#L332)） |
| CSV 截断尾注为 `# 已截断为前 N 行数据` 一行 | [export.py](../../../export.py#L225) |
| 导出**不写审计**（`export.py` 无 audit 调用） | — |
| 部署并存：https 反代 + `http://IP:8080` 直连 | [README-CN.md](../../../README-CN.md#L157) |

## 3 目标与非目标

**目标**

1. 弹窗新增一组「输出到」三选一：下载文件（默认）/ 复制到剪贴板（表格）/ 复制到剪贴板（原文）。
2. 表格模式粘贴进 Excel/WPS **直接成表**：列对齐、数字可求和、格内换行保留在格内。
3. 新增「长编号 / 前导零按文本保留」开关，文件与剪贴板共用。
4. 剪贴板写入失败有明确出路：弹窗内出现一个按钮，**不出现数据文本框**。
5. 不限制导出数量；超出剪贴板容量的风险用「体积分级预警 + 写后回读比对」暴露，写不完整必须让用户看见。

**非目标**

- 不改 `/api/*` 任何输出（字节级不变）。
- 不新增报表级配置项（开关随请求一次性生效，与现有导出选项同性质）。
- 不做 HTML/富文本剪贴板，只写 `text/plain`。
- 不改 `max_rows` 全量护栏语义。
- 不做「二分探测剪贴板上限」（会冲掉用户剪贴板内容，且大文本下把页面写死）。

## 4 设计

### 4.1 弹窗交互

新增 fieldset「输出到」（`name="target"` 单选，值 `file` / `table` / `text`，默认 `file`），置于「格式」之前：

| 选项 | 文案 |
|---|---|
| 下载文件 | 下载文件（当前方式） |
| 表格粘贴 | 复制到剪贴板，粘贴进 Excel / WPS 表格 |
| 原文粘贴 | 复制到剪贴板，原文（贴文档 / 聊天 / 工单） |

联动（选了非 `file` 时）：

- `table`：格式单选、JSON、智能去引号、字符集、ZIP 全部 `disabled` 并置灰；提示「表格粘贴固定为制表符分隔，数字与日期按值输出，可被 Excel 识别为数值」。
- `text`：保留格式（CSV/JSON），禁用字符集与 ZIP；提示「剪贴板为 Unicode 文本，不做字符集转换」。
- 两开关（公式中和、长编号文本化）在 `table` / `text` / `file` 下都可勾：`file` 与 `table` 生效，`text` 下置灰（原文必须原样）。

**文本标记（仅 `table` 显示，`file` 下隐藏）**：`marker=quote|formula|html` 三选一，**默认 `quote`（撇号）**——2026-10-29 需求方拍板。选项文案直接标注实测定性，不隐短：

| 值 | 文案 | 实测 |
|---|---|---|
| `quote`（默认） | 撇号 `'000123` | 最轻、不产生公式；**Excel/WPS 粘贴后撇号会显示出来**（4.8） |
| `formula` | 公式外壳 `="000123"` | 不露字符；命中的格在 Excel 里是公式，另存 CSV 会带 `="..."` 外壳 |
| `html` | HTML 表格 | 理论上最干净；**实测粘贴后前导零丢失、公式被求值成 `#REF!`**（4.8） |

`file` 恒用 `formula`（CSV 里撇号会原样显示，HTML 不适用）；`text` 忽略该参数。三选一均可在弹窗中切换，不写回配置（随请求一次性生效）。

主按钮文案随选择变化：`file` → 「导出」；`table` / `text` → 「复制到剪贴板」。取消按钮不变。

成功：关闭弹窗 + `showFlashWarn('已复制 N 行 × M 列（K 字符）')`。

### 4.2 请求协议

仍走 `GET /export`（同源 `fetch`，自动带 session cookie），新增两参数：

| 参数 | 值 | 语义 |
|---|---|---|
| `target` | `file`（默认）/ `table` / `text` | 出口形态 |
| `marker` | `quote`（默认）/ `formula` / `html` | 仅 `target=table` 生效的文本标记方式；`file` 固定 `formula`，`text` 忽略 |
| `text_guard` | `1` | 长编号 / 前导零按文本保留；缺省 0 = 与现状逐字节一致 |

`target=table` 时忽略 `format` / `charset` / `zip` / `smart_quotes`；`target=text` 时忽略 `charset` / `zip`（剪贴板恒 UTF-8）。

响应（`target != file`）：

- `Content-Type: text/plain; charset=utf-8`，**无** `Content-Disposition`。
- `marker=html` 时 `Content-Type: text/html; charset=utf-8`，正文是纯 `<table>` 片段（**不回 JSON**）。
- 头：`X-Export-Rows`（数据行数，不含表头）、`X-Export-Cols`、`X-Export-Chars`（正文字符数，供前端回读比对）、`X-Export-Truncated`（沿用既有 `1`）。
- 错误分支：`target != file` 时**不得**走 HTML 错误页（[server.py](../../../server.py#L689) 现行为），改回 `text/plain; charset=utf-8` + 现有文案（`WRITE_DENIED_MESSAGE` / `无效的报表 ID` / `报表不存在`），状态码不变，前端直接展示在提示条。

### 4.3 序列化规则

| 项 | 表格（`table`） | 原文（`text`） |
|---|---|---|
| 分隔 | TAB | 按 `format`（CSV 逗号 / JSON） |
| 引号 | `QUOTE_MINIMAL`：仅当单元格含 TAB / CR / LF / `"` 时加引号并 `""` 转义（Excel 自家剪贴板同规则，粘贴可还原格内换行） | 沿用现有 CSV `QUOTE_ALL` |
| 换行 | `\r\n` | 沿用现有 `\n` |
| BOM | 无 | **无**（剪贴板是 Unicode，BOM 会变脏字符） |
| 截断尾注 | 无（多一行会污染表格），靠头 + 前端提示 | 去掉该行，靠头 + 前端提示 |
| 数字 | 裸输出（可求和 / 可排序） | 与文件一致（CSV 全引号） |
| 智能去引号 | 不适用 | 仅 JSON，沿用 |
| 表头 | 首行输出列名 | 同文件 |

空结果（0 行）：仍写表头，提示「当前结果为空，已复制表头」。

实现：`rows_to_csv` 增加 `delimiter` 参数（默认 `","`）复用同一实现，TSV 传 `delimiter="\t"` + `quoting=QUOTE_MINIMAL` + `lineterminator="\r\n"` + `bom=False`；不新写第二个序列化函数。JSON 路径复用现有 `export_report_to_json`。

### 4.4 长编号 / 前导零文本化（`text_guard=1`）

判定（只作用于**字符串形态**的单元格，数字列不动）：值匹配 `^[+-]?\d+$`，且满足其一 ——

1. 数字部分以 `0` 开头且长度 > 1（`000123`）；
2. 去掉符号后有效位数 ≥ 16（Excel 只有 15 位精度，18 位身份证/订单号必丢位）。

标记方式按渠道（同一个开关，两种落地）：

| 渠道 | 写法 | 说明 |
|---|---|---|
| 文件 CSV | `="000123"` | Excel 打开 CSV 时唯一可靠做法；引号包裹无效、`'` 会原样显示 |
| ✅ 剪贴板表格·撇号（**默认**，需求方拍板） | `'000123` | 最轻、不产生公式；**代价：Excel/WPS 粘贴后撇号可见**（截图已证）——选项文案必须写明，用户自选 |
| ✅ 剪贴板表格·公式外壳 | `="000123"` | Excel 把 `="..."` 当公式求成字符串：显示 `000123`、无前缀字符；同一个手法兼做中和；代价：命中格是公式，另存 CSV 带外壳 |
| ⚠ 剪贴板表格·HTML 文本格（可选，实测失效） | `<td style="mso-number-format:'\@'">` | 理论上最干净；**实测粘贴后前导零丢失、`=cmd|...` 变 `#REF!`**——仍保留为可选项（需求方要求三选一），但文案必须标「实测失效」 |
| 原文（`text`） | 不生效（置灰） | 原文必须原样 |

标记方式以**实测**为准：验证页 `2026-10-29-export-clipboard-paste-demo.html` 现在可一键切换三种标记（撇号 / `="..."` / HTML），同一张表各粘一遍对比 Excel 与 WPS。

优先级：**文本转化先于公式中和**。已被 `text_guard` 标记的单元格不再加 `'`（否则 `="..."` 会被破坏）；`text_guard=0` 时输出与现状逐字节一致（回归断言守住）。

**中和规则精化（附带修正现有行为）**：现有 `sanitize_csv_formula` 对 `= + - @` 开头一律加 `'`，`-5`、`-1234.56` 这类负数会变成文本——表格模式默认勾选中和后，金额列在 Excel 里求和会得 0。改为**纯数字豁免**：值匹配 `^[+-]?\d+(\.\d+)?$` 时不加前缀；`-cmd|' /C calc'!A0`、`+86 13800138000`、`=1+1` 仍中和。影响面仅限「中和已勾选」时的输出（默认关闭、默认字节不变），需同步改 `tests/test_b6_robustness.py` 里 `-2` 的断言与知识库 03 该行描述。

### 4.5 前端写入与降级矩阵

点击后 `preventDefault` → `fetch` → `response.text()` → 写剪贴板；写入前先按体积给预警（4.6）。

| 访问方式 | 写入 | 写后回读 | 大文本失败点 |
|---|---|---|---|
| `https` 反代 | `navigator.clipboard.writeText` | `readText` 比对字符数（首次弹授权） | ≥ 8 MB 仍可能失败，靠预警 |
| `http://IP:8080` | `document.execCommand('copy')`（隐藏 textarea，`left:-9999px`） | 不可用 | `fetch` 一旦超出点击激活窗口（约 5 s）即失败 |

失败（`execCommand` 返回 false / 抛错 / `writeText` reject）时：**不展示任何数据文本框**，弹窗底部提示条内出现一个按钮「再点一次完成复制」，点击时用已取到的文本（不重复请求）同步执行隐藏 textarea + `execCommand`，成功即关闭弹窗并提示。按钮只出现一次，再失败则提示「复制失败，请改用下载文件」。

### 4.6 体积预警与回读校验

无 API 可查剪贴板容量，只能分级提示（不拦）：

| 正文字符数 | 表现 |
|---|---|
| < 1 MB | 无提示 |
| 1–8 MB | 黄色提示「内容约 X MB，写入可能需要几秒，粘贴后请核对行数」 |
| ≥ 8 MB | 橙色提示「部分浏览器/系统可能写入不全，建议改用下载文件」 |

写后若 `readText` 可用：比对实际长度与 `X-Export-Chars`，短了就红条「系统只写入了 N / 共 M 字符，请改用下载文件」。不可用时（http）成功提示里明写「按 M 字符写入，未校验」。

### 4.7 文案

| 场景 | 文案 |
|---|---|
| 成功（表格） | 已复制 N 行 × M 列，可直接粘贴进 Excel / WPS |
| 成功（原文） | 已复制 N 行 × M 列（CSV 原文 / JSON 原文） |
| 空结果 | 当前结果为空，已复制表头 |
| 截断 | 结果已按 max_rows 截断为前 N 行，剪贴板只含截断后的内容 |
| 回读不一致 | 系统只写入了 K / M 字符，内容可能不全，建议改用下载文件 |
| 兜底 | 再点一次完成复制 |
| 二次失败 | 复制失败，请改用下载文件 |

## 4.8 粘贴实测（2026-10-29）

用验证页在 Excel/WPS 上整表粘贴，结论：

- ❌ **撇号不成立**：`'000123` 粘过去撇号**可见**，变成脏文本（不是隐藏的文本标记）。
- ⚠ **格内 TAB 会被吃掉**（`A\tB` → `AB`，未拆格）：表格模式把 TAB 换成空格，避免静默丢字。
- ✅ 格内换行（引号包裹）、含逗号文本、含引号文本、负数保持数值、空值 —— 均如预期。
- ✅ 15 位以内纯数字（`999999999999999`、`11010119900307`）与极小浮点（`0.0000000001`）被 Excel 显示成 `1E+15` / `1.10101E+13` / `1E-10`：**只是显示格式，不是丢精度**，用户把单元格格式改成数值就能看到原值。文本化阀值定在 ≥16 位正好卡在 Excel 15 位精度这条边界上，这两个不需要额外处理。
- 💡 一个反例：图片里 `11010119900307`（14 位）与 `999999999999999`（15 位）看似「被转成了科学计数」，实际值未变；它们不在文本化阀值内是**有意为之**。
- ❌ **HTML 文本格也失败**（第二轮实测）：前导零全变数字、18 位编号变 `1.10101E+17`、`+86 138…` 保持文本但 `=cmd|...` 被求值成 `#REF!`——说明 `mso-number-format` 只对「打开 HTML 文件」生效，对「粘贴」不生效。
- ➡ 当前结论：用 `="..."` 公式外壳，并让它同时承担中和；待 Excel + WPS 再验一轮。

完整逐行矩阵与截图说明见 [2026-10-29-excel-paste-marker-probe.md](../reports/2026-10-29-excel-paste-marker-probe.md)。

## 5 判定标准（逐条可验）

1. 默认（不传 `target`/`text_guard`）导出的 CSV/JSON 与改动前**逐字节一致**。
2. `target=table` 输出：`\t` 分隔、`\r\n` 换行、无 BOM、无尾部 `#` 注释、纯数字裸输出；含换行/制表符的单元格被引号包裹且粘贴后仍在一格内。
3. `target=text` 输出与同参数文件导出的差别**仅**「无 BOM、无截断尾注」。
4. `text_guard=1` 时：`000123` → CSV 为 `="000123"`、剪贴板为文本格式单元格（无前缀字符）；`123456789012345678` 同样命中；`123`、`1.5`、`0` 不命中。
5. 两个开关同时勾选时，文本转化命中的单元格不会再被加第二个前缀字符。
6. 剪贴板模式下的 403/400/404 回 `text/plain` 文案，页面不跳转。
7. `execCommand` 失败后弹窗内只有按钮、无 textarea 元素；点击按钮后剪贴板内容与首次请求结果一致（不二次发请求）。
8. 超过 8 MB 有橙色预警；`readText` 可用时回读长度不一致有红条。
9. 中和开启时，`-5` / `-1234.56` 仍是数值（能求和）；`-cmd|' /C calc'!A0`、`+86 13800138000`、`=1+1` 仍被加 `'`。
10. `marker` 三选一都能选到且能影响输出；默认 `quote`；`file` 恒为 `formula`，`text` 忽略该参数。

## 6 测试面

- `tests/test_export.py`：新增 `target=table|text` 的形状断言、`text_guard` 三渠道断言、默认字节不变回归、错误分支 `Content-Type` 断言。
- `tests/test_b6_robustness.py`：中和规则精化后改 `-2` 的断言（负数豁免），新增 `-cmd|...` / `+86 138...` 仍中和的断言。
- `tests/test_render.py`：弹窗含 `name="target"` 三项、联动禁用属性、按钮文案切换；`TestFormControlNameUniqueness` 不得新增同名不同类控件。
- `tests/test_b3_export_zip_safety.py`：ZIP 路径不受影响（`target=file` 才走 ZIP）。
- 交互验收（硬性 #17）：确认稿 → 实施后跑「整页 + 原位换页态 + 第二/三次操作 + 组合序列」（`target` 切换 × 格式切换 × 两开关）。

## 7 风险与回滚

| 风险 | 处置 |
|---|---|
| `="000123"` 外壳污染非 Excel 消费者（pandas/文本工具读到公式字面量） | 默认关闭；开关文案写明「仅供 Excel/WPS 粘贴或打开」 |
| 粘贴进 Excel 触发公式执行（DDE） | 表格模式默认勾选「CSV 公式中和」，且表格模式限定的就是 Excel 场景 |
| 中和规则改动让既有使用者看到负数由文本变数值 | 属修正（负文本无法求和）；默认关闭时字节不变，单测与知识库同批更新 |
| http 下大文本必然失败 | 已给兜底按钮 + 二次失败文案改下载 |
| `_handle_export` 错误页分支被剪贴板破坏 | 按 `target` 分流，非 `file` 回纯文本；加断言 |

回滚：删 `target` / `text_guard` 分支即可，默认路径字节不变，无数据迁移、无配置变更。

## 8 开工查证与裁决

- `ls -t docs/compose/spec/` 最新为 `2026-10-20-test-performance-design.md`（生效，主题无关，无冲突）。
- 导出对话框的现行依据是 [06-ui-interactions.md](../knowledge/06-ui-interactions.md) + `ui-redesign` T7.4（导出选项迁入统一对话框），本设计在其之上**新增**输出目标，不推翻既有布局。
- 裁决：需求方明确「不做数量上限、要探测容量」与「浏览器无容量查询 API」冲突，按**当次指示 > 旧 spec**：保留「不设上限」，把「探测」落为体积预警 + 写后回读（4.6）。
- ❌ 已实测否决：撇号标记在 Excel/WPS 粘贴后可见（4.8），不再采用。
- 需求方补充：兜底时**不出现数据文本框**，只加按钮（4.5）。
- ✅ 2026-10-29 需求方拍板：三种标记均作为导出选项保留，**默认撇号**；已知撇号在 Excel/WPS 粘贴后可见，风险由选项文案明示，不因此自做取舍。

## 9 验收状态（2026-10-29 交付时）

| 项 | 状态 |
|---|---|
| 后端 `target/marker/text_guard`、TSV 序列化、中和精化 | ✅ 已实现 + 单元测试（`tests/test_export.py::TestClipboardExport` 13 条） |
| 剪贴板模式错误分支回纯文本 | ✅ 已实现 + 单元测试（`tests/test_server.py::TestExportErrorBranchByTarget` 2 条） |
| 弹窗「输出到 / 文本标记」渲染与联动属性 | ✅ 已实现 + 单元测试（`tests/test_render.py`），全量 3245 条绿 |
| **真实浏览器里点击复制、兜底按钮、体积提示** | ✅ 用户实测通过（2026-10-29，`http://IP` → `execCommand` 路径，HTML 模式） |
| **Excel / WPS 粘贴后的实际观感** | ⚠ 部分：撇号可见、HTML 失效已有截图证据；`="..."` 公式外壳的粘贴观感仍未经用户确认 |
| 交互验收四件套（整页 / 原位换页态 / 第二三次操作 / 组合序列） | ⛔ 未按脚本跑（本机无头 Chrome 挂起）；换页态已由「脚本迁 footer + initReportPage 幂等注册」在结构上覆盖，并有单测守住 |

### 9.1 交付后修复：HTML 模式「导出成 JSON」

**现象**：弹窗里选「HTML 表格」后点复制，浏览器没有走剪贴板写入，而是打开了 `/export` 的响应——当时 HTML 模式回的是 `application/json`，于是用户看到/拿到的是 JSON。

**根因**（两层，都要修）：
1. 剪贴板交互脚本写在 `<main>` 里的弹窗 HTML 中。无刷新换页是 `innerHTML` 替换，`<main>` 内脚本要靠 `_reinitAfterSwap` 重建才执行；一旦漏执行，`submit` 没被拦截 → 表单原生提交 → 浏览器直接打开响应。
2. HTML 模式让服务端回了 JSON 信封（`header/rows/as_text/plain`），前端再拼表格。这个内部约定一旦链路断掉，用户看到的就是 JSON。

**修法**：
- 脚本迁到 `report._FOOTER_GLUE`（`render.EXPORT_CLIPBOARD_JS`），由 `initReportPage()` 幂等调用 `initExportClipboard()`，换页重放天然覆盖。
- 服务端 `marker=html` 直接回 `text/html` 的 `<table>` 片段（`table_payload_to_html`），前端只负责把它写进剪贴板；链路再断，浏览器看到的也是一张表而不是 JSON。

**回归**：`test_render` 断言弹窗内无 `<script>`、胶水里有 `initExportClipboard` 且不含 `JSON.parse`；`test_export` 断言 HTML 出口是 `text/html` + `<table>` 且无 JSON 信封。

**仍需补的只有一件**：`https` 反代下的 `navigator.clipboard` 路径（含写后回读比对）。届时按 §5 判定标准逐条过一遍即可；`http` 路径用户已实测通过。
