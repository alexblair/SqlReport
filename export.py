"""
export.py — CSV / JSON 导出功能

职责：
- 根据报表配置执行完整查询（不分页）
- 将结果导出为 CSV（字段带双引号，逗号分隔）或 JSON（行对象数组）
- 设置正确的 HTTP Content-Type 和 Content-Disposition 头
- 支持导出字符集选择（GBK / UTF8）
- 支持 JSON 智能去引号模式（smart_quotes 位图，字符串值按勾选形态去引号）
- 支持旧 json_no_quotes=1 URL 参数（兼容等价 smart_quotes=1,2,4 面板全开）
- 支持导出文件压缩为 ZIP 包（临时目录 -> ZIP -> 输出 -> 清理）

导出格式控制：
  /export?id=N              → CSV（默认）
  /export?id=N&format=json  → JSON

导出选项：
  charset=gbk|utf8          字符集（默认 gbk；**JSON 固定 utf-8，忽略该参数**——
                            与 API 侧 JSON 响应统一 UTF-8 的既有约定一致）
  smart_quotes=1,2,4        JSON 智能去引号（逗号分隔位图：1=十进制、2=科学计数法、4=千分位）
  json_no_quotes=1          旧「值无引号」参数，兼容等价 smart_quotes=1,2,4（面板全开）
  zip=1                     输出为 ZIP 压缩包

CSV 格式规范：
- 所有字段使用双引号包裹
- 逗号作为字段分隔符
- 字段内的双引号使用 "" 转义

JSON 格式规范：
- 顶层结构：{"报表名": [{"列名": 值}, ...]}
- 使用 json.dumps(ensure_ascii=False, indent=2) 序列化
- 字段值中的引号自动转义
"""

import csv
import io
import json
import logging
import os
import re
import shutil
import tempfile
import urllib.parse
import zipfile
from typing import Optional, Union
import db
import app_config
import report
from render import format_cell
from report import (parse_filters, parse_sorts, parse_result_index,
                   WRITE_DENIED_MESSAGE, parse_nested_filter)
from query_executor import sql_contains_write
from result_transform import select_columns, column_indices, transform_rows


# 导出取「全量行」用的 page_size 哨兵。Python 切片对超大 stop 会自动截到末尾，
# 10 亿行以上的报告不可能存在（内存先耗尽），故该值等价于「不翻页」。
_EXPORT_ALL_ROWS_PAGE_SIZE = 2 ** 31 - 1

# 导出出口形态与剪贴板文本标记方式（见 docs/compose/spec/2026-10-29-export-clipboard-design.md）
_EXPORT_TARGETS = ("file", "table", "text")
_EXPORT_MARKERS = ("quote", "formula", "html")


def _load_and_transform(sql_query: str, pool_config: dict,
                        filters=None,
                        columns: list[str] = None,
                        result_index: int = 0,
                        sorts=None,
                        max_rows: int = None,
                        nested_filter=None,
                        *, report_id: int = None,
                        report_config: dict = None,
                        conn=None) -> tuple:
    """
    执行查询并应用内存变换，返回导出所需的数据。

    两条数据来源（C-4）：

    1. **report_id 不为 None（生产路径）** —— 交给 `report.execute_report` 取数，
       复用 L1 进程缓存 / L2 Redis 快照，与报表页面、API 端点同源。改前本函数
       直接建连接查 MySQL、完全绕过三层缓存；基线实测导出 1519.7ms 是全站
       最大热点（spec §10.2 第 2 条）。
    2. **report_id 为 None（旧路径）** —— 自行建连接查 MySQL，行为与 C-4 之前
       完全一致，供不带报表上下文的旧调用方与既有测试使用。

    两导出函数（CSV / JSON）共用的后续流程：
    截断 → 内存筛选 → 排序 → 输出列确定（自定义列回退全部列）→ 列索引映射。

    返回 (output_columns, display_indices, rows, truncated)：
      output_columns — 最终输出列名列表（按用户自定义顺序）
      display_indices — output_columns 在 all_columns 中的索引列表
      rows — 已筛选/排序的行数据列表
      truncated — 查询结果是否发生过 max_rows 截断（False 表示未截断）

    ⚠️ report_config 必须传：execute_report 的全量输出护栏
    （allow_all_output / max_rows）由 report 参数驱动，传 None 等于护栏失效。
    """
    if report_id is not None:
        result = report.execute_report(
            report_id=report_id, sql_query=sql_query, pool_config=pool_config,
            page=1, page_size=_EXPORT_ALL_ROWS_PAGE_SIZE,
            filters=filters or [], sorts=sorts or [],
            active_index=result_index, report=report_config,
            nested_filter=nested_filter, conn=conn)
        # 越界回退 0（execute_report 内部已 clamp，这里再兜一层防御）
        idx = result_index if 0 <= result_index < len(result.results) else 0
        res = result.results[idx]
        all_columns = res["columns"]
        rows = res["rows"]
        # 截断 / 筛选 / 排序 / 嵌套筛选均已由 execute_report 应用，不得重复
        truncated = bool(result.truncated)
    else:
        _conn = db.create_mysql_connection(pool_config)
        try:
            results = db.execute_mysql_query(_conn, sql_query)
            if result_index >= len(results):
                result_index = 0
            all_columns = results[result_index]["columns"]
            rows = results[result_index]["rows"]
        finally:
            _conn.close()

        # PH-07 全量输出护栏：与报表页面/API 一致，原始行截断后再筛选/排序
        truncated = False
        if max_rows is not None and max_rows > 0 and len(rows) > max_rows:
            rows = rows[:max_rows]
            truncated = True

        # B7-4 收口：筛选 → 嵌套筛选 → 排序 统一走 result_transform.transform_rows
        # （与报表页面 / API 同一实现，硬性 #3）
        rows = transform_rows(rows, all_columns, filters, sorts, nested_filter)

    # 确定输出列（按用户自定义顺序，无效列名回退全部列）
    output_columns = select_columns(all_columns, columns)
    display_indices = column_indices(output_columns, all_columns)
    return output_columns, display_indices, rows, truncated

_DANGEROUS_LEADS = ("=", "+", "-", "@", "\t", "\r")

# 纯数字（整数/小数、可带符号）：虽以 + / - 开头但不是公式注入，中和必须豁免——
# 否则 -5、-1234.56 会变成文本，用户在 Excel 里求和得 0。
_PLAIN_NUMBER_RE = re.compile(r"^[+-]?\d+(\.\d+)?$")
# 纯整数：文本化（前导零 / 长编号）只认这种形态
_PLAIN_INTEGER_RE = re.compile(r"^[+-]?\d+$")


def needs_text_guard(value) -> bool:
    """纯数字且（前导零 或 有效位数 ≥ 16）时需要按文本保留。

    Excel 只有 15 位精度：18 位身份证/订单号直接粘会丢位，前导零会被当数字丢掉。
    """
    s = value if isinstance(value, str) else str(value)
    if not _PLAIN_INTEGER_RE.match(s):
        return False
    digits = s[1:] if s[:1] in ("+", "-") else s
    return (len(digits) > 1 and digits[0] == "0") or len(digits) >= 16


def needs_formula_neutralize(value) -> bool:
    """是否需要在 Excel 里中和公式引导符（纯数字豁免）。"""
    s = value if isinstance(value, str) else str(value)
    if not s or s[:1] not in _DANGEROUS_LEADS:
        return False
    return not _PLAIN_NUMBER_RE.match(s)


def apply_text_marker(text: str, marker: str) -> str:
    """按渠道给单元格加「按文本保存」标记。

    quote   → '000123     （最轻，但 Excel/WPS 粘贴后会显示撇号）
    formula → ="000123"   （被当公式求值成字符串，不露字符）
    html    → 原样返回     （由前端按 as_text 矩阵套 mso-number-format）
    """
    if marker == "formula":
        return '="' + text.replace('"', '""') + '"'
    if marker == "html":
        return text
    return "'" + text


def sanitize_csv_formula(value) -> str:
    """为以危险引导符开头、且不是纯数字的单元格加前缀 '，避免 Excel/WPS 当公式执行。"""
    s = value if isinstance(value, str) else str(value)
    if s[:1] in _DANGEROUS_LEADS and not _PLAIN_NUMBER_RE.match(s):
        return "'" + s
    return s

def rows_to_csv(header, rows, *, bom=True, quoting=csv.QUOTE_ALL,
                encoding="utf-8", lineterminator="\n",
                delimiter: str = ",",
                sanitize_formula: bool = False):
    """
    将表头与行数据序列化为 CSV 文本（导出 / API / 审计页三处共用的统一实现）。

    header: 表头列名列表。
    rows: 每行数据列表（按 header 顺序取值）。

    参数:
        bom: 为 True 时输出开头写入 \\ufeff BOM 字符（UTF-8 场景便于 Excel 识别）。
        quoting: csv 引号策略（默认 QUOTE_ALL 全字段加双引号）。
        encoding: "utf-8" 返回 str；"utf-8-sig" 返回 utf-8-sig 编码的 bytes
                  （自带 BOM 字节，等价于调用方自行 .encode("utf-8-sig")）。
        lineterminator: 行结束符（默认 "\\n"；需要 CRLF 时传 "\\r\\n"）。
        delimiter: 字段分隔符（默认 ","；表格粘贴模式传 "\t"）。
        sanitize_formula: 为 True 时对以危险公式引导符（= + - @ \t \r）开头的
                          单元格加前缀 '，避免 Excel/WPS 当公式执行（默认 False，
                          输出与不传该参数时逐字节一致）。

    返回 str（encoding="utf-8"）或 bytes（encoding="utf-8-sig" 时）。
    """
    output = io.StringIO()
    if bom:
        output.write("\ufeff")
    writer = csv.writer(output, delimiter=delimiter, quotechar='"',
                        quoting=quoting, lineterminator=lineterminator)
    if sanitize_formula:
        writer.writerow([sanitize_csv_formula(c) for c in header])
    else:
        writer.writerow(header)
    for row in rows:
        if sanitize_formula:
            writer.writerow([sanitize_csv_formula(c) for c in row])
        else:
            writer.writerow(row)
    content = output.getvalue()
    if encoding == "utf-8-sig":
        return content.encode("utf-8-sig")
    return content


def export_report_to_csv(sql_query: str, pool_config: dict,
                         filters=None,
                         columns: list[str] = None,
                         result_index: int = 0,
                         sorts=None,
                         max_rows: int = None,
                         _truncated_out: list = None,
                         nested_filter=None,
                         *, report_id: int = None,
                         report_config: dict = None,
                         conn=None,
                         sanitize_formula: bool = False,
                         bom: bool = True,
                         truncation_note: bool = True) -> str:
    """
    执行查询并将结果导出为 CSV 字符串。

    支持可选的 filters 参数（list[(col, op, val), ...]），
    在导出前按条件过滤数据行（与报表页面筛选行为一致）。
    columns: 自定义列列表（顺序 + 可见性），None 表示全部列。
    result_index: 多结果集时选择第几个结果（默认 0）。
    sorts: list[(col, dir), ...] 排序参数（与报表页面一致）。
    max_rows: 全量输出截断上限（None=不截断；>0 时原始行超过即截断，PH-07）。
    _truncated_out: 内部回传通道（list）；发生过截断时写入 [True]（供响应头标记）。
    sanitize_formula: 为 True 时逐单元格中和公式引导符（默认 False，字节不变）。

    返回完整的 CSV 文本（含 BOM + 表头行 + 数据行），
    以 UTF-8 字符串形式返回。
    发生 max_rows 截断时，末尾追加一行 "# " 开头的注释说明
    （spec ux-optimization 批次1#4：仅响应头 X-Export-Truncated 无法在
    本地打开文件时感知截断）。
    """
    output_columns, display_indices, filtered, truncated = _load_and_transform(
        sql_query, pool_config, filters, columns, result_index, sorts,
        max_rows=max_rows, nested_filter=nested_filter,
        report_id=report_id, report_config=report_config, conn=conn)
    if truncated and _truncated_out is not None:
        _truncated_out.append(True)

    # 序列化为 CSV（QUOTE_ALL 全字段加双引号 + BOM + "\n" 行尾，与既有输出一致）
    rows_out = [[row[i] for i in display_indices] for row in filtered]
    content = rows_to_csv(output_columns, rows_out, bom=bom,
                          quoting=csv.QUOTE_ALL, lineterminator="\n",
                          sanitize_formula=sanitize_formula)
    if truncated and truncation_note:
        content += (f"# 注意：查询结果超过 {max_rows} 行上限，"
                    f"已截断为前 {max_rows} 行数据\n")
    return content


def build_table_payload(output_columns, rows, *, text_guard: bool = False,
                        sanitize_formula: bool = False, marker: str = "quote"):
    """把结果集转成「粘贴进表格」模式的两份表示。

    返回 (header_cells, matrix_cells, as_text)：
      header_cells — 表头单元格文本
      matrix_cells — 数据单元格文本（已加标记；格内 TAB 已换成空格，Excel 会吞 TAB）
      as_text      — 与 matrix_cells 同形的布尔矩阵，True 表示「这格要按文本保存」
                     （marker=html 时前端据此套 mso-number-format，服务端不加字符标记）
    """
    header = [format_cell(c) for c in output_columns]
    matrix, as_text = [], []
    for row in rows:
        row_cells, row_flags = [], []
        for value in row:
            text = format_cell(value).replace("\t", " ")
            marked = False
            if text_guard and needs_text_guard(text):
                text = apply_text_marker(text, marker)
                marked = True
            if sanitize_formula and not marked and needs_formula_neutralize(text):
                text = apply_text_marker(text, marker)
                marked = True
            row_cells.append(text)
            row_flags.append(marked)
        matrix.append(row_cells)
        as_text.append(row_flags)
    return header, matrix, as_text


def table_payload_to_tsv(header, matrix) -> str:
    """表格粘贴模式的 TSV：TAB 分隔、CRLF、QUOTE_MINIMAL、无 BOM、末行不带换行。

    QUOTE_MINIMAL 会给含 TAB/引号/换行的单元格加引号并双写引号——Excel/WPS 的
    粘贴解析器认这套（格内换行能还原）。
    """
    output = io.StringIO()
    writer = csv.writer(output, delimiter="\t", quotechar='"',
                        quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow(header)
    for row in matrix:
        writer.writerow(row)
    text = output.getvalue()
    # 末行不留换行：否则 Excel 粘贴后多一个空行
    return text[:-2] if text.endswith("\r\n") else text


def _escape_html(text: str) -> str:
    """HTML 文本转义（只转 & < >，引号留着更易读）。"""
    return (str(text).replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;"))


def table_payload_to_html(header, matrix, as_text) -> str:
    r"""把表格载荷渲染成可直接放进剪贴板的 HTML `<table>` 片段。

    `as_text` 为 True 的单元格套 `mso-number-format:'\@'`（Excel/WPS 的文本格式），
    不依赖任何前缀字符；格内换行转 `<br>`。
    """
    parts = ['<table border="0" cellspacing="0" cellpadding="2"><tr>']
    for cell in header:
        parts.append("<td><b>%s</b></td>" % _escape_html(cell))
    parts.append("</tr>")
    for row_idx, row in enumerate(matrix):
        parts.append("<tr>")
        for col_idx, cell in enumerate(row):
            body = _escape_html(cell).replace("\n", "<br>")
            flags = as_text[row_idx] if row_idx < len(as_text) else []
            if col_idx < len(flags) and flags[col_idx]:
                parts.append('<td style="mso-number-format:\'\\@\'">%s</td>' % body)
            else:
                parts.append("<td>%s</td>" % body)
        parts.append("</tr>")
    parts.append("</table>")
    return "".join(parts)


def export_report_to_table(sql_query: str, pool_config: dict,
                           filters=None,
                           columns: list[str] = None,
                           result_index: int = 0,
                           sorts=None,
                           max_rows: int = None,
                           _truncated_out: list = None,
                           nested_filter=None,
                           *, report_id: int = None,
                           report_config: dict = None,
                           conn=None,
                           marker: str = "quote",
                           text_guard: bool = False,
                           sanitize_formula: bool = False):
    """执行查询并返回表格粘贴模式的数据：(header, matrix, as_text, truncated)。"""
    output_columns, display_indices, filtered, truncated = _load_and_transform(
        sql_query, pool_config, filters, columns, result_index, sorts,
        max_rows=max_rows, nested_filter=nested_filter,
        report_id=report_id, report_config=report_config, conn=conn)
    if truncated and _truncated_out is not None:
        _truncated_out.append(True)
    rows_out = [[row[i] for i in display_indices] for row in filtered]
    header, matrix, as_text = build_table_payload(
        output_columns, rows_out, text_guard=text_guard,
        sanitize_formula=sanitize_formula, marker=marker)
    return header, matrix, as_text, truncated


def export_report_to_json(sql_query: str, pool_config: dict,
                          report_name: str,
                          filters=None,
                          smart_quote_flags: int = 0,
                          columns: list[str] = None,
                          result_index: int = 0,
                          sorts=None,
                          max_rows: int = None,
                          _truncated_out: list = None,
                          nested_filter=None,
                          *, report_id: int = None,
                          report_config: dict = None,
                          conn=None) -> str:
    """
    执行查询并将结果导出为 JSON 字符串。

    支持可选的 filters 参数（list[(col, op, val), ...]），
    在导出前按条件过滤数据行（与报表页面筛选行为一致）。
    columns: 自定义列列表（顺序 + 可见性），None 表示全部列。
    result_index: 多结果集时选择第几个结果（默认 0）。
    sorts: list[(col, dir), ...] 排序参数（与报表页面一致）。
    max_rows: 全量输出截断上限（None=不截断；>0 时原始行超过即截断，PH-07）。
    _truncated_out: 内部回传通道（list）；发生过截断时写入 [True]（供响应头标记）。

    当 smart_quote_flags>0 时，启用「智能去引号」模式：字符串值按位图勾选形态
    （1=十进制数字、2=科学计数法、4=千分位数字）判定裸输出，命中形态执行合法化
    转换（去逗号/去前导 +/去前导零）并经 RFC 8259 校验，失败回退带引号；未勾选
    形态与含非数字内容的值保持带引号。输出永远合法 JSON。原生数字（int/float/
    Decimal）恒按标准 JSON 输出数字。与 API 端点共用
    app_config.serialize_smart_quotes 单一实现。

    JSON 格式：
    {
      "报表名": [
        {"列A": 值, "列B": "文本"},
        ...
      ]
    }
    发生 max_rows 截断时，顶层额外携带 "_meta" 元信息对象
    （{"truncated": true, "max_rows": N}，spec ux-optimization 批次1#4）；
    未截断时不输出 "_meta"，结构保持不变。
    """
    output_columns, display_indices, filtered, truncated = _load_and_transform(
        sql_query, pool_config, filters, columns, result_index, sorts,
        max_rows=max_rows, nested_filter=nested_filter,
        report_id=report_id, report_config=report_config, conn=conn)
    if truncated and _truncated_out is not None:
        _truncated_out.append(True)

    # 构建行对象数组
    rows_data = []
    for row in filtered:
        obj = {}
        for col, idx in zip(output_columns, display_indices):
            if smart_quote_flags > 0:
                # 智能去引号模式：保留原始值，序列化时统一判定
                obj[col] = row[idx]
            else:
                # 全部转为字符串（原有行为）
                obj[col] = format_cell(row[idx])
        rows_data.append(obj)

    # 顶层结构：以报表名（清理后）作为数据键
    safe_name = report_name.strip().replace(" ", "_").replace("-", "_")
    payload = {safe_name: rows_data}
    if truncated:
        if safe_name == "_meta":
            # 极端撞名（报表名恰为 "_meta"）：跳过注入避免覆盖数据键
            # （独立找茬高危项；响应头 X-Export-Truncated 仍兜底标记）
            logging.warning(
                "export_report_to_json: 报表名 %r 与 _meta 键冲突，"
                "文件内截断标记跳过", report_name)
        else:
            payload["_meta"] = {"truncated": True, "max_rows": max_rows}

    if smart_quote_flags > 0:
        output = app_config.serialize_smart_quotes(
            payload, flags=smart_quote_flags, indent=2)
    else:
        output = json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
        )
    return output


def _encode_content(content: str, charset: str) -> bytes:
    """
    将字符串内容编码为指定字符集的字节。

    charset 支持 'gbk' 和 'utf8'。
    GBK 编码时仅移除开头的 BOM 字符（\ufeff），因为 GBK 不支持该字符；
    正文中间合法出现的 \ufeff 必须保留（B8-3：原 replace 会误删数据）。
    编码失败时使用 replace 策略。
    """
    if charset == "utf8":
        return content.encode("utf-8")
    # GBK 编码：只剥离开头 BOM（CSV 导出时写入的 \ufeff 不可编码为 GBK），
    # 不得用 replace —— 那会连带删除单元格内合法的 U+FEFF
    clean = content.lstrip("\ufeff")
    return clean.encode("gbk", errors="replace")


def _build_export_filename(report_name: str, report_id: int,
                           export_format: str, is_zip: bool) -> tuple[str, str, str]:
    """
    构建导出文件名。

    返回 (raw_name, ascii_name, encoded_name) 三元组，
    用于 Content-Disposition 头。
    """
    ext = ".zip" if is_zip else f".{export_format}"
    raw_name = f"{report_name}{ext}"
    ascii_name = f"report_{report_id}{ext}"
    encoded_name = urllib.parse.quote(raw_name, safe='')
    return raw_name, ascii_name, encoded_name


def _create_temp_zip(content_bytes: bytes, filename: str,
                     zip_filename: str) -> bytes:
    """
    将字节内容写入临时文件，创建 ZIP 压缩包，返回 ZIP 字节。

    ⚠️ 安全要点（B3，CWE-22）：`filename` 来自用户填写的报表名，**不可**直接
    用作磁盘落点名——含 `../` 或绝对路径时会写到 tmpdir 之外。故：
      - 磁盘落点用固定常量名（`payload<ext>` / `payload.zip`），与报表名无关；
      - `arcname` 仍传原名，因此**用户看到的 ZIP 内文件名与改动前完全一致**。

    函数结束后清理临时目录和临时文件。
    """
    tmpdir = None
    try:
        tmpdir = tempfile.mkdtemp(prefix="report_export_")
        # 落盘名与用户可控值解耦：只借用扩展名，其余一律常量
        _, ext = os.path.splitext(filename)
        disk_name = "payload" + ext
        tmpfile_path = os.path.join(tmpdir, disk_name)
        with open(tmpfile_path, "wb") as f:
            f.write(content_bytes)

        # zip 文件自身也用固定名
        zip_path = os.path.join(tmpdir, "payload.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(tmpfile_path, arcname=filename)   # ← 原名进条目名

        # 读取 ZIP 内容
        with open(zip_path, "rb") as f:
            zip_data = f.read()
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)

    return zip_data


def handle_export(conn, query: str,
                  pool_override: Optional[dict] = None
                  ) -> tuple[int, Union[str, bytes], dict]:
    """
    处理导出请求。

    解析以下查询参数：
      id             — 报表 ID（必需）
      format         — csv 或 json（默认 csv）
      charset        — gbk 或 utf8（默认 utf8）
      smart_quotes   — 智能去引号位图（逗号分隔整数列表，如 1,4 → 十进制+千分位；仅 JSON 格式解析）
      json_no_quotes — 旧「值无引号」参数；=1 时兼容等价 smart_quotes=1,2,4（面板全开，
                       与 smart_quotes 同传时以本参数为全开）
      zip            — 为 1 时输出 ZIP 压缩包
      f_COL          — 筛选值（多字段）
      op_COL         — 筛选操作符（缺省为 contains）

    返回：
      (HTTP 状态码, 内容/错误信息, 响应头 dict)
      当返回 ZIP 时，内容为 bytes 类型。
    """
    qs = urllib.parse.parse_qs(query, keep_blank_values=True)

    if "id" not in qs or not qs["id"][0]:
        return 400, "缺少报表 ID 参数", {}

    report_id = app_config.safe_int(qs["id"][0], None)
    if report_id is None:
        return 400, "无效的报表 ID", {}

    report_config = db.get_report(conn, report_id)
    if not report_config:
        return 404, "报表不存在", {}

    if pool_override:
        pool_config = pool_override
    else:
        pool_config = db.get_pool(conn, report_config["pool_id"])
        if not pool_config:
            return 404, f"报表 '{report_config['name']}' 关联的连接池不存在", {}

    # 解析筛选参数（从查询字符串，与报表页面一致）
    filters = parse_filters(qs)

    # 解析排序参数（与报表页面共享 parse_sorts）
    sorts = parse_sorts(qs)

    # 解析嵌套筛选参数（FR-013）：URL 编码 JSON 条件树；非法格式返回 400
    nested_filter = None
    try:
        nested_filter = parse_nested_filter(qs)
    except ValueError as ve:
        try:
            _err = json.loads(ve.args[0])
            _msg = _err.get("errors", [{}])[0].get("message", "嵌套筛选格式有误")
        except Exception:
            _msg = "嵌套筛选格式有误"
        return 400, f"嵌套筛选格式有误：{_msg}", {}

    # 解析自定义列参数
    custom_columns = None
    use_custom_cols = qs.get("use_custom_cols", [None])[0] == "1"
    cols_raw = qs.get("cols", [])
    if use_custom_cols and cols_raw and cols_raw[0]:
        custom_columns = [urllib.parse.unquote(c) for c in cols_raw[0].split(",")]

    # 解析导出选项
    export_format = "csv"
    fmt_vals = qs.get("format", [])
    if fmt_vals and fmt_vals[0].lower() == "json":
        export_format = "json"

    charset = "gbk"
    charset_vals = qs.get("charset", [])
    if charset_vals and charset_vals[0].lower() in ("utf8", "utf-8"):
        charset = "utf8"

    # JSON 固定 UTF-8（RFC 8259；与 api_handler 全部 JSON 响应 application/json; charset=utf-8 一致）。
    # 导出面板虽仍显示字符集选项，但选 JSON 时会被前端置为 UTF-8 并禁用；此处再兜一层，
    # 直接构造 URL（如 /export?format=json&charset=gbk）也一定是 UTF-8。
    if export_format == "json":
        charset = "utf8"

    json_no_quotes = False
    if qs.get("json_no_quotes", [None])[0] == "1":
        json_no_quotes = True

    is_zip = False
    if qs.get("zip", [None])[0] == "1":
        is_zip = True
    sanitize_formula = False
    if qs.get("sanitize_formula", [None])[0] == "1":
        sanitize_formula = True

    # 出口形态：file（默认，下载文件）/ table（粘贴进 Excel 的表格）/ text（原文）
    target = (qs.get("target", ["file"])[0] or "file").strip().lower()
    if target not in _EXPORT_TARGETS:
        target = "file"
    # 文本标记方式：仅 table 生效（file 恒 formula，text 忽略）
    marker = (qs.get("marker", ["quote"])[0] or "quote").strip().lower()
    if marker not in _EXPORT_MARKERS:
        marker = "quote"
    if target == "file":
        marker = "formula"
    # 长编号 / 前导零按文本保留
    text_guard = qs.get("text_guard", [None])[0] == "1"

    # 多结果集索引
    result_index = parse_result_index(qs)

    # PH-05 写护栏：导出走独立连接路径，同样按规则拦截
    # （allow_write=0 且报表 SQL 含写语句 → 拒绝导出，与页面/API 一致）
    if not int(report_config.get("allow_write", 1) or 0) \
            and sql_contains_write(report_config["sql_query"]):
        return 403, WRITE_DENIED_MESSAGE, {}

    # PH-07 全量输出护栏：allow_all_output=0 且 max_rows>0 → 截断至 max_rows
    # （与报表页面 execute_report 语义一致；存量报表缺字段按存量语义不截断）
    export_limit = None
    if not int(report_config.get("allow_all_output", 1) or 0):
        m = int(report_config.get("max_rows") or 0)
        if m > 0:
            export_limit = m
    truncated_sink = []

    # 智能去引号位图（仅 JSON 有意义，提前算好供 file / text 两条出口共用）。
    # 兼容映射：旧「值无引号」json_no_quotes=1 等价面板全开（0b111）；
    # 两者同传时以 json_no_quotes=1 为全开，否则使用 smart_quotes 参数。
    smart_quote_flags = 0
    if export_format == "json":
        if json_no_quotes:
            smart_quote_flags = (app_config.SMART_FLAG_DECIMAL
                                 | app_config.SMART_FLAG_SCIENTIFIC
                                 | app_config.SMART_FLAG_THOUSAND)
        else:
            sq_vals = qs.get("smart_quotes", [])
            if sq_vals and sq_vals[0]:
                try:
                    for tok in sq_vals[0].split(","):
                        v = int(tok)
                        if not 1 <= v <= 7:
                            raise ValueError(tok)
                        smart_quote_flags |= v
                except ValueError:
                    # 任一元素非法（非整数或超出位 1/2/4 范围）→ 整体视为 0
                    smart_quote_flags = 0

    # 执行导出
    table_content_type = "text/plain; charset=utf-8"
    table_rows = table_cols = 0
    try:
        if target == "table":
            header, matrix, as_text, _trunc = export_report_to_table(
                report_config["sql_query"], pool_config, filters,
                custom_columns, result_index, sorts=sorts,
                max_rows=export_limit, _truncated_out=truncated_sink,
                nested_filter=nested_filter,
                report_id=report_id, report_config=report_config, conn=conn,
                marker=marker, text_guard=text_guard,
                sanitize_formula=sanitize_formula)
            table_rows, table_cols = len(matrix), len(header)
            if marker == "html":
                # HTML 模式：直接给 <table> 片段（不塞 JSON——前端只负责把它写进剪贴板）
                content = table_payload_to_html(header, matrix, as_text)
                table_content_type = "text/html; charset=utf-8"
            else:
                content = table_payload_to_tsv(header, matrix)
        elif target == "text":
            # 原文模式：与文件导出同内容，去掉 BOM 与截断尾注（剪贴板是 Unicode 文本）
            if export_format == "json":
                content = export_report_to_json(
                    report_config["sql_query"], pool_config,
                    report_config["name"], filters,
                    smart_quote_flags=smart_quote_flags,
                    columns=custom_columns, result_index=result_index,
                    sorts=sorts, max_rows=export_limit,
                    _truncated_out=truncated_sink, nested_filter=nested_filter,
                    report_id=report_id, report_config=report_config, conn=conn)
            else:
                content = export_report_to_csv(
                    report_config["sql_query"], pool_config, filters,
                    custom_columns, result_index, sorts=sorts,
                    max_rows=export_limit, _truncated_out=truncated_sink,
                    nested_filter=nested_filter,
                    report_id=report_id, report_config=report_config, conn=conn,
                    sanitize_formula=sanitize_formula,
                    bom=False, truncation_note=False)
        elif export_format == "json":
            content = export_report_to_json(
                report_config["sql_query"], pool_config,
                report_config["name"], filters,
                smart_quote_flags=smart_quote_flags,
                columns=custom_columns, result_index=result_index,
                sorts=sorts, max_rows=export_limit,
                _truncated_out=truncated_sink, nested_filter=nested_filter,
                report_id=report_id, report_config=report_config, conn=conn)
        else:
            content = export_report_to_csv(
                report_config["sql_query"], pool_config, filters,
                custom_columns, result_index, sorts=sorts,
                max_rows=export_limit, _truncated_out=truncated_sink,
                nested_filter=nested_filter,
                report_id=report_id, report_config=report_config, conn=conn,
                sanitize_formula=sanitize_formula)
    except Exception as e:
        return 500, f"导出失败: {e}", {}

    # 剪贴板出口：不带 Content-Disposition，回文本/JSON + 供前端校验的头
    if target in ("table", "text"):
        headers = {
            "Content-Type": (table_content_type if target == "table"
                             else "text/plain; charset=utf-8"),
            "X-Export-Chars": str(len(content)),
        }
        if target == "table":
            headers["X-Export-Rows"] = str(table_rows)
            headers["X-Export-Cols"] = str(table_cols)
        if truncated_sink:
            headers["X-Export-Truncated"] = "1"
        return 200, content.encode("utf-8"), headers

    # 构建 Content-Disposition 文件名
    raw_name, ascii_name, encoded_name = _build_export_filename(
        report_config["name"], report_id, export_format, is_zip)

    if is_zip:
        # 编码内容为字节，打包为 ZIP
        content_bytes = _encode_content(content, charset)
        # 压缩包内文件使用原始扩展名（.csv 或 .json），而非 .zip
        inner_filename = f"{report_config['name']}.{export_format}"
        zip_data = _create_temp_zip(content_bytes, inner_filename, raw_name)

        headers = {
            "Content-Type": "application/zip",
            "Content-Disposition": (
                f'attachment; filename="{ascii_name}"; '
                f"filename*=UTF-8''{encoded_name}"
            ),
        }
        if truncated_sink:
            headers["X-Export-Truncated"] = "true"
        return 200, zip_data, headers

    # 非 ZIP 模式：根据字符集编码内容
    content_bytes = _encode_content(content, charset)

    if export_format == "json":
        content_type = "application/json"
    else:
        content_type = "text/csv"

    charset_label = "utf-8" if charset == "utf8" else "gbk"
    headers = {
        "Content-Type": f"{content_type}; charset={charset_label}",
        "Content-Disposition": (
            f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{encoded_name}"
        ),
    }
    if truncated_sink:
        headers["X-Export-Truncated"] = "true"

    return 200, content_bytes, headers
