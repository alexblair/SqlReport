"""
report.py — 报表页面处理

职责：
- 报表选择（根据配置显示下拉列表）
- 缓存原始 SQL 查询结果，避免重复查询数据库
- 在缓存结果上执行**多字段**内存排序、**多字段**模糊筛选、分页
- 完整分页控制（显示总页数、跳转任意页）

URL 路由：
  GET /report                       → 报表选择页
  GET /report?id=N                  → 展示第 N 个报表的第一页
  GET /report?id=N&page=P           → 第 P 页
  GET /report?id=N&sort=COL&dir=asc → 按 COL 单列排序
  GET /report?id=N&sort=C1&dir=asc&sort=C2&dir=desc → 多列排序
  GET /report?id=N&f_name=alice     → name 列模糊筛选
  GET /report?id=N&f_name=alice&f_age=30 → 多字段同时筛选
  POST /report（action=refresh_cache） → 重建缓存后 302 回跳（破坏性操作 POST 化）
  POST /report/preview              → 预览模式：不保存配置，临时以 POST 表单中的 SQL 查看

兼容旧格式：
  GET /report?id=N&f_col=name&f_q=alice →（自动转为 f_name=alice）
"""

import logging
import re
import urllib.parse
import time
import threading
import json
import db
from typing import Optional
import redis_cache
import static_cache
import app_config
import config_db
from result_transform import (select_columns,
                              calc_total_pages, invalid_numeric_filters,
                              NUMERIC_FILTER_OPS,
                              validate_nested_filter, column_indices,
                              transform_rows)
from query_executor import (sql_contains_write, sql_has_persistent_write,
                            sql_has_write_statement)

# PH-05 写操作护栏：拦截与警示共用文案（页面 flash / API 结构化错误 / 导出拒绝一致）
WRITE_DENIED_MESSAGE = "该报表包含写操作语句且未开启『允许执行写操作』"
WRITE_ALLOWED_BANNER = "本报表包含写操作语句，执行会修改数据库数据"
# 报表页顶部警示条共享样式（预览模式警示条与写操作警示条共用，防样式漂移）
_BANNER_STYLE = "padding:6px 12px;border-radius:6px;margin-bottom:10px;font-size:13px;font-weight:600"

# 从 render.py 导入常量和渲染函数（移走了纯 HTML 生成逻辑）
from render import (
    _COMMON_JS,
    _SQL_HIGHLIGHT_JS,
    _SQL_FORMATTER_JS,
    _icon,
    render_page_header,
    render_page_footer,
    _OP_MAP, DEFAULT_OP, _escape, format_cell, js_arg,
    build_filter_params as _build_filter_params,
    build_cols_param as _build_cols_param,
    build_pagination_html as _build_pagination,
    build_redis_banners_html as _build_redis_banners,
    build_debug_section_html, build_memo_section_html,
    build_current_rules_section_html,
    build_report_preset_item_html,
    build_result_selector_html, build_cache_badge_html,
    build_sort_bar_html, build_table_header_html, build_table_body_html,
    build_controls_bar_html, build_export_modal_html,    filter_hidden_inputs,
    build_field_settings_panel_html,
    build_sort_settings_panel_html, build_filter_form_html,
    PRESETS_CSS,
    build_filter_action_html, build_clear_filters_href,
    build_report_switcher_html,
    build_api_urls_section_html,
    build_cell_pop_html, build_flash_html,
    EXPORT_CLIPBOARD_JS,
    _MD_CSS,
)
import markdown_render

# ===================================================================
# 缓存（FILTER_OPS / _OP_MAP / DEFAULT_OP 已移至 render.py）
# ===================================================================


# 派生态缓存（C-3）：每个 CachedResult 最多保留多少个 (筛选,排序) 组合的结果。
# 每个条目是一个 N 长度的行指针列表（复用原始行，不拷贝行数据），
# 10 万行 ≈ 800KB/条目，故取 8 条作上限（≈6.4MB/报表）。
_DERIVED_CACHE_MAX = 8


class CachedResult:
    """单次报表查询的缓存结果，保存原始 SQL 返回的全量数据（支持多结果集）。

    `derived` 是**派生态缓存**（C-3）：键为 (filters, sorts, nested_filter) 的
    规范化元组，值为「已筛选已排序的全量行列表」。它挂在本对象上而不是独立的
    全局缓存，因此天然与 L1 同生共死——L1 每次 set 新建 CachedResult，旧对象
    连同派生态一起被回收；L1 TTL 过期或逐出，派生态随之消失。派生态绝不会
    比 L1 活得久，严格保持「进程内看不到别的进程经 scheduler 刷新 Redis
    快照」这一既有语义。

    该字段**绝不进入任何序列化路径**（Redis 快照只取 results/sql_query/
    updated_at/config_version/truncated）。
    """

    __slots__ = ("results", "sql_query", "timestamp", "source",
                 "source_timestamp", "truncated", "derived")

    def __init__(self, results: list[dict], sql_query: str,
                 source: str = None, source_timestamp: float = None,
                 truncated: bool = False, derived: dict = None):
        """
        results: [{"columns": [...], "rows": [...]}, ...]
        source: 数据原始来源（redis / mysql），F5 刷新后保留源头信息
        source_timestamp: 原始来源的时间戳（Redis 快照的 updated_at）
        truncated: 写入时是否发生过 max_rows 截断（PH-06 全量输出护栏）
        derived: 派生态缓存，键为 (filters, sorts, nested_filter) 规范化元组
        """
        self.results = results
        self.sql_query = sql_query
        self.timestamp = time.time()
        self.source = source
        self.source_timestamp = source_timestamp
        self.truncated = truncated
        self.derived = derived if derived is not None else {}


class QueryCache:
    """
    报表查询结果缓存。

    将原始 SQL 查询结果（全量行）保存在内存中，后续的排序/筛选/分页
    均在缓存数据上操作，避免对 MySQL 数据库产生重复压力。

    线程安全：ThreadingHTTPServer 下多个请求可能并发读写同一缓存项，
    所有操作均在锁内进行（get 的过期逐出与 SQL 变更逐出非原子，
    无锁时并发逐出同一项会抛 KeyError）。
    """

    def __init__(self, ttl: int = 300):
        """ttl: 缓存有效期（秒），默认 5 分钟"""
        self._cache: dict[int, CachedResult] = {}
        self._ttl = ttl
        self._lock = threading.Lock()

    def get(self, report_id: int,
            sql_query: str = None) -> CachedResult | None:
        with self._lock:
            cached = self._cache.get(report_id)
            if cached is None:
                return None
            if time.time() - cached.timestamp > self._ttl:
                del self._cache[report_id]
                return None
            if sql_query is not None and cached.sql_query != sql_query:
                del self._cache[report_id]
                return None
            return cached

    def set(self, report_id: int, results: list[dict],
            sql_query: str, source: str = None,
            source_timestamp: float = None,
            truncated: bool = False) -> None:
        with self._lock:
            self._cache[report_id] = CachedResult(results, sql_query, source,
                                                   source_timestamp,
                                                   truncated)

    def invalidate(self, report_id: int) -> None:
        with self._lock:
            self._cache.pop(report_id, None)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()


# 全局缓存实例
_query_cache = QueryCache()


# ===================================================================
# URL 参数工具（URL 工具函数已移至 render.py，通过别名保持 API 兼容）
# ===================================================================


def parse_filters(qs):
    """
    从 parse_qs 结果中解析多字段筛选参数。

    新格式（推荐）：
      f_{col}=value    筛选值
      op_{col}=op      操作符（缺省为 contains）
      例：f_age=100&op_age=gt   → age > 100
          f_name=alice           → name 包含 alice

    旧格式（兼容）：
      f_col=name&f_q=alice（仅单字段有效）

    返回 list[(col, op, val), ...]
    """
    # 第一步：收集筛选值 f_{col}=val
    f_values: dict[str, str] = {}
    excl = frozenset(("f_col", "f_q", "filters"))
    for key, values in qs.items():
        if not key.startswith("f_") or key in excl:
            continue
        colname = urllib.parse.unquote(key[2:])
        if values and values[0]:
            f_values[colname] = values[0]

    # 第二步：收集操作符 op_{col}=op
    op_values: dict[str, str] = {}
    for key, values in qs.items():
        if not key.startswith("op_") or key in ("op_col", "op_q"):
            continue
        colname = urllib.parse.unquote(key[3:])
        if values and values[0] in _OP_MAP:
            op_values[colname] = values[0]

    # 旧格式兼容
    if not f_values:
        f_cols = qs.get("f_col", [])
        f_qs = qs.get("f_q", [])
        for c, q in zip(f_cols, f_qs):
            if q:
                f_values[c] = q

    filters = []
    for col, val in f_values.items():
        op = op_values.get(col, DEFAULT_OP)
        filters.append((col, op, val))
    # 单独的操作符也需要输出（如 isempty/notempty 可能无值）
    for col, op in op_values.items():
        if col not in f_values and op != "nofilter":
            filters.append((col, op, ""))
    filters = [(c, o, v) for c, o, v in filters if o != "nofilter"]
    return filters


_parse_filters = parse_filters  # 向后兼容别名


def parse_nested_filter(qs) -> dict | None:
    """从 URL 参数解析嵌套筛选（report 页 / 导出共用，FR-005/FR-007/FR-013）。

    qs 为 parse_qs 结果；读取 nested_filter（URL 编码 JSON），urllib.parse.unquote
    解码后 json.loads。解析后调用 validate_nested_filter() 校验；校验失败抛 ValueError，
    荷载为结构化错误 JSON（{valid:false, errors:[...]}）。无参数或空（{}）返回 None。
    """
    raw_list = qs.get("nested_filter")
    if not raw_list:
        return None
    raw = raw_list[0]
    if not raw:
        return None
    try:
        parsed = json.loads(urllib.parse.unquote(raw))
    except (json.JSONDecodeError, ValueError):
        raise ValueError(json.dumps({
            "valid": False,
            "errors": [{
                "path": "nested_filter",
                "message": "nested_filter 不是合法 JSON",
                "suggestion": "请传入 URL 编码的 JSON 条件树，例如 "
                              '{"op":"and","conditions":[{"col":"姓名","op":"contains","value":"张"}]}',
            }],
        }, ensure_ascii=False))
    if not parsed:
        return None
    res = validate_nested_filter(parsed)
    if not res.get("valid"):
        raise ValueError(json.dumps(res, ensure_ascii=False))
    return parsed


# UI 报表页「每页显示多少条」的硬上限（用户裁决，B6-7）。
# 前端下拉仅提供 [10, 20, 50, 100, 200]，但 URL/POST 可传任意大值 → 会一次性
# 物化并渲染整表；此上限封死该放大路径。
MAX_UI_PAGE_SIZE = 1000


def _clamp_ui_page_size(value: int) -> int:
    """仅用于 UI 输入夹紧；不适用于导出全量、API 翻页、报表配置的「允许全部输出」。"""
    return max(1, min(int(value), MAX_UI_PAGE_SIZE))


def parse_sorts(qs):
    """
    从 parse_qs 结果中解析多字段排序参数。

    格式：sort=col1&dir=asc&sort=col2&dir=desc  (repeated)
    返回 list[(col, dir), ...] 按原始优先级从低到高排列。
    同一列名重复时，保留第一个出现的位置优先级，使用最后一个方向。
    """
    sorts = [(c, d) for c, d in
             zip(qs.get("sort", []), qs.get("dir", []))
             if d in ("asc", "desc")]
    # 去重：保留第一出现的位置，使用最后一出现的方向
    result: list[tuple[str, str]] = []
    for c, d in sorts:
        found = False
        for i, (xc, xd) in enumerate(result):
            if xc == c:
                result[i] = (c, d)
                found = True
                break
        if not found:
            result.append((c, d))
    return result


_parse_sorts = parse_sorts  # 向后兼容别名


def _parse_cols(qs, all_columns: list[str]) -> list[str]:
    """
    从 parse_qs 结果中解析自定义列顺序参数。

    格式：cols=col1,col2,col3
    返回实际要显示的列名列表（按用户指定顺序）。
    仅保留 all_columns 中存在的列名，忽略无效列名。
    若未传 cols 参数或为空，返回 all_columns（默认显示全部）。
    """
    cols_raw = qs.get("cols", [])
    if not cols_raw or not cols_raw[0]:
        return list(all_columns)
    requested = [urllib.parse.unquote(c) for c in cols_raw[0].split(",")]
    return select_columns(all_columns, requested)


def _qs_val(qs: dict, key: str, default: str = None) -> Optional[str]:
    """从 parse_qs 结果中安全取第一个值"""
    vals = qs.get(key, [])
    return vals[0] if vals else default


def parse_result_index(qs: dict, key: str = "result", default: int = 0) -> int:
    """从 parse_qs 结果中安全解析结果集索引，非法值回退 default。"""
    if key in qs and qs[key][0]:
        try:
            return max(0, int(qs[key][0]))
        except ValueError:
            return default
    return default


def parse_result_names(raw: str, count: int = None) -> list[str]:
    """解析结果集名称文本（每行一个，剔除空行）。

    count 给定时补齐/截断到该数量，缺名自动补"结果{i+1}"（i 从 0 起）。
    """
    names = [n.strip() for n in raw.split("\n") if n.strip()]
    if count is None:
        return names
    return [names[i] if i < len(names) else f"结果{i + 1}" for i in range(count)]


def parse_freeze(qs, max_cols: int) -> tuple[int, bool]:
    """解析 freeze=N（固定显示列前 N 列）。

    返回 (freeze_cols, explicit)：explicit 表示 URL 显式给了合法/可解析的 freeze 参数。
    非法值/缺省返回 (0, False)；显式负数按 0 处理但仍视为显式；越界 clamp 到 0..max_cols。
    """
    raw = _qs_val(qs, "freeze")
    if raw is None or raw == "":
        return 0, False
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 0, False
    if n < 0:
        n = 0
    return min(n, max(0, int(max_cols))), True


# ===================================================================
# HTML 模板（CSS）
# ===================================================================
# 公共 CSS（reset/body/navbar/container/card/btn/table/flash/empty-state/
# sql-hl/pagination/jump-box 等）统一来自 render._COMMON_CSS，
# 此处仅保留报表页特有类，经 render_page_header(extra_css=...) 追加。

# 报表页样式已并入 render._COMMON_CSS（第 22 节）：页面级补丁下线（spec 2026-09-30-ui-v2-design §5.2）


# _PAGE_HEADER 已删除：页面头部（<head>/导航栏/公共 CSS）统一由
# render.render_page_header 生成，见 _render_page_header()。


# 常见 MySQL 错误码 → 用户可读文案（spec ux-optimization 批次3#10）。
# 数值 errno 优先取异常属性，其次从消息文本 "(HY000)" 形式代码正则提取。
_DB_ERRNO_HINTS = {
    1064: "SQL 语法有误，数据库无法解析这条语句",
    1146: "查询的数据表不存在：表可能已被删除或改名",
    1054: "查询的字段不存在：列可能已被删除或改名",
    1142: "数据库权限不足：当前账号无权访问该表",
    1044: "数据库权限不足：当前账号无权访问该库",
    1045: "数据库账号或密码被拒绝：请检查连接池配置",
    2003: "无法连接数据库：目标库暂时不可用，请稍后重试或联系管理员",
    2005: "数据库地址无法识别：请检查连接池主机配置",
    1205: "数据库锁等待超时：可能有其他任务占用该表，请稍后重试",
    # 批次5#18（spec ux-optimization）：read_timeout 触发的查询超时
    1969: "查询超时：数据量过大或数据库繁忙，请缩小筛选范围后重试",
}

# 消息文本命中即视为读取超时（部分驱动/包装异常不携带 errno 1969）
_READ_TIMEOUT_MSG_MARKERS = ("Read timed out",)


def _error_errno(e: Exception, raw: str) -> int:
    """从异常属性或消息文本中取 MySQL 数值错误码，取不到返回 None。

    两种形态都认：异常自带 `errno` 属性；文本里的 "(HY000)" 括注码与行首裸码。
    供 humanize_db_error 与 error_guide 共用，避免两处正则各写一遍而漂移。
    """
    errno = getattr(e, "errno", None)
    if isinstance(errno, int):
        return errno
    m = re.search(r"\((\d{4})\)", raw) or re.match(r"^(\d{4})\s", raw)
    return int(m.group(1)) if m else None


def humanize_db_error(e: Exception) -> tuple[str, str]:
    """把数据库异常翻译为用户可读文案。

    返回 (friendly, raw)：friendly 为人话主文案；raw 为原始错误文本，
    供页面折叠展示与技术排查。未识别的异常原样返回（不制造虚假解释）。
    批次5#18：errno 1969 或消息含 "Read timed out" 时映射为查询超时人话。
    """
    raw = str(e)
    errno = _error_errno(e, raw)
    hint = _DB_ERRNO_HINTS.get(errno)
    if not hint and any(marker in raw for marker in _READ_TIMEOUT_MSG_MARKERS):
        hint = _DB_ERRNO_HINTS[1969]
    if not hint:
        return raw, raw
    return hint, raw


# 执行失败「错误引导」字典（spec 2026-10-19 错误引导确认稿 v2）。
# 结构：title（发生了什么）/ cause（可能原因）/ fix（如何解决）。
# - 数字键与 _DB_ERRNO_HINTS 一一对应：主文案取自那张表，避免两处文案各写一份而漂移；
# - "unknown" 兜底：主文案用调用方传入的 friendly（humanize 对未识别异常原样返回）；
# - 维护约定：出现新的错误类型只在此加词条，渲染层不改（禁止散落 if-else）。
#   用户原话（2026-10-19）：要时刻理解「用户是不懂你的程序的，你需要给他最精准的
#   解决方案，引导他解决问题，而不是仅仅抛出错误」。
_ERROR_GUIDES = {
    "write_denied": {
        "title": "写操作被拦截",
        "message": WRITE_DENIED_MESSAGE,
        "cause": "系统判定这条 SQL 含写语句（INSERT/UPDATE/DELETE/DDL 等），"
                 "而报表配置里没有勾选「允许执行写操作」。",
        "fix": "先确认这条 SQL 是否确实要写库：确实要写，勾选「允许执行写操作」保存；"
               "如果它只是查询，说明写判定可能有误，请把下方原始错误发给管理员复核。",
    },
    "pool_missing": {
        "title": "报表关联的连接池不存在",
        "message": "这条报表绑定的连接池不存在",
        "cause": "连接池可能已被删除或改名，报表仍指向旧的连接池编号。",
        "fix": "先到「配置管理 → 连接池」确认可用的连接池，"
               "再在本报表编辑页重新选择并保存。",
    },
    "1064": {
        "title": "SQL 语法错误（1064）",
        "cause": "SQL 里可能有拼写错误、缺少逗号、括号不匹配，"
                 "或用了当前 MySQL 版本不支持的写法。",
        "fix": "对照下方原始错误里 near 后面的片段定位出错处，修正 SQL 后保存。",
    },
    "1146": {
        "title": "数据表不存在（1146）",
        "cause": "SQL 引用的表可能已被删除或改名，"
                 "也可能引用了别的库却没写库名前缀。",
        "fix": "核对 FROM / JOIN 里的表名与库名（跨库需写成 库名.表名）。",
    },
    "1054": {
        "title": "字段不存在（1054）",
        "cause": "SQL 引用的列可能已被删除或改名，"
                 "也可能是列名大小写、表别名写错。",
        "fix": "核对 SELECT / WHERE / ORDER BY / GROUP BY 里用到的列名。",
    },
    "1142": {
        "title": "数据库权限不足（1142）",
        "cause": "该报表所用连接池的数据库账号没有访问这张表的权限。",
        "fix": "确认 SQL 需要的库表后，联系管理员为对应连接池账号授权；"
               "若只是临时查看，可改用有权限的库表。",
    },
    "1044": {
        "title": "数据库权限不足（1044）",
        "cause": "该报表所用连接池的数据库账号没有访问这个库的权限。",
        "fix": "联系管理员为对应连接池账号授权，或改用可访问的库。",
    },
    "1045": {
        "title": "账号或密码被拒绝（1045）",
        "cause": "连接池里保存的账号/密码与数据库实际不一致，密码可能已被修改。",
        "fix": "由管理员到「配置管理 → 连接池」核对账号与密码（本报表 SQL 无需改动）。",
    },
    "2003": {
        "title": "无法连接数据库（2003）",
        "cause": "数据库没启动、网络不通，或连接池里的主机/端口配置有误。",
        "fix": "稍后重试；仍失败请管理员在「配置管理 → 连接池」核对主机与端口。",
    },
    "2005": {
        "title": "数据库地址无法识别（2005）",
        "cause": "连接池里填的主机名无法解析，可能是拼写错误或 DNS 不可用。",
        "fix": "请管理员在「配置管理 → 连接池」把主机改成 IP 或正确域名后重试。",
    },
    "1205": {
        "title": "锁等待超时（1205）",
        "cause": "有其它任务正在修改该表并持有锁。",
        "fix": "稍后重试；频繁出现请让管理员确认是否有长事务占用这张表。",
    },
    "1969": {
        "title": "查询超时（1969）",
        "cause": "数据量过大、缺少可用索引，或数据库当前繁忙。",
        "fix": "先加上筛选条件或缩小时间范围再试；"
               "长期如此需优化 SQL（命中索引字段、拆子查询）。",
    },
    "unknown": {
        "title": "未识别的错误",
        "message": None,   # 兜底：直接用调用方传入的 friendly（通常即原始错误文本）
        "cause": "系统暂时没有这类错误的对应说明。",
        "fix": "核对 SQL 与所用连接池是否匹配；仍无法解决，"
               "请把下方原始错误信息发给管理员。",
    },
}


def error_guide(friendly: str, raw: str, error: Exception = None,
                guide_key: str = "") -> dict:
    """挑选错误引导词条，返回 {key, title, message, cause, fix}。

    优先级：显式 guide_key（调用方已定性，如连接池缺失）> 异常类型（PermissionError
    即写操作拦截）> 错误码 > unknown 兜底。数字词条的主文案统一取自
    `_DB_ERRNO_HINTS`，两个函数都不会各写一份人话。
    """
    key = guide_key
    if not key:
        if isinstance(error, PermissionError):
            key = "write_denied"
        else:
            errno = _error_errno(error, raw)
            key = str(errno) if errno is not None and str(errno) in _ERROR_GUIDES else "unknown"
    guide = _ERROR_GUIDES.get(key) or _ERROR_GUIDES["unknown"]
    message = guide.get("message")
    if not message and str(key).isdigit():
        message = _DB_ERRNO_HINTS.get(int(key))
    if not message:
        message = friendly or raw
    return {"key": key, "title": guide["title"], "message": message,
            "cause": guide["cause"], "fix": guide["fix"]}


def render_sql_error_section(friendly: str, raw: str, report_id: int = 0,
                             error: Exception = None,
                             guide_key: str = "") -> str:
    """渲染执行失败区块：发生了什么 + 可能原因 + 如何解决 + 折叠的原始错误。

    报表存在（report_id > 0）时一律带【编辑】入口：文案内的【编辑】与右侧按钮指向
    同一编辑页、新窗口打开——用户看到报错时能当场去改，而不是拿着错误信息无处可去。
    引导文案来自 `_ERROR_GUIDES` 字典（spec 2026-10-19 错误引导 v2）。
    """
    guide = error_guide(friendly, raw, error, guide_key)
    try:
        rid = int(report_id or 0)
    except (TypeError, ValueError):
        rid = 0
    action = ""
    tail = ""
    if rid > 0:
        url = f"/config/reports/{rid}/edit"
        action = (f'<div class="flash-actions">'
                  f'<a href="{url}" class="btn btn-outline btn-sm" target="_blank" '
                  f'rel="noopener">{_icon("edit")}编辑报表</a></div>')
        tail = (f' 需要修正这条报表时，点击 <a href="{url}" target="_blank" '
                f'rel="noopener">【编辑】</a> 打开该报表的编辑页（新窗口），'
                f'改完保存后回到本页重新执行即可。')
    return ('<div class="flash flash-error"><div class="grow">'
            f'<div class="flash-title">查询执行失败：{_escape(guide["message"])}</div>'
            f'<div class="flash-hint"><strong>可能原因</strong>：'
            f'{_escape(guide["cause"])}</div>'
            f'<div class="flash-hint"><strong>如何解决</strong>：'
            f'{_escape(guide["fix"])}{tail}</div>'
            '<details class="flash-details"><summary>查看原始错误信息</summary>'
            f'<pre>{_escape(raw)}</pre></details></div>{action}</div>')


def _render_page_header(title: str = None, body_class: str = "report-page report-data-active") -> str:
    """报表页头部：公共 CSS（render._COMMON_CSS）+ 报表页特有 CSS + 代码高亮 CSS + Markdown 排版 CSS + 导航高亮。

    批次6#27a：title 可选传入（如报表名），默认保持站点标题。
    body_class：数据页签工作区占满视口所需的 body 状态类；切到其它页签由 gotoTab 移除。
    """
    return render_page_header(title=title or "SqlReport", active_nav="report",
                              extra_css=markdown_render.codehilite_css() + _MD_CSS + PRESETS_CSS,
                              body_class=body_class)


def _js_string(s: str) -> str:
    r"""把 Python 字符串安全内嵌进 <script> 的 JS 字符串字面量。

    json.dumps 保证引号/控制字符转义；再对 HTML 敏感字符做 unicode 转义
    （如 \u003c 形式），防止 </script>、<!-- 等序列提前闭合脚本上下文。
    """
    out = json.dumps(str(s), ensure_ascii=False)
    for ch, esc in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"),
                    ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
        out = out.replace(ch, esc)
    return out


# 报表页胶水 JS（字段面板/排序/结果切换/调试格式化/触屏筛选）。
# ui-redesign C16：不再内联 _COMMON_JS（公共 JS 统一外链单轨）；
# SQL 高亮/格式化仍按需随页面 defer 加载（C12）。
#
# mermaid 初始化片段（报表页单一来源）：startOnLoad 必须为 false——备注/接口页卡初始
# display:none，隐藏容器里量测全 0，mermaid 会渲染成 16×16 空图并打上 data-processed
# （之后 mermaid.run 会跳过它），故改由页卡可见时渲染（见 _FOOTER_GLUE.renderTabMermaid）。
_MERMAID_INIT_JS = ('mermaid.initialize({ startOnLoad: false, '
                    'securityLevel: "strict" });')
_FOOTER_GLUE = r"""
/* ---- 无刷新导航 ---- */
 /* 统一委托给公共 JS 的 _swapMain：换页后由 _reinitAfterSwap 重跑 <main> 内联脚本并
    重新初始化（历史缺陷：这里曾自己复制一份 innerHTML 替换、不做任何重初始化，
    导致「应用字段设置后再拖拽排序失效」「换页后导出对话框联动失效」）。 */
 function navigateTo(url, replace) {
   if (typeof _swapMain === 'function') {
     fetch(url)
       .then(function(r) { return r.text(); })
       .then(function(html) { _swapMain(html, url, replace); })
       .catch(function() { window.location.href = url; });
     return;
   }
   /* 兜底（公共 JS 未加载时） */
   if (replace) history.replaceState(null, '', url);
   else history.pushState(null, '', url);
   window.location.href = url;
 }
 if (typeof _swapMain !== 'function') {
   window.addEventListener('popstate', function() { window.location.reload(); });
 }
 function initReportPage() {
   initDragHandlers();
   initSortDragHandlers();
   /* 导出/剪贴板：页面级行为，换页后由 _reinitAfterSwap → initReportPage 重放（幂等） */
   if (typeof initExportClipboard === 'function') initExportClipboard();
   /* 换页/首屏重放：当前可见页卡里若已有 mermaid（如 @ 直达带锚点），
      也要渲染出来。隐藏页卡不渲染（见 gotoTab）。 */
   renderTabMermaid(document.querySelector('.tabpanel.active'));
   /* 报表数据表：紧凑/完整、全文浮层、前缀列冻结 */
   if (typeof initReportTableInteractions === 'function') initReportTableInteractions();
 }
/* ---- 规则预设：保存/改名/删除均为异步 JSON 操作 ---------------------------
   只修改预设记录并就地更新预设列表，不跳转、不刷新页面、不改当前规则/URL。
   应用预设（<a href>）是唯一会切换规则/子表格的动作。 */
function _presetPost(path, form) {
  return fetch(path, {
    method: 'POST',
    /* FormData 直传会变 multipart/form-data，服务端按 urlencoded 解析会丢字段；
       转 URLSearchParams 后 fetch 自动发 application/x-www-form-urlencoded。 */
    body: new URLSearchParams(new FormData(form)),
    credentials: 'same-origin',
    headers: {'Accept': 'application/json'}
  }).then(function(r) { return r.json(); });
}
function _presetShowError(data) {
  var msg = (data && data.error) || '操作失败，请稍后重试';
  if (typeof showFlashWarn === 'function') showFlashWarn(msg);
  return msg;
}
function updatePresetBatchState(card) {
  if (!card) return;
  var checks = card.querySelectorAll('.preset-select');
  var selected = card.querySelectorAll('.preset-select:checked');
  var btn = card.querySelector('#preset-batch-delete');
  var master = card.querySelector('#preset-select-all');
  if (btn) {
    btn.disabled = selected.length === 0;
    btn.textContent = selected.length
      ? ('删除所选（' + selected.length + '）') : '删除所选';
  }
  if (master) {
    master.disabled = checks.length === 0;
    master.checked = checks.length > 0 && selected.length === checks.length;
    master.indeterminate = selected.length > 0 && selected.length < checks.length;
  }
}
function toggleAllPresets(master) {
  var card = master && master.closest ? master.closest('.card') : null;
  if (!card) return;
  var checks = card.querySelectorAll('.preset-select');
  Array.prototype.forEach.call(checks, function(cb) {
    cb.checked = !!master.checked;
  });
  updatePresetBatchState(card);
}
function startPresetRename(btn) {
  var item = btn && btn.closest ? btn.closest('.preset-item') : null;
  if (!item) return false;
  var card = item.closest('.card') || document;
  Array.prototype.forEach.call(card.querySelectorAll('.preset-item[data-renaming]'), function(other) {
    if (other === item) return;
    other.removeAttribute('data-renaming');
    var otherName = other.querySelector('.preset-name');
    var otherInput = other.querySelector('.preset-rename-form input[name="preset_name"]');
    if (otherName && otherInput) otherInput.value = otherName.textContent.trim();
  });
  item.setAttribute('data-renaming', '1');
  var nameEl = item.querySelector('.preset-name');
  var input = item.querySelector('.preset-rename-form input[name="preset_name"]');
  if (input) {
    if (nameEl) input.value = nameEl.textContent.trim();
    try { input.focus(); input.select(); } catch (e) {}
  }
  return false;
}
function cancelPresetRename(btn) {
  var item = btn && btn.closest ? btn.closest('.preset-item') : null;
  if (!item) return false;
  item.removeAttribute('data-renaming');
  var nameEl = item.querySelector('.preset-name');
  var input = item.querySelector('.preset-rename-form input[name="preset_name"]');
  if (nameEl && input) input.value = nameEl.textContent.trim();
  var trigger = item.querySelector('.preset-rename-trigger');
  if (trigger) try { trigger.focus(); } catch (e) {}
  return false;
}
function deleteSelectedPresets(btn) {
  var card = btn && btn.closest ? btn.closest('.card') : null;
  if (!card) return;
  var checked = card.querySelectorAll('.preset-select:checked');
  if (!checked.length) {
    _presetShowError({error: '请先勾选要删除的预设'});
    return;
  }
  if (!window.confirm('确定删除选中的 ' + checked.length + ' 个预设？删除后不可恢复。')) return;
  var reportId = card.getAttribute('data-report-id') || '';
  var params = new URLSearchParams();
  params.set('id', reportId);
  var ids = [];
  Array.prototype.forEach.call(checked, function(cb) {
    ids.push(cb.value);
    params.append('preset_ids', cb.value);
  });
  btn.disabled = true;
  fetch('/report/preset/delete-batch', {
    method: 'POST',
    body: params,
    credentials: 'same-origin',
    headers: {'Accept': 'application/json'}
  }).then(function(r) { return r.json(); })
    .then(function(data) {
      if (!data || !data.ok) { _presetShowError(data); return; }
      var gone = {};
      (data.deleted || ids).forEach(function(id) { gone[String(id)] = true; });
      Array.prototype.forEach.call(card.querySelectorAll('.preset-item'), function(item) {
        var cb = item.querySelector('.preset-select');
        if (cb && gone[String(cb.value)]) item.remove();
      });
      var list = card.querySelector('.preset-list');
      if (list && !list.querySelector('.preset-item')) {
        list.innerHTML = '<div class="preset-empty">暂无预设。保存当前规则后可在此一键应用，并随时修改预设别名。</div>';
      }
    })
    .catch(function() {
      _presetShowError({error: '批量删除预设失败，请检查网络后重试'});
    })
    .then(function() {
      updatePresetBatchState(card);
    });
}
function savePresetAsync(event, form) {
  if (event) event.preventDefault();
  if (!form) return false;
  var input = form.querySelector('input[name="preset_name"]');
  var name = input ? input.value.trim() : '';
  if (!name) {
    _presetShowError({error: '请输入预设别名'});
    if (input) try { input.focus(); } catch (e) {}
    return false;
  }
  var btn = form.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  _presetPost(form.getAttribute('action') || '/report/preset/save', form)
    .then(function(data) {
      if (!data || !data.ok) { _presetShowError(data); return; }
      var card = form.closest('.card') || form.parentNode;
      var list = card.querySelector('.preset-list');
      if (!list) {
        list = document.createElement('div');
        list.className = 'preset-list';
        (form.parentNode || card).appendChild(list);
      }
      var empty = list.querySelector('.preset-empty');
      if (empty) empty.remove();
      if (data.item_html) list.insertAdjacentHTML('beforeend', data.item_html);
      updatePresetBatchState(card);
      if (input) { input.value = ''; try { input.focus(); } catch (e) {} }
      var msg = form.querySelector('.preset-save-msg');
      if (msg) {
        msg.textContent = '已保存';
        clearTimeout(savePresetAsync._timer);
        savePresetAsync._timer = setTimeout(function() {
          if (msg) msg.textContent = '';
        }, 2500);
      }
    })
    .catch(function() {
      _presetShowError({error: '保存预设失败，请检查网络后重试'});
    })
    .then(function() {
      if (btn) btn.disabled = false;
    });
  return false;
}
function renamePresetAsync(event, form) {
  if (event) event.preventDefault();
  if (!form) return false;
  var input = form.querySelector('input[name="preset_name"]');
  var name = input ? input.value.trim() : '';
  if (!name) {
    _presetShowError({error: '请输入预设别名'});
    if (input) try { input.focus(); } catch (e) {}
    return false;
  }
  var btn = form.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  _presetPost(form.getAttribute('action') || '/report/preset/rename', form)
    .then(function(data) {
      if (!data || !data.ok) { _presetShowError(data); return; }
      var item = form.closest('.preset-item');
      if (item) {
        var newName = (data.preset && data.preset.name) || name;
        var nameEl = item.querySelector('.preset-name');
        if (nameEl) nameEl.textContent = newName;
        if (input) input.value = newName;
        var delForm = item.querySelector('form[action="/report/preset/delete"]');
        if (delForm) delForm.setAttribute(
          'data-confirm', '确定删除预设「' + newName + '」？删除后不可恢复。');
      }
      if (item && data.item_html) {
        var card = item.closest('.card');
        var tmp = document.createElement('div');
        tmp.innerHTML = data.item_html.trim();
        var fresh = tmp.firstElementChild;
        if (fresh && item.parentNode) item.parentNode.replaceChild(fresh, item);
        updatePresetBatchState(card);
      }
    })
    .catch(function() {
      _presetShowError({error: '修改预设别名失败，请检查网络后重试'});
    })
    .then(function() {
      if (btn) btn.disabled = false;
    });
  return false;
}
function deletePresetAsync(event, form) {
  if (event) event.preventDefault();
  if (!form) return false;
  var msg = form.getAttribute('data-confirm') || '确定删除该预设？';
  if (!window.confirm(msg)) return false;
  var btn = form.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  _presetPost(form.getAttribute('action') || '/report/preset/delete', form)
    .then(function(data) {
      if (!data || !data.ok) { _presetShowError(data); return; }
      var item = form.closest('.preset-item');
      var card = item && item.closest ? item.closest('.card') : null;
      if (item) {
        var list = item.parentNode;
        item.remove();
        if (list && !list.querySelector('.preset-item')) {
          list.innerHTML = '<div class="preset-empty">暂无预设。保存当前规则后可在此一键应用，并随时修改预设别名。</div>';
        }
      }
      updatePresetBatchState(card);
    })
    .catch(function() {
      _presetShowError({error: '删除预设失败，请检查网络后重试'});
    })
    .then(function() {
      if (btn) btn.disabled = false;
    });
  return false;
}
 function openPanel(id) {
  var el = document.getElementById(id);
  if (!el) return;
  el.classList.add('on');
  var bd = document.getElementById('report-backdrop');
  if (bd) bd.classList.add('on');
  var f = el.querySelector('button, input, select, textarea');
  if (f) { try { f.focus(); } catch (e) {} }
}
function closePanel(id) {
  var el = document.getElementById(id);
  if (el) el.classList.remove('on');
  var bd = document.getElementById('report-backdrop');
  if (bd) bd.classList.remove('on');
}
function closeAllPanels() {
  document.querySelectorAll('.side-panel.on, .modal.on').forEach(function (el) {
    el.classList.remove('on');
  });
  var bd = document.getElementById('report-backdrop');
  if (bd) bd.classList.remove('on');
}
/* 渲染指定页卡里尚未处理的 mermaid 图。
   必须等页卡可见后再调：隐藏容器（display:none）量测全 0，mermaid 会退化成 16×16
   空图并打上 data-processed，之后 mermaid.run 会跳过该节点 → 备注页卡永远只剩空框。
   mermaid.run 自身不去重？会：它对已打标记的节点直接 continue，故本函数幂等。 */
function renderTabMermaid(panel) {
  if (!panel || !window.mermaid || typeof mermaid.run !== 'function') return;
  var nodes = panel.querySelectorAll('pre.mermaid:not([data-processed])');
  if (!nodes.length) return;
  mermaid.run({ nodes: nodes });
}
function gotoTab(key) {
  if (document.body) document.body.classList.toggle('report-data-active', key === 'data');
  document.querySelectorAll('.tabs .tab').forEach(function (b) {
    b.classList.toggle('active', b.getAttribute('data-tab') === key);
  });
  document.querySelectorAll('.tabpanel').forEach(function (p) {
    p.classList.toggle('active', p.getAttribute('data-panel') === key);
  });
  renderTabMermaid(document.querySelector('.tabpanel[data-panel="' + key + '"]'));
}
document.addEventListener('keydown', function (e) {
  if (e.key === 'Escape') {
    if (typeof cancelFieldEdit === 'function') cancelFieldEdit();
    closeAllPanels();
  }
});
document.addEventListener('click', function (e) {
  if (e.target && e.target.id === 'report-backdrop') closeAllPanels();
});
"""
_FOOTER_GLUE += r"""
/* ---- 字段设置 v3：独立工作区（编辑态整屏切换，不与底层表格叠层）----
   已显示列卡片带第一行数据；两区均为 flex-wrap 字段墙；应用仍走 cols 参数。 */
var _fieldWs = {
  active: false,
  cols: [],
  shown: [],
  applied: [],
  samples: {},
  search: ''
};
var _wsDrag = null;
var _wsJustDragged = false;

function _wsEl(id) { return document.getElementById(id); }
function _wsPanel() { return _wsEl('fieldSettingsPanel'); }
function _wsEsc(s) {
  return String(s).replace(/[&<>"']/g, function(c) {
    return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
  });
}
function _wsCssEsc(s) {
  return (window.CSS && CSS.escape) ? CSS.escape(s) : String(s).replace(/"/g, '\\"');
}
function _wsHiddenCols() {
  return _fieldWs.cols.filter(function(c) { return _fieldWs.shown.indexOf(c) === -1; });
}
function _wsIsDirty() {
  return _fieldWs.shown.join('\u0001') !== _fieldWs.applied.join('\u0001');
}
function _wsClearDropMarks() {
  var panel = _wsPanel();
  if (!panel) return;
  var marks = panel.querySelectorAll('.field-ws-drop-before, .field-ws-drop-after');
  Array.prototype.forEach.call(marks, function(el) {
    el.classList.remove('field-ws-drop-before');
    el.classList.remove('field-ws-drop-after');
  });
  var sw = _wsEl('fieldShownWall');
  if (sw) sw.classList.remove('field-ws-drop-show');
  var hw = _wsEl('fieldHiddenWall');
  if (hw) hw.classList.remove('field-ws-drop-hide');
}
function fieldEditRenderWorkspace() {
  if (!_fieldWs.active) return;
  var panel = _wsPanel();
  if (!panel) return;
  var search = _wsEl('fieldWsSearch');
  var searchBox = _wsEl('fieldWsSearchWrap');
  var q = search ? (search.value || '').trim().toLowerCase() : '';
  _fieldWs.search = q;
  if (searchBox) searchBox.classList.toggle('has-val', !!q);
  var hidden = _wsHiddenCols();
  var matches = function(c) { return !q || c.toLowerCase().indexOf(q) !== -1; };
  var shownList = _fieldWs.shown.filter(matches);
  var hiddenList = hidden.filter(matches);
  var shownCount = _wsEl('fieldShownCount');
  var hiddenCount = _wsEl('fieldHiddenCount');
  if (shownCount) shownCount.textContent = String(_fieldWs.shown.length);
  if (hiddenCount) hiddenCount.textContent = String(hidden.length);
  var sub = _wsEl('fieldWsSub');
  if (sub) sub.textContent = '共 ' + _fieldWs.cols.length + ' 列 · 已显示 ' + _fieldWs.shown.length + ' 列';
  var summary = _wsEl('fieldWsSummary');
  if (summary) summary.textContent = '已显示 ' + _fieldWs.shown.length + ' / 共 ' + _fieldWs.cols.length + ' 列';
  var dirty = _wsEl('fieldWsDirty');
  if (dirty) dirty.classList.toggle('on', _wsIsDirty());
  var applyBtn = _wsEl('fieldApplyBtn');
  if (applyBtn) applyBtn.disabled = _fieldWs.shown.length === 0;
  var hideAllBtn = _wsEl('fieldHideAllBtn');
  if (hideAllBtn) hideAllBtn.disabled = _fieldWs.shown.length === 0;
  var showAllBtn = _wsEl('fieldShowAllBtn');
  if (showAllBtn) showAllBtn.disabled = hidden.length === 0;
  var stat = _wsEl('fieldWsStat');
  if (stat) {
    stat.textContent = q
      ? ('匹配：已显示 ' + shownList.length + ' · 未显示 ' + hiddenList.length)
      : (_fieldWs.shown.length === 0 ? '至少要保留一列' : '拖动排序即时生效，点应用后写回表格列顺序');
  }
  var shownHtml = '';
  if (!_fieldWs.shown.length) {
    shownHtml = '<div class="field-ws-empty">暂无显示列：从下方未显示字段中点击或拖入</div>';
  } else if (!shownList.length) {
    shownHtml = '<div class="field-ws-empty">已显示列中无匹配「' + _wsEsc(q) + '」</div>';
  } else {
    shownList.forEach(function(col) {
      var idx = _fieldWs.shown.indexOf(col);
      var leftDis = idx === 0 ? ' disabled' : '';
      var rightDis = idx === _fieldWs.shown.length - 1 ? ' disabled' : '';
      var sample = _fieldWs.samples[col] || '—';
      shownHtml += '<div class="field-ws-chip shown-chip' + (q ? ' field-ws-hit' : '') + '" draggable="true" tabindex="0" '
        + 'data-col="' + _wsEsc(col) + '" data-zone="shown">'
        + '<span class="handle" title="拖动排序">⠿</span>'
        + '<span class="idx">' + (idx + 1) + '</span>'
        + '<span class="meta"><span class="name" title="' + _wsEsc(col) + '">' + _wsEsc(col) + '</span>'
        + '<span class="sample" title="首行数据：' + _wsEsc(sample) + '">首行：' + _wsEsc(sample) + '</span></span>'
        + '<span class="ops">'
        + '<button type="button" class="ws-btn" data-ws-act="left" title="左移" aria-label="左移 ' + _wsEsc(col) + '"' + leftDis + '>◀</button>'
        + '<button type="button" class="ws-btn" data-ws-act="right" title="右移" aria-label="右移 ' + _wsEsc(col) + '"' + rightDis + '>▶</button>'
        + '<button type="button" class="ws-btn ws-btn-danger" data-ws-act="hide" title="隐藏该列" aria-label="隐藏 ' + _wsEsc(col) + '">×</button>'
        + '</span></div>';
    });
  }
  var shownWall = _wsEl('fieldShownWall');
  if (shownWall) shownWall.innerHTML = shownHtml;
  var hiddenHtml = '';
  if (!hidden.length) {
    hiddenHtml = '<div class="field-ws-empty">全部字段都已显示</div>';
  } else if (!hiddenList.length) {
    hiddenHtml = '<div class="field-ws-empty">未显示字段中无匹配「' + _wsEsc(q) + '」</div>';
  } else {
    hiddenList.forEach(function(col) {
      hiddenHtml += '<div class="field-ws-chip hidden-chip' + (q ? ' field-ws-hit' : '') + '" draggable="true" tabindex="0" '
        + 'data-col="' + _wsEsc(col) + '" data-zone="hidden" title="点击加入末尾，或拖到上方指定位置">'
        + '<span class="handle" title="拖到上方指定位置">⠿</span>'
        + '<span class="name">' + _wsEsc(col) + '</span>'
        + '<span class="plus">＋</span></div>';
    });
  }
  var hiddenWall = _wsEl('fieldHiddenWall');
  if (hiddenWall) hiddenWall.innerHTML = hiddenHtml;
}
function _wsMove(col, dir) {
  var i = _fieldWs.shown.indexOf(col);
  var j = i + dir;
  if (i < 0 || j < 0 || j >= _fieldWs.shown.length) return;
  var t = _fieldWs.shown[i];
  _fieldWs.shown[i] = _fieldWs.shown[j];
  _fieldWs.shown[j] = t;
  fieldEditRenderWorkspace();
  var chip = document.querySelector('#fieldShownWall .field-ws-chip[data-col="' + _wsCssEsc(col) + '"]');
  if (chip && chip.scrollIntoView) {
    try { chip.scrollIntoView({block: 'nearest', inline: 'nearest'}); } catch (e) {}
  }
}
function _wsHide(col) {
  _fieldWs.shown = _fieldWs.shown.filter(function(c) { return c !== col; });
  fieldEditRenderWorkspace();
}
function _wsAdd(col) {
  if (_fieldWs.shown.indexOf(col) === -1) _fieldWs.shown.push(col);
  fieldEditRenderWorkspace();
}
function fieldEditClearSearch() {
  var input = _wsEl('fieldWsSearch');
  if (input) { input.value = ''; input.focus(); }
  fieldEditRenderWorkspace();
}
function fieldEditHideAll() {
  if (!_fieldWs.active) return;
  _fieldWs.shown = [];
  fieldEditRenderWorkspace();
  var input = _wsEl('fieldWsSearch');
  if (input) { try { input.focus(); } catch (e) {} }
}
function fieldEditShowAll() {
  if (!_fieldWs.active) return;
  _wsHiddenCols().forEach(function(c) { _fieldWs.shown.push(c); });
  fieldEditRenderWorkspace();
}
function fieldEditReset() {
  if (!_fieldWs.active) return;
  _fieldWs.shown = _fieldWs.cols.slice();
  var input = _wsEl('fieldWsSearch');
  if (input) input.value = '';
  fieldEditRenderWorkspace();
}
function enterFieldEdit() {
  var panel = _wsPanel();
  if (!panel || _fieldWs.active) return;
  var inputs = panel.querySelectorAll('#fieldAllCols input');
  if (!inputs.length) return;
  var cols = [];
  var samples = {};
  Array.prototype.forEach.call(inputs, function(inp) {
    cols.push(inp.value);
    samples[inp.value] = inp.getAttribute('data-sample') || '—';
  });
  var wrap = _wsEl('reportDataTableWrap');
  var applied = [];
  if (wrap) {
    var ths = wrap.querySelectorAll('th[data-col]');
    Array.prototype.forEach.call(ths, function(th) {
      if (th.style.display !== 'none' && !th.classList.contains('col-hidden')) {
        applied.push(th.getAttribute('data-col'));
      }
    });
  }
  if (!applied.length) {
    applied = cols.filter(function(c) {
      return !!panel.querySelector('#fieldShownWall .field-ws-chip[data-col="' + _wsCssEsc(c) + '"]');
    });
  }
  _fieldWs.active = true;
  _fieldWs.cols = cols;
  _fieldWs.samples = samples;
  _fieldWs.applied = applied.slice();
  _fieldWs.shown = applied.slice();
  _fieldWs.search = '';
  var search = _wsEl('fieldWsSearch');
  if (search) search.value = '';
  panel.classList.add('on');
  fieldEditRenderWorkspace();
  if (search && !(window.matchMedia && window.matchMedia('(max-width:640px)').matches)) {
    try { search.focus(); } catch (e) {}
  }
}
function cancelFieldEdit() {
  if (!_fieldWs.active) return;
  _fieldWs.active = false;
  _fieldWs.shown = [];
  _fieldWs.search = '';
  _wsDrag = null;
  _wsJustDragged = false;
  _wsClearDropMarks();
  var panel = _wsPanel();
  if (panel) panel.classList.remove('on');
  var search = _wsEl('fieldWsSearch');
  if (search) search.value = '';
}
function applyFieldSettings() {
  /* 字段设置：编辑态 shown 顺序即列序 → cols=逗号分隔；仍走统一 URL 构造，
     显式保留筛选/排序/嵌套条件等参数，避免组合操作互相清空。 */
  if (!_fieldWs.active) return;
  var cols = _fieldWs.shown.slice();
  if (!cols.length) {
    showFlashWarn('至少要保留一列');
    return;
  }
  var params = new URLSearchParams(window.location.search);
  var freezeVal = params.get('freeze');
  if (freezeVal !== null && freezeVal !== '') {
    var fz = parseInt(freezeVal, 10);
    if (!isNaN(fz) && fz > cols.length) freezeVal = String(cols.length);
    if (!isNaN(fz) && fz < 0) freezeVal = '0';
  }
  var overrides = {cols: cols.join(',')};
  if (freezeVal !== null && freezeVal !== '') overrides.freeze = freezeVal;
  navigateTo(buildReportUrl(overrides));
}
/* 统一构造报表页 URL：显式处理 sort/dir/cols/freeze，其余参数（nested_filter、sql_query、
   result、筛选参数等）一律原样透传，避免组合操作互相清空配置。 */
function buildReportUrl(overrides) {
  overrides = overrides || {};
  var params = new URLSearchParams(window.location.search);
  var url = '/report?id=' + (params.get('id') || '');
  if (params.get('page_size')) url += '&page_size=' + encodeURIComponent(params.get('page_size'));
  if (params.get('result')) url += '&result=' + encodeURIComponent(params.get('result'));
  var skip = {id: 1, page_size: 1, result: 1, page: 1, sort: 1, dir: 1, cols: 1, freeze: 1};
  var sortVals = [], dirVals = [];
  params.forEach(function(val, key) {
    if (skip[key]) return;
    if (key === 'sort') { sortVals.push(val); return; }
    if (key === 'dir') { dirVals.push(val); return; }
    if (overrides[key] !== undefined) return;
    url += '&' + key + '=' + encodeURIComponent(val);
  });
  for (var i = 0; i < sortVals.length; i++) {
    url += '&sort=' + encodeURIComponent(sortVals[i]) + '&dir=' + encodeURIComponent(dirVals[i] || 'asc');
  }
  if (overrides['sort_cols']) {
    overrides['sort_cols'].forEach(function(s) {
      url += '&sort=' + encodeURIComponent(s.col) + '&dir=' + encodeURIComponent(s.dir);
    });
  }
  /* cols 是要保留的状态：调用方未显式覆盖时，沿用当前 URL 上的值 */
  var colsVal = overrides['cols'] !== undefined ? overrides['cols'] : params.get('cols');
  if (colsVal) url += '&cols=' + encodeURIComponent(colsVal);
  var freezeVal = overrides['freeze'] !== undefined ? overrides['freeze'] : params.get('freeze');
  if (freezeVal !== null && freezeVal !== undefined && freezeVal !== '') {
    url += '&freeze=' + encodeURIComponent(String(freezeVal));
  }
  return url;
}
var _dragSrcEl = null;
function initDragHandlers() {
  _fieldWs.active = false;
  _fieldWs.shown = [];
  var panel = _wsPanel();
  if (!panel) return;
  if (panel.dataset.dragBound === '1') return;   /* 幂等：换页后元素重建，标记随元素 */
  panel.dataset.dragBound = '1';
  panel.addEventListener('click', function(e) {
    if (!_fieldWs.active) return;
    var btn = e.target && e.target.closest ? e.target.closest('[data-ws-act]') : null;
    if (btn) {
      e.preventDefault();
      e.stopPropagation();
      var chip = btn.closest('.field-ws-chip');
      if (!chip) return;
      var col = chip.getAttribute('data-col');
      var act = btn.getAttribute('data-ws-act');
      if (act === 'left') _wsMove(col, -1);
      else if (act === 'right') _wsMove(col, 1);
      else if (act === 'hide') _wsHide(col);
      return;
    }
    var hchip = e.target && e.target.closest ? e.target.closest('.field-ws-chip.hidden-chip') : null;
    if (hchip && !_wsJustDragged) _wsAdd(hchip.getAttribute('data-col'));
  });
  panel.addEventListener('dragstart', function(e) {
    if (!_fieldWs.active) return;
    var chip = e.target && e.target.closest ? e.target.closest('.field-ws-chip') : null;
    if (!chip) return;
    _wsDrag = {col: chip.getAttribute('data-col'), from: chip.getAttribute('data-zone')};
    _wsJustDragged = true;
    chip.classList.add('field-ws-dragging');
    try {
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', _wsDrag.col);
    } catch (err) {}
  });
  panel.addEventListener('dragend', function(e) {
    var chip = e.target && e.target.closest ? e.target.closest('.field-ws-chip') : null;
    if (chip) chip.classList.remove('field-ws-dragging');
    _wsClearDropMarks();
    _wsDrag = null;
    setTimeout(function() { _wsJustDragged = false; }, 0);
  });
  var shownWall = _wsEl('fieldShownWall');
  if (shownWall) {
    shownWall.addEventListener('dragover', function(e) {
      if (!_fieldWs.active || !_wsDrag) return;
      e.preventDefault();
      _wsClearDropMarks();
      var chip = e.target && e.target.closest ? e.target.closest('.field-ws-chip') : null;
      if (chip && chip.getAttribute('data-zone') === 'shown') {
        if (chip.getAttribute('data-col') === _wsDrag.col) return;
        var r = chip.getBoundingClientRect();
        if (e.clientX < r.left + r.width / 2) chip.classList.add('field-ws-drop-before');
        else chip.classList.add('field-ws-drop-after');
      } else {
        shownWall.classList.add('field-ws-drop-show');
      }
    });
    shownWall.addEventListener('drop', function(e) {
      if (!_fieldWs.active || !_wsDrag) return;
      e.preventDefault();
      var col = _wsDrag.col;
      var chip = e.target && e.target.closest ? e.target.closest('.field-ws-chip') : null;
      if (chip && chip.getAttribute('data-zone') === 'shown') {
        var target = chip.getAttribute('data-col');
        if (target === col) {
          _wsClearDropMarks();
          _wsDrag = null;
          _wsJustDragged = false;
          return;
        }
        var r = chip.getBoundingClientRect();
        var before = e.clientX < r.left + r.width / 2;
        _fieldWs.shown = _fieldWs.shown.filter(function(c) { return c !== col; });
        var ti = _fieldWs.shown.indexOf(target);
        if (ti < 0) ti = _fieldWs.shown.length;
        else if (!before) ti = ti + 1;
        _fieldWs.shown.splice(ti, 0, col);
      } else {
        if (_fieldWs.shown.indexOf(col) === -1) _fieldWs.shown.push(col);
        else if (_wsDrag.from === 'shown') {
          _fieldWs.shown = _fieldWs.shown.filter(function(c) { return c !== col; });
          _fieldWs.shown.push(col);
        }
      }
      _wsClearDropMarks();
      _wsDrag = null;
      _wsJustDragged = false;
      fieldEditRenderWorkspace();
    });
  }
  var hiddenWall = _wsEl('fieldHiddenWall');
  if (hiddenWall) {
    hiddenWall.addEventListener('dragover', function(e) {
      if (!_fieldWs.active || !_wsDrag) return;
      e.preventDefault();
      _wsClearDropMarks();
      if (_wsDrag.from === 'shown') hiddenWall.classList.add('field-ws-drop-hide');
    });
    hiddenWall.addEventListener('dragleave', function(e) {
      if (!hiddenWall.contains(e.relatedTarget)) hiddenWall.classList.remove('field-ws-drop-hide');
    });
    hiddenWall.addEventListener('drop', function(e) {
      if (!_fieldWs.active || !_wsDrag) return;
      e.preventDefault();
      if (_wsDrag.from === 'shown') {
        var col = _wsDrag.col;
        _fieldWs.shown = _fieldWs.shown.filter(function(c) { return c !== col; });
      }
      _wsClearDropMarks();
      _wsDrag = null;
      _wsJustDragged = false;
      fieldEditRenderWorkspace();
    });
  }
  if (!window._fieldWsKeysBound) {
    window._fieldWsKeysBound = true;
    document.addEventListener('keydown', function(e) {
      if (!_fieldWs.active || !e.altKey || (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight')) return;
      var chip = e.target && e.target.closest ? e.target.closest('.field-ws-chip') : null;
      if (!chip || chip.getAttribute('data-zone') !== 'shown') return;
      e.preventDefault();
      var col = chip.getAttribute('data-col');
      _wsMove(col, e.key === 'ArrowLeft' ? -1 : 1);
      var next = document.querySelector('#fieldShownWall .field-ws-chip[data-col="' + _wsCssEsc(col) + '"]');
      if (next) next.focus();
    });
  }
}
document.addEventListener('DOMContentLoaded', initReportPage);
""" + EXPORT_CLIPBOARD_JS + r"""

function initSortDragHandlers() {
  var list = document.getElementById('sortList');
  if (!list) return;
  if (list.dataset.dragBound === '1') return;   /* 幂等 */
  list.dataset.dragBound = '1';
  list.addEventListener('dragstart', function(e) {
    var item = e.target.closest('.sort-item');
    if (!item) return;
    _dragSrcEl = item;
    item.style.opacity = '0.4';
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', '');
  });
  list.addEventListener('dragover', function(e) {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    var item = e.target.closest('.sort-item');
    if (!item || item === _dragSrcEl) return;
    var rect = item.getBoundingClientRect();
    var midY = rect.top + rect.height / 2;
    if (e.clientY < midY) {
      list.insertBefore(_dragSrcEl, item);
    } else {
      list.insertBefore(_dragSrcEl, item.nextSibling);
    }
  });
  list.addEventListener('dragend', function(e) {
    if (_dragSrcEl) {
      _dragSrcEl.style.opacity = '';
      _dragSrcEl = null;
    }
    updateSortMoveButtons();
  });
}

// ---- 排序管理面板 ----
function moveSortItem(btn, dir) {
  var item = btn.closest('.sort-item');
  var list = document.getElementById('sortList');
  if (!list || !item) return;
  var items = sortItemEls();                 /* 只在排序项之间移动，忽略占位块 */
  var idx = items.indexOf(item);
  var target = idx + dir;
  if (target < 0 || target >= items.length) return;
  var ref = items[target];
  if (dir === -1) list.insertBefore(item, ref);
  else list.insertBefore(item, ref.nextSibling);
  updateSortMoveButtons();
}
function sortItemEls() {
  var list = document.getElementById('sortList');
  return list ? Array.from(list.querySelectorAll('.sort-item')) : [];
}
/* 占位块（.sort-empty「暂无排序」）只在没有排序项时存在。
   历史缺陷：加排序项后占位块不清除 → 序号从 2 起、▲▼ 边界也错一位。 */
function syncSortEmptyState() {
  var list = document.getElementById('sortList');
  if (!list) return;
  var items = sortItemEls();
  var ph = list.querySelector('.sort-empty');
  if (items.length === 0) {
    if (!ph) {
      ph = document.createElement('div');
      ph.className = 'sort-empty';
      ph.style.textAlign = 'center';
      ph.textContent = '暂无排序';
      list.appendChild(ph);
    }
  } else if (ph) {
    ph.parentNode.removeChild(ph);
  }
}
function renumberSortItems() {
  sortItemEls().forEach(function(item, i) {
    var num = item.querySelector('.sort-num');
    if (num) num.textContent = i + 1;
  });
}
function updateSortMoveButtons() {
  var items = sortItemEls();
  items.forEach(function(item, i) {
    var up = item.querySelector('.sort-up');
    var down = item.querySelector('.sort-down');
    if (up) up.disabled = (i === 0);
    if (down) down.disabled = (i === items.length - 1);
  });
  syncSortEmptyState();
  renumberSortItems();
}
function removeSortItem(btn) {
  var item = btn.closest('.sort-item');
  if (item) item.parentNode.removeChild(item);
  updateSortMoveButtons();                   /* 会按需恢复「暂无排序」占位 */
}
function addSortItem() {
  var col = document.getElementById('newSortCol').value;
  var dir = document.getElementById('newSortDir').value;
  if (!col) return;
  var list = document.getElementById('sortList');
  var existing = Array.from(list.querySelectorAll('input[name="sort_col"]')).some(function(inp) {
    return inp.value === col;
  });
  if (existing) return;
   var div = document.createElement('div');
   div.className = 'sort-item';
   div.draggable = true;
   var icon = dir === 'asc' ? '↑' : '↓';
   div.innerHTML = '<span class="drag-handle" title="拖拽排序">⠿</span>'
     + '<span class="sort-num">' + (sortItemEls().length + 1) + '</span>'
     + '<span>' + col + ' ' + icon + '</span>'
     + '<input type="hidden" name="sort_col" value="' + col + '">'
     + '<input type="hidden" name="sort_dir" value="' + dir + '">'
     + '<button type="button" class="sort-up" onclick="moveSortItem(this,-1)">▲</button>'
     + '<button type="button" class="sort-down" onclick="moveSortItem(this,1)">▼</button>'
     + '<button type="button" class="sort-remove" onclick="removeSortItem(this)">✕</button>';
   list.appendChild(div);
   syncSortEmptyState();
   updateSortMoveButtons();
   updateSortMoveButtons();
   document.getElementById('newSortCol').value = '';
}
function applySortSettings() {
  /* 排序设置：排序项 → sort/dir 对；其余参数（含 cols、nested_filter、sql_query）透传 */
  var items = sortItemEls();                 /* 只取排序项，忽略「暂无排序」占位块 */
  var sorts = [];
  items.forEach(function(item) {
    var colInput = item.querySelector('input[name="sort_col"]');
    if (!colInput) return;
    sorts.push({col: colInput.value, dir: item.querySelector('input[name="sort_dir"]').value});
  });
  navigateTo(buildReportUrl({sort_cols: sorts}));
 }
function switchResult(btn) {
  /* R2-D：结果集切换改为 segment 按钮；协议不变（result=N + 会话记忆回跳）。
     数据属性挂在 .result-selector 容器上，btn.dataset.index 为目标结果集。 */
  var seg = btn && btn.closest ? btn.closest('.result-selector') : null;
  if (!seg) return;
  var rid = seg.dataset.reportId;
  var currIdx = parseInt(seg.dataset.activeIndex, 10);
  var targetIdx = parseInt(btn.dataset.index, 10);
  var swi = seg.dataset.swi;
  var ps = seg.dataset.pageSize;
  var so = seg.dataset.sqlOverride;
  if (isNaN(targetIdx) || targetIdx === currIdx) return;
  var key = 'rstate_' + rid;
  sessionStorage.setItem(key + '_' + currIdx, window.location.href);
   var saved = sessionStorage.getItem(key + '_' + targetIdx);
   if (saved) {
     navigateTo(saved);
   } else {
     var base = '/' + swi + '?id=' + rid + '&page_size=' + ps;
     if (so) base += '&sql_query=' + encodeURIComponent(so);
     var fp = seg.dataset.freezeParam || '';
     if (fp) base += '&' + fp;
     base += '&result=' + targetIdx;
     navigateTo(base);
   }
 }
function formatDebugSQL() {
  var pres = document.querySelectorAll('.sql-debug');
  pres.forEach(function(pre) {
    var raw = pre.textContent;
    if (!raw || !raw.trim()) return;
    var formatted = fmt(raw);
    pre.innerHTML = highlight(h(formatted));
  });
}
onReady(formatDebugSQL);
""" + _SQL_HIGHLIGHT_JS + _SQL_FORMATTER_JS + r"""
var filterTouchInit = (function () {
  var coarse = window.matchMedia && window.matchMedia('(pointer: coarse)').matches;
  if (!coarse) return;
  var vv = window.visualViewport;
  function expand(el) {
    var rect = el.getBoundingClientRect();
    var offset = vv ? (vv.offsetTop || 0) : 0;
    el.classList.add('filter-input-touch');
    el.dataset.filterVvTop = String(rect.top);
    el.dataset.filterVvOffset = String(offset);
    el.style.position = 'fixed';
    el.style.left = Math.max(0, Math.min(rect.left, (vv ? vv.width : window.innerWidth) - 320)) + 'px';
    el.style.top = (rect.top + offset) + 'px';
    el.style.width = 'min(320px, 80vw)';
    el.style.zIndex = '1000';
  }
  function collapse(el) {
    el.classList.remove('filter-input-touch');
    delete el.dataset.filterVvTop;
    delete el.dataset.filterVvOffset;
    el.style.position = '';
    el.style.left = '';
    el.style.top = '';
    el.style.width = '';
    el.style.zIndex = '';
  }
  function recalc() {
    var offset = vv ? (vv.offsetTop || 0) : 0;
    document.querySelectorAll('.filter-input.filter-input-touch').forEach(function (el) {
      var dy = offset - (parseFloat(el.dataset.filterVvOffset) || 0);
      el.style.top = ((parseFloat(el.dataset.filterVvTop) || 0) + dy) + 'px';
    });
  }
  document.addEventListener('focusin', function (e) {
    if (e.target.classList && e.target.classList.contains('filter-input')) expand(e.target);
  });
  document.addEventListener('focusout', function (e) {
    if (e.target.classList && e.target.classList.contains('filter-input')) collapse(e.target);
  });
  document.addEventListener('click', function (e) {
    document.querySelectorAll('.filter-input.filter-input-touch').forEach(function (el) {
      if (e.target !== el) collapse(el);
    });
  });
  if (vv) vv.addEventListener('resize', recalc);

})();
/* ---- 报表数据表：紧凑/完整 + 单元格全文 + 任意前缀列冻结 ---- */
var _rtModeKey = 'sqlreport_report_table_mode';
var _rtResizeBound = false;
function _rtPanel() { return document.getElementById('reportDataPanel'); }
function _rtWrap() { return document.getElementById('reportDataTableWrap'); }
function _rtTable() { return document.getElementById('reportDataTable'); }
function getReportTableMode() {
  try { var m = localStorage.getItem(_rtModeKey); return m === 'full' ? 'full' : 'compact'; } catch (e) { return 'compact'; }
}
function setReportTableMode(mode, opts) {
  opts = opts || {};
  mode = (mode === 'full') ? 'full' : 'compact';
  var panel = _rtPanel();
  if (panel) panel.classList.toggle('full-mode', mode === 'full');
  var compact = document.getElementById('modeCompact');
  var full = document.getElementById('modeFull');
  if (compact) compact.setAttribute('aria-pressed', mode === 'compact' ? 'true' : 'false');
  if (full) full.setAttribute('aria-pressed', mode === 'full' ? 'true' : 'false');
  if (!opts.silent) { try { localStorage.setItem(_rtModeKey, mode); } catch (e) {} }
  refreshReportTruncated();
}
function refreshReportTruncated() {
  var panel = _rtPanel();
  var full = !!(panel && panel.classList.contains('full-mode'));
  var tds = document.querySelectorAll('#reportDataTable tbody td');
  Array.prototype.forEach.call(tds, function(td) {
    td.classList.remove('truncated');
    td.removeAttribute('tabindex');
    td.removeAttribute('role');
    td.removeAttribute('aria-label');
    if (full) return;
    var inner = td.querySelector('.cell-inner');
    if (!inner) return;
    if (inner.scrollHeight > inner.clientHeight + 1 || inner.scrollWidth > inner.clientWidth + 1) {
      td.classList.add('truncated');
      td.setAttribute('tabindex', '0');
      td.setAttribute('role', 'button');
      td.setAttribute('aria-label', '查看完整内容');
      td.title = '点击查看完整内容';
    } else { td.removeAttribute('title'); }
  });
}
var _cellPopLastFocus = null;
function openCellPop(td) {
  if (!td) return;
  var panel = _rtPanel();
  if (panel && panel.classList.contains('full-mode')) return;
  var inner = td.querySelector('.cell-inner');
  var raw = inner ? inner.textContent : (td.textContent || '');
  var col = td.getAttribute('data-col') || '';
  var pretty = raw, isJson = false;
  var trimmed = (raw || '').trim();
  if ((trimmed.charAt(0) === '{' && trimmed.slice(-1) === '}') || (trimmed.charAt(0) === '[' && trimmed.slice(-1) === ']')) {
    try { pretty = JSON.stringify(JSON.parse(trimmed), null, 2); isJson = true; } catch (e) { pretty = raw; }
  }
  var pop = document.getElementById('cellPop');
  var bd = document.getElementById('cellPopBackdrop');
  var title = document.getElementById('cellPopTitle');
  var colEl = document.getElementById('cellPopCol');
  var content = document.getElementById('cellPopContent');
  var hint = document.getElementById('cellPopHint');
  var copyBtn = document.getElementById('cellPopCopy');
  if (!pop || !bd || !content) return;
  _cellPopLastFocus = document.activeElement;
  if (title) title.textContent = '单元格内容';
  if (colEl) colEl.textContent = col ? ('列：' + col) : '';
  content.textContent = pretty;
  if (hint) { hint.textContent = isJson ? '已自动格式化 JSON；复制使用原始单元格文本。' : '显示完整单元格文本；复制使用原文。'; hint.classList.remove('ok'); }
  if (copyBtn) { copyBtn.textContent = '复制原文'; copyBtn.setAttribute('data-raw', raw); }
  bd.classList.add('on'); pop.classList.add('on');
  if (copyBtn) { try { copyBtn.focus(); } catch (e) {} }
}
function closeCellPop() {
  var pop = document.getElementById('cellPop'); var bd = document.getElementById('cellPopBackdrop');
  if (pop) pop.classList.remove('on'); if (bd) bd.classList.remove('on');
  if (_cellPopLastFocus && _cellPopLastFocus.focus) { try { _cellPopLastFocus.focus(); } catch (e) {} }
  _cellPopLastFocus = null;
}
function fallbackCopyText(text, done) {
  try {
    var ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select(); var ok = document.execCommand('copy'); document.body.removeChild(ta); done(!!ok);
  } catch (e) { done(false); }
}
function copyCellPopRaw() {
  var btn = document.getElementById('cellPopCopy'); var hint = document.getElementById('cellPopHint'); if (!btn) return;
  var raw = btn.getAttribute('data-raw') || '';
  function done(ok) {
    btn.textContent = ok ? '已复制' : '复制失败';
    if (hint) { hint.textContent = ok ? '已复制原始单元格文本。' : '浏览器拒绝写入剪贴板，请手动选中复制。'; hint.classList.toggle('ok', !!ok); }
    setTimeout(function() { btn.textContent = '复制原文'; if (hint) { hint.textContent = '显示完整单元格文本；复制使用原文。'; hint.classList.remove('ok'); } }, 1600);
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(raw).then(function() { done(true); }, function() { fallbackCopyText(raw, done); });
  } else { fallbackCopyText(raw, done); }
}
function bindCellPopDelegation() {
  var wrap = _rtWrap(); if (!wrap || wrap.dataset.cellPopBound === '1') return; wrap.dataset.cellPopBound = '1';
  wrap.addEventListener('click', function(e) { var td = e.target && e.target.closest ? e.target.closest('td.truncated') : null; if (!td || !wrap.contains(td)) return; openCellPop(td); });
  wrap.addEventListener('keydown', function(e) { if (e.key !== 'Enter' && e.key !== ' ') return; var td = e.target && e.target.closest ? e.target.closest('td.truncated') : null; if (!td || !wrap.contains(td)) return; e.preventDefault(); openCellPop(td); });
}
function _rtVisibleColumns() {
  var table = _rtTable(); if (!table) return [];
  var ths = table.querySelectorAll('thead tr.head-row th[data-col]'); var cols = [];
  Array.prototype.forEach.call(ths, function(th) { if (th.classList.contains('col-hidden') || th.style.display === 'none') return; cols.push(th.getAttribute('data-col')); });
  return cols;
}
function getFreezeCount() {
  var panel = _rtPanel(); if (!panel) return 0;
  var n = parseInt(panel.getAttribute('data-freeze') || '0', 10); if (isNaN(n) || n < 0) n = 0;
  var visible = _rtVisibleColumns(); if (n > visible.length) n = visible.length; return n;
}
function syncFreezeUrl(n) {
  try {
    var params = new URLSearchParams(window.location.search); params.set('freeze', String(n));
    var qs = params.toString(); window.history.replaceState(null, '', window.location.pathname + (qs ? '?' + qs : '') + window.location.hash);
    document.querySelectorAll('input[name="freeze"]').forEach(function(inp) { inp.value = String(n); });
    var ql = document.querySelector('a[href*="/quality/report?id="]');
    if (ql) { var href = ql.getAttribute('href') || ''; if (href) { var u = new URL(href, window.location.origin); u.searchParams.set('freeze', String(n)); ql.setAttribute('href', u.pathname + '?' + u.searchParams.toString()); } }
  } catch (e) {}
}
function updateFreezeScrollShadow() { var wrap = _rtWrap(); if (!wrap) return; wrap.classList.toggle('x-scrolled', wrap.scrollLeft > 1); }
function updateFreezeChip() {
  var chip = document.getElementById('freezeChip'); var btn = document.getElementById('unfreezeBtn');
  var visible = _rtVisibleColumns(); var n = getFreezeCount();
  if (chip) {
    if (n > 0) { chip.textContent = '已固定前 ' + n + ' 列：' + visible.slice(0, n).join('、'); chip.classList.add('on'); chip.title = '对应 GET 参数 freeze=' + n + '；配置 JSON："freeze_cols": ' + n; }
    else { chip.textContent = '未固定列（点表头图钉固定到当前列）'; chip.classList.remove('on'); chip.title = 'GET 参数 freeze=0；配置 JSON："freeze_cols": 0'; }
  }
  if (btn) { btn.disabled = n <= 0; if (n > 0) btn.classList.add('active'); else btn.classList.remove('active'); }
}
function applyFreeze() {
  var table = _rtTable(); var wrap = _rtWrap(); if (!table || !wrap) return;
  var n = getFreezeCount();
  Array.prototype.forEach.call(table.querySelectorAll('.frozen,.frozen-edge'), function(el) { el.classList.remove('frozen', 'frozen-edge'); el.style.removeProperty('--freeze-left'); });
  var ths = table.querySelectorAll('thead tr.head-row th[data-col]');
  var offsets = []; var acc = 0; var visibleIdx = 0;
  Array.prototype.forEach.call(ths, function(th) {
    if (th.classList.contains('col-hidden') || th.style.display === 'none') return;
    var col = th.getAttribute('data-col');
    if (visibleIdx < n) { offsets.push({col: col, left: acc}); acc += th.getBoundingClientRect().width; }
    visibleIdx++;
  });
  var offsetMap = {}; offsets.forEach(function(o) { offsetMap[o.col] = o.left; });
  var frozenCols = offsets.map(function(o) { return o.col; });
  Array.prototype.forEach.call(table.querySelectorAll('thead th[data-col], thead .qf-row td[data-col], tbody td[data-col]'), function(node) {
    var col = node.getAttribute('data-col');
    if (Object.prototype.hasOwnProperty.call(offsetMap, col)) {
      node.classList.add('frozen');
      node.style.setProperty('--freeze-left', offsetMap[col] + 'px');
      if (frozenCols.length && col === frozenCols[frozenCols.length - 1]) node.classList.add('frozen-edge');
    }
  });
  Array.prototype.forEach.call(table.querySelectorAll('.th-pin[data-freeze-col]'), function(btn) {
    var col = btn.getAttribute('data-freeze-col'); var idx = frozenCols.indexOf(col); var on = idx >= 0;
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    if (on && idx === frozenCols.length - 1) { btn.title = '已固定到当前列（点击取消固定）'; btn.setAttribute('aria-label', '取消固定：' + col); }
    else if (on) { btn.title = '已固定；点击改为固定到当前列'; btn.setAttribute('aria-label', '固定到当前列：' + col); }
    else { btn.title = '固定到当前列'; btn.setAttribute('aria-label', '固定到当前列：' + col); }
  });
  updateFreezeChip(); updateFreezeScrollShadow();
}
function setFreezeCount(n) {
  var panel = _rtPanel(); if (!panel) return;
  var visible = _rtVisibleColumns(); n = parseInt(n, 10); if (isNaN(n) || n < 0) n = 0; if (n > visible.length) n = visible.length;
  panel.setAttribute('data-freeze', String(n)); applyFreeze(); syncFreezeUrl(n);
}
function onFreezePinClick(col) {
  var visible = _rtVisibleColumns(); var idx = visible.indexOf(col); if (idx < 0) return;
  var next = (getFreezeCount() === idx + 1) ? 0 : (idx + 1); setFreezeCount(next);
}
function clearFreeze() { setFreezeCount(0); }
function bindFreezePins() {
  var table = _rtTable(); if (!table || table.dataset.freezeBound === '1') return; table.dataset.freezeBound = '1';
  table.addEventListener('click', function(e) { var btn = e.target && e.target.closest ? e.target.closest('.th-pin[data-freeze-col]') : null; if (!btn || !table.contains(btn)) return; e.preventDefault(); e.stopPropagation(); onFreezePinClick(btn.getAttribute('data-freeze-col')); });
}
function bindFreezeScrollWatch() {
  var wrap = _rtWrap(); if (!wrap || wrap.dataset.freezeScrollBound === '1') return; wrap.dataset.freezeScrollBound = '1';
  wrap.addEventListener('scroll', function() { updateFreezeScrollShadow(); });
}
function initReportTableInteractions() {
  setReportTableMode(getReportTableMode(), {silent: true});
  bindCellPopDelegation(); bindFreezePins(); bindFreezeScrollWatch();
  applyFreeze(); refreshReportTruncated(); updateFreezeScrollShadow();
  if (!_rtResizeBound) {
    _rtResizeBound = true; var raf = null;
    window.addEventListener('resize', function() { if (raf) cancelAnimationFrame(raf); raf = requestAnimationFrame(function() { raf = null; applyFreeze(); refreshReportTruncated(); }); });
  }
}
document.addEventListener('keydown', function(e) { if (e.key === 'Escape') closeCellPop(); });
if (!window.__rtApplyStoredColsWrapped && typeof applyStoredCols === 'function') {
  window.__rtApplyStoredColsWrapped = true;
  var _origApplyStoredCols = applyStoredCols;
  applyStoredCols = function(reportId) { _origApplyStoredCols(reportId); try { applyFreeze(); refreshReportTruncated(); } catch (e) {} };
}
"""


def _footer() -> str:
    """报表页页脚：公共页脚（外链 common.js）+ 页面胶水 defer 追加。"""
    return render_page_footer(extra_js=_FOOTER_GLUE)


# ===================================================================
# 查询执行与分页（带缓存）
# ===================================================================


class ReportResult:
    """封装报表查询结果（支持多结果集）"""

    __slots__ = ("results", "active_index", "page", "page_size", "cache_info",
                 "truncated")

    def __init__(self, results=None, active_index: int = 0,
                 page: int = 1, page_size: int = 20, **kwargs):
        """
        新式调用：results=[{"columns":..., "rows":..., "total":N}, ...], active_index
        旧式兼容：results=columns(list[str]), active_index=rows(list[tuple]), total=total

        当第一个参数是 str 列表时自动识别为旧式调用。
        """
        total = kwargs.pop("total", None)
        columns_kw = kwargs.pop("columns", None)
        rows_kw = kwargs.pop("rows", None)
        self.cache_info = kwargs.pop("cache_info", None)
        self.truncated = kwargs.pop("truncated", None)
        if kwargs:
            raise TypeError(f"不支持的参数: {kwargs}")

        if columns_kw is not None or rows_kw is not None:
            # 旧式兼容：columns=..., rows=... 关键字参数
            cols = columns_kw or []
            rws = rows_kw or []
            self.results = [{
                "columns": cols,
                "rows": rws,
                "total": total if total is not None else len(rws)
            }]
            self.active_index = 0
        elif results is not None and results and isinstance(results[0], str):
            # 旧式兼容：results 其实是 columns，active_index 其实是 rows
            cols = results
            rws = active_index if isinstance(active_index, (list, tuple)) else []
            self.results = [{
                "columns": cols,
                "rows": rws,
                "total": total if total is not None else len(rws)
            }]
            self.active_index = 0
        else:
            # 新式：results 是 [{"columns":..., "rows":..., "total":...}, ...]
            self.results = results if results is not None else [{"columns": [], "rows": [], "total": 0}]
            self.active_index = active_index
        self.page = page
        self.page_size = page_size

    @property
    def columns(self) -> list[str]:
        """当前激活结果的列名"""
        if not self.results:
            return []
        return self.results[self.active_index]["columns"]

    @property
    def rows(self) -> list[tuple]:
        """当前激活结果的行数据"""
        if not self.results:
            return []
        return self.results[self.active_index]["rows"]

    @property
    def total(self) -> int:
        """当前激活结果的总行数"""
        if not self.results:
            return 0
        return self.results[self.active_index]["total"]

    @property
    def total_pages(self) -> int:
        """当前激活结果的总页数"""
        return calc_total_pages(self.total, self.page_size)


def execute_report(report_id: int, sql_query: str, pool_config: dict,
                   page: int = 1, page_size: int = 20,
                   sorts=None, filters=None,
                   refresh: bool = False,
                   active_index: int = 0,
                   report: Optional[dict] = None,
                   conn=None,
                   cache: "QueryCache" = None,
                   force_rebuild: bool = False,
                   read_timeout: Optional[int] = None,
                   nested_filter=None) -> ReportResult:
    """
    执行报表查询（优先使用缓存），支持多字段排序/筛选/分页。

    read_timeout: MySQL 读取超时秒数，仅 Web 交互路径传 30（批次5#18）；
    调度器/API 默认 None 不限制（找茬 H1：超长报表定时任务不受 30s 截断）。

    集成 Redis 缓存层：
    - 若报表启用了 prefer_cache 且 Redis 可用，优先读取 Redis 快照
    - 缓存重建时使用分布式锁避免重复查询
    - Redis 不可用时降级到 MySQL
    - MySQL 失败时兜底读取过期 Redis 快照

    sorts:   list[(col, dir), ...]  或 None
    filters: list[(col, op, val), ...]  或 None
    active_index: 当前渲染的结果索引
    report: 报表配置 dict（必须包含 prefer_cache/cache_ttl_hours，由调用方传入）
    cache: 进程内缓存会话（QueryCache 实例）。None 时使用模块级全局缓存；
           测试可注入独立实例避免跨用例污染。
    force_rebuild: 缓存保活专用（调度器 refresh-ahead）。True 时跳过进程内
           缓存与 Redis 快照的全部读取路径，直接查询 MySQL 并将新快照原子
           写回各层缓存。与 refresh 的「先删后查」不同，本模式「先算后换」：
           不预先删除旧快照，查询成功后新快照覆盖旧值，全程旧数据可持续
           服务（零空窗）；MySQL 失败时仍走过期快照兜底，不破坏现有缓存。
           供定时任务/保活链路调用，用户请求路径不应传入。
    """
    if cache is None:
        cache = _query_cache
    page = max(page if page is not None else 1, 1)
    page_size = max(page_size if page_size is not None else 20, 1)

    # 保活强制重建：跳过全部缓存读取（进程缓存 + Redis 快照 + 锁等待），
    # 直接进入 MySQL 查询分支；写路径（进程缓存/快照回填）保持生效。
    # 写报表护栏：含写语句的 SQL 禁止被任何缓存层短路——热快照会让页面
    # 显示写后结果而数据库实际未执行（场景4b），故每次真实执行写 SQL。
    # 写通报护栏的判定分两个函数（见 query_executor.sql_has_persistent_write）：
    # `sql_contains_write` 从严，服务权限拦截与页面警示（下方 PH-05）；
    # `sql_has_persistent_write` 精确，服务缓存读门槛——会话级语句（临时表、
    # `SET @用户变量`）无持久副作用，可放行缓存读取；真持久写仍每次真实跑库。
    # 两者各自完成一次完整拆分 + 扫描；双重解析成本**未单独实测**（不在 T4 观测量内）。
    _has_write = sql_contains_write(sql_query)
    skip_cache_read = bool(force_rebuild) or sql_has_persistent_write(sql_query)

    # PH-05 写操作护栏：实际 SQL 含写语句且报表未开启 allow_write → 拒绝执行。
    # 拦截置于缓存读取之前，防止已缓存结果绕过拦截；裸调用（report=None，测试等）
    # 不拦截，保持历史契约。
    if report is not None \
            and not int(report.get("allow_write", 1) or 0) \
            and _has_write:
        raise PermissionError(WRITE_DENIED_MESSAGE)

    # PH-06 全量输出护栏：allow_all_output=0 且 max_rows>0 时结果集截断至 max_rows。
    # 裸调用（report=None）或存量报表缺字段 → 按存量语义（allow_all_output=1）不截断。
    max_rows_cfg = int(report.get("max_rows", 0) or 0) if report else 0
    limit_rows = bool(report is not None
                      and not int(report.get("allow_all_output", 1) or 0)
                      and max_rows_cfg > 0)
    truncated_flag = None  # 本次执行是否发生截断（缓存条目/快照记录的基准值）

    prefer_cache = bool(report.get("prefer_cache", 0)) if report else False
    # 预览模式（SQL 来自表单而非数据库）时不写入 Redis
    is_preview = report is not None and sql_query != report.get("sql_query", "")
    cache_ttl_hours = int(report.get("cache_ttl_hours", 0)) if report else 0
    redis_avail = redis_cache.redis_available() if prefer_cache else False
    cache_info = None  # 缓存状态信息

    # 计算配置版本（仅当 Redis 可用时）
    config_version = None
    snapshot_key = None
    lock_key = None
    redis_prefix = ""
    mgr = None
    # 全局 Redis 管理器是单例，一次执行内只取一次，下面各分支复用。
    # redis_avail 为真必然走过这个分支（prefer_cache 来自 report，report 为
    # None 时 prefer_cache 恒为 False → redis_avail 恒为 False）。
    if redis_avail and report:
        mgr = redis_cache.get_redis_manager()
        redis_prefix = mgr.key_prefix if mgr else "sr"
        pool_id = report.get("pool_id")
        config_version = redis_cache.compute_config_version(sql_query, pool_id)
        snapshot_key = redis_cache.build_snapshot_key(redis_prefix, report_id, config_version)
        lock_key = redis_cache.build_lock_key(redis_prefix, report_id, config_version)

    # 强制刷新：清除各层缓存
    if refresh:
        cache.invalidate(report_id)
        if redis_avail and snapshot_key and mgr:
            mgr.delete_snapshot(snapshot_key)
        # 静态文件缓存联动：删除该报表全部 API 端点的静态文件（惰性重建）
        if conn is not None:
            try:
                config_db.invalidate_api_static_cache_by_report(conn, report_id)
            except Exception as e:
                logging.warning("static_cache refresh 联动失败: %s", e)

    # ---- 尝试从进程内缓存获取 ----
    cached = None if skip_cache_read else cache.get(report_id, sql_query)
    if cached is not None and _cache_matches_limit_policy(
            bool(getattr(cached, "truncated", False)), limit_rows):
        all_results = cached.results
        truncated_flag = bool(getattr(cached, "truncated", False))
        # 如果进程缓存源自 Redis，保留原始来源信息以供 UI 展示。
        # 只有「回填自 L2 快照」的 L1 条目才带 source="redis"（见下方 cache.set）；
        # 数据来自 MySQL 的 L1 条目 source=None → 报 process（2026-10-05 取数来源语义）。
        if cached.source == "redis":
            cache_info = {
                "source": "redis",
                "timestamp": cached.source_timestamp or cached.timestamp,
                "cached_at": cached.timestamp,
            }
        else:
            cache_info = {"source": "process", "timestamp": cached.timestamp}
    else:
        # ---- 尝试从 Redis 快照获取 ----
        redis_hit = False
        if redis_avail and snapshot_key and not skip_cache_read:
            if mgr:
                snapshot = mgr.get_snapshot(snapshot_key)
                if snapshot is not None and _cache_matches_limit_policy(
                        bool(getattr(snapshot, "truncated", False)), limit_rows):
                    all_results = snapshot.results
                    truncated_flag = bool(getattr(snapshot, "truncated", False))
                    cache.set(report_id, all_results, sql_query,
                                     source="redis",
                                     source_timestamp=snapshot.updated_at,
                                     truncated=truncated_flag)
                    redis_hit = True
                    cache_info = {
                        "source": "redis",
                        "timestamp": snapshot.updated_at,
                        "fresh": True,
                    }

        if not redis_hit:
            # ---- 检查是否需要走 Redis 重建锁 ----
            # force_rebuild（保活）：_mgr 仍需初始化供成功后写快照，但不取
            # 重建锁、不等他人锁结果——直接查询 MySQL，新快照原子覆盖旧值
            #（先算后换）；与用户请求触发的锁重建并发时最多重复一次查询，
            # 无正确性影响。
            lock_held = False  # 本进程是否实际持有 Redis 重建锁
            _mgr = mgr if (redis_avail and snapshot_key and lock_key) else None
            if _mgr and not skip_cache_read:
                lock_held = _mgr.acquire_lock(lock_key)
                if not lock_held:
                    # 锁已被占用 → 等待锁释放后重新读取 Redis
                    lock_held = _mgr.wait_for_lock(lock_key)
                    if lock_held:
                        # 获取到锁后先检查 Redis 是否已有数据（可能已被其他进程写入）
                        _snap = _mgr.get_snapshot(snapshot_key)
                        if _snap is not None and _cache_matches_limit_policy(
                                bool(getattr(_snap, "truncated", False)), limit_rows):
                            all_results = _snap.results
                            truncated_flag = bool(getattr(_snap, "truncated", False))
                            cache.set(report_id, all_results, sql_query,
                                             source="redis",
                                             source_timestamp=_snap.updated_at,
                                             truncated=truncated_flag)
                            redis_hit = True
                            cache_info = {
                                "source": "redis",
                                "timestamp": _snap.updated_at,
                                "fresh": True,
                            }

            try:
                if not redis_hit:
                    # ---- MySQL 查询 ----
                    clean_sql = sql_query.rstrip("; \t\n\r")
                    conn = None
                    runtime_capture = bool(
                        report is not None
                        and sql_has_write_statement(sql_query)
                        and not is_preview
                        and not force_rebuild)
                    runtime_stats = []
                    runtime_connect_ms = None
                    runtime_error = None
                    try:
                        # 连接建立与查询同受保护：MySQL 宕机（connect 立即抛
                        # InterfaceError）也须走下方过期快照兜底（docstring 承诺）
                        _t_conn = time.perf_counter()
                        conn = db.create_mysql_connection(
                            pool_config, read_timeout=read_timeout)
                        if runtime_capture:
                            runtime_connect_ms = (
                                time.perf_counter() - _t_conn) * 1000
                        if runtime_capture:
                            all_results = db.execute_mysql_query(
                                conn, clean_sql, transactional=True,
                                stats=runtime_stats)
                        else:
                            all_results = db.execute_mysql_query(
                                conn, clean_sql, transactional=True)
                    except Exception as e:
                        if runtime_capture:
                            runtime_error = e
                            if runtime_connect_ms is None:
                                runtime_connect_ms = (
                                    time.perf_counter() - _t_conn) * 1000
                        # 数据源失败（连接建立或查询期）→ 兜底读：尝试读取过期 Redis 快照
                        if _mgr and snapshot_key:
                            _snap = _mgr.get_snapshot(snapshot_key)
                            if _snap is not None and _cache_matches_limit_policy(
                                    bool(getattr(_snap, "truncated", False)), limit_rows):
                                all_results = _snap.results
                                truncated_flag = bool(getattr(_snap, "truncated", False))
                                cache_info = {
                                    "source": "redis_fallback",
                                    "timestamp": _snap.updated_at,
                                    "fresh": False,
                                }
                        if cache_info is None:
                            raise
                    finally:
                        if conn is not None:
                            conn.close()
                        if runtime_capture and (runtime_stats or runtime_error):
                            try:
                                import quality_check
                                quality_check.record_runtime_check(
                                    report, pool_config.get("id")
                                    if isinstance(pool_config, dict) else None,
                                    runtime_connect_ms, runtime_stats,
                                    error_exc=runtime_error,
                                    source="report_execute",
                                    transaction_rolled_back=bool(runtime_error))
                            except Exception:
                                logging.warning("写报表执行时质量检测记录失败",
                                                exc_info=True)

                    if cache_info is None:
                        # MySQL 查询成功 → 截断至 max_rows 后写入各层缓存
                        # （缓存即截断快照，省内存；truncated 标记随缓存条目/快照存储）
                        _cut = False
                        if limit_rows:
                            _cut, _ = _apply_max_rows(all_results, max_rows_cfg)
                            if _cut:
                                truncated_flag = True
                        _snap_ts = time.time()
                        _redis_written = False
                        if _mgr and prefer_cache and not is_preview:
                            _snap = redis_cache.ReportSnapshot(
                                results=all_results,
                                sql_query=sql_query,
                                updated_at=_snap_ts,
                                config_version=config_version or "",
                                truncated=_cut,
                            )
                            _mgr.set_snapshot(snapshot_key, _snap, ttl_hours=cache_ttl_hours)
                            _redis_written = True
                        # L1 条目不标来源：本次数据来自 MySQL，命中即报 process（2026-10-05）
                        cache.set(report_id, all_results, sql_query,
                                         truncated=_cut)
                        if _redis_written:
                            cache_info = {
                                "source": "mysql",
                                "timestamp": _snap_ts,
                                "fresh": True,
                                "snapshot_written": True,
                            }
                        else:
                            cache_info = {"source": "mysql", "snapshot_written": False}
            finally:
                # 仅当本进程实际持有锁时才释放，覆盖成功/兜底/抛异常/锁等待命中快照全部路径；
                # wait_for_lock 超时未获锁（lock_held=False）时不误删他人持有的锁。
                if _mgr and lock_key and lock_held:
                    _mgr.release_lock(lock_key)

    # 越界 result 索引安全回退：clamp 到 0..len(all_results)-1（保留 -1 哨兵语义）
    if all_results:
        if active_index != -1:
            active_index = min(max(active_index, 0), len(all_results) - 1)
    elif active_index != -1:
        active_index = 0

    # PH-06 统一兜底：陈旧全量数据（缓存/快照在全量配置下写入，或写缓存前未
    # 截断的历史数据）按当前配置截断。非就地模式不污染缓存条目/快照。
    if limit_rows:
        _cut, all_results = _apply_max_rows(all_results, max_rows_cfg, inplace=False)
        if _cut:
            truncated_flag = True

    # 对每个结果集独立执行筛选、排序、分页
    report_results = []
    # C-3 派生态：仅在「未跳过缓存读取」时启用。写报表每轮数据都会变，
    # 复用派生态会返回上一轮的旧行序；force_rebuild 是保活「先算后换」，
    # 同样不该复用旧派生态。
    derived_store = None
    if not skip_cache_read:
        _entry = cache.get(report_id, sql_query)
        if _entry is not None:
            derived_store = _entry.derived
    derived_key = None
    if derived_store is not None:
        derived_key = (
            tuple(tuple(f) for f in (filters or [])),
            tuple(tuple(s) for s in (sorts or [])),
            json.dumps(nested_filter, sort_keys=True, default=str)
            if nested_filter else None,
        )

    for i, res in enumerate(all_results):
        columns = res["columns"]
        all_rows = res["rows"]

        if derived_store is not None:
            entry_key = (derived_key, i)
            sorted_rows = derived_store.get(entry_key)
            if sorted_rows is None:
                sorted_rows = _transform_rows(all_rows, columns, filters,
                                              sorts, nested_filter)
                derived_store[entry_key] = sorted_rows
                # LRU 上限：超出则淘汰最早插入的组合，防止乱点筛选撑爆内存
                while len(derived_store) > _DERIVED_CACHE_MAX:
                    derived_store.pop(next(iter(derived_store)))
        else:
            sorted_rows = _transform_rows(all_rows, columns, filters,
                                          sorts, nested_filter)

        total = len(sorted_rows)
        if active_index == -1 or i == active_index:
            offset = (page - 1) * page_size
            page_rows = sorted_rows[offset:offset + page_size]
        else:
            page_rows = sorted_rows

        report_results.append({
            "columns": columns,
            "rows": page_rows if (active_index == -1 or i == active_index) else sorted_rows,
            "total": total,
        })

    return ReportResult(report_results, active_index, page, page_size,
                        cache_info=cache_info, truncated=truncated_flag)


def _transform_rows(all_rows, columns, filters, sorts, nested_filter):
    """筛选 → 嵌套筛选 → 排序。派生态缓存的「计算」部分（纯函数）。

    B7-4 收口：单一实现已上提到 result_transform.transform_rows，
    本函数保留为薄委托（派生缓存与既有测试仍引用该名字）。
    """
    return transform_rows(all_rows, columns, filters, sorts, nested_filter)


def _cache_matches_limit_policy(truncated: bool, limit_rows: bool) -> bool:
    """缓存条目/快照的 truncated 标记是否与当前截断策略一致。

    当前策略截断（limit_rows=True）→ 数据要么已截断（truncated=True）要么
    未截断（读取兜底 _apply_max_rows 会再截断）→ 均可用。
    当前策略不截断（limit_rows=False）→ 缓存若已截断（truncated=True）则
    缺行，视为不可用走重建。防止编辑报表开启「允许全部输出」后，SQL 未变
    导致进程缓存/Redis 快照 key 不变、TTL 内持续命中截断旧数据（PH-07）。
    """
    return limit_rows or not truncated


def _apply_max_rows(all_results: list[dict], max_rows: int,
                    inplace: bool = True) -> tuple[bool, list[dict]]:
    """对每个结果集独立截断至 max_rows 行。

    PH-06 全量输出护栏：allow_all_output=0 时结果集超过 max_rows 即截断。
    inplace=True 时就地修改结果集（供写缓存前截断，截断快照入缓存）；
    inplace=False 时返回新列表（供读取兜底，不污染缓存条目/快照）。
    返回 (是否发生过截断, 处理后的结果集列表)。
    """
    truncated = False
    if inplace:
        for res in all_results:
            rows = res.get("rows") or []
            if len(rows) > max_rows:
                res["rows"] = rows[:max_rows]
                truncated = True
        return truncated, all_results
    new_results = []
    for res in all_results:
        rows = res.get("rows") or []
        if len(rows) > max_rows:
            new_res = dict(res)
            new_res["rows"] = rows[:max_rows]
            new_results.append(new_res)
            truncated = True
        else:
            new_results.append(res)
    return truncated, new_results


# ===================================================================
# 页面渲染
# ===================================================================


def render_report_selector(conn) -> str:
    """报表中心：页头搜索 + 最近查看 + 左分类树 + 右报表卡片网格。

    ui-redesign T7.3：替代旧「下拉 + 链接树」选择页；URL/跳转协议不变。
    """
    reports = db.get_all_reports(conn)
    all_cats = db.get_all_categories(conn)
    cat_tree = db.get_category_tree(conn)
    cat_names = {c["id"]: c["name"] for c in all_cats}

    # 徽标数据：API 数、定时、保活（与报表配置页同语义；表缺失时降级为空）
    api_count: dict[int, int] = {}
    sched_report_ids: set[int] = set()
    try:
        for ep in db.get_all_api_endpoints(conn):
            rid = ep.get("report_id")
            if rid is not None:
                api_count[rid] = api_count.get(rid, 0) + 1
        for s in db.get_all_schedules(conn):
            if not s.get("enabled"):
                continue
            for row in db.get_schedule_reports(conn, s["id"]):
                sched_report_ids.add(row["report_id"])
    except Exception:
        pass

    cat_reports: dict[int, list] = {}
    uncategorized: list = []
    for r in reports:
        cid = r.get("category_id")
        if cid is not None:
            cat_reports.setdefault(cid, []).append(r)
        else:
            uncategorized.append(r)

    def _badge(kind: str) -> str:
        m = {
            "sched": '<span class="badge badge-warn">定时</span>',
            "keep": '<span class="badge badge-ok">保活</span>',
            # 写状态三态（m00206）：纯读不挂标；含写拒绝=黄，含写放行=红
            "deny": '<span class="badge badge-warn">禁止写</span>',
            "write": '<span class="badge badge-danger">写操作</span>',
        }
        return m.get(kind, "")

    def _card(r: dict) -> str:
        rid = r["id"]
        cid = r.get("category_id")
        cname = cat_names.get(cid, "未分类") if cid is not None else "未分类"
        memo = (r.get("memo") or "").strip()
        memo_short = _escape(memo[:60] + ("…" if len(memo) > 60 else ""))
        kw = _escape((r.get("name") or "") + " " + memo).lower()
        tags = []
        if rid in sched_report_ids:
            tags.append(_badge("sched"))
        if r.get("keepalive_enabled"):
            tags.append(_badge("keep"))
        # 徽标只看「SQL 是否含写」+「allow_write」的组合，不看 allow_write 单值：
        # 纯读报表 historically 会被压成 0，旧逻辑（not allow_write）于是招出红标噪音。
        if sql_contains_write(r.get("sql_query") or ""):
            if int(r.get("allow_write", 1) or 0):
                tags.append(_badge("write"))
            else:
                tags.append(_badge("deny"))
        n_api = api_count.get(rid, 0)
        if n_api:
            tags.append(f'<span class="badge badge-info">{n_api} 个 API</span>')
        return (
            f'<a class="report-card" href="/report?id={rid}" '
            f'data-cat="{_escape(cname)}" data-kw="{kw}">'
            f'<div class="t">{_escape(r["name"])}</div>'
            f'<div class="meta">{_escape(cname)}</div>'
            + (f'<div class="desc">{memo_short}</div>' if memo_short else "")
            + f'<div class="tags">{"".join(tags)}</div></a>'
        )

    def _tree(nodes: list[dict], depth: int = 0) -> str:
        html = ""
        for node in nodes:
            cid = node["id"]
            n = len(cat_reports.get(cid, []))
            kids = node.get("children") or []
            pad = "padding-left:%dpx" % (8 + depth * 16)
            chevron = (
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
                'stroke-width="1.5" data-chevron><path d="m9 6 6 6-6 6"/></svg>'
                if kids else ""
            )
            html += (
                f'<div class="cat" data-cat="{_escape(node["name"])}" style="{pad}" '
                f'data-has-kids="{"1" if kids else "0"}">'
                f'{chevron}<span>{_escape(node["name"])}</span>'
                f'<span class="cnt">{n}</span></div>'
            )
            if kids:
                html += '<div class="kids">' + _tree(kids, depth + 1) + "</div>"
        n_un = len(uncategorized)
        return html

    tree_html = (
        '<div class="cat active" data-cat="all">'
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">'
        '<path d="M4 6h16M4 12h16M4 18h10"/></svg>'
        f'<span>全部报表</span><span class="cnt">{len(reports)}</span></div>'
        + _tree(cat_tree)
        + (
            '<div class="cat" data-cat="未分类">'
            '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">'
            '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/></svg>'
            f'<span>未分类</span><span class="cnt">{len(uncategorized)}</span></div>'
            if uncategorized else ""
        )
    )

    cards = "".join(_card(r) for r in reports)
    if not reports:
        # PH-09 空状态引导：无报表时以三步指引替代网格与空态文案
        right_html = (
            '<div class="card" style="border:1px dashed #c7d2fe;'
            'background:#f5f7ff;padding:16px 20px">'
            '<h3>🚀 开始使用</h3>'
            '<p>'
            '三步开始：① 添加连接池 → ② 创建报表 → ③ 发布 API 接口</p>'
            '<a href="/config" class="btn btn-primary btn-sm">前往配置管理</a>'
            '</div>'
        )
    else:
        right_html = (
            '<div class="card-grid" id="rc-grid">' + cards + "</div>"
            '<div class="card empty" id="rc-empty" style="display:none;'
            'text-align:center;padding:40px">'
            '<div>没有匹配的报表</div>'
            '<div class="muted">换个关键词，或清除筛选查看全部</div>'
            '</div>'
        )

    body = render_page_header(title="报表中心", active_nav="report")
    body += """
<div class="page-head">
  <div>
    <h1>报表中心</h1>
    <div class="sub">按分类浏览，或搜索报表名称与备注</div>
  </div>
  <div class="actions">
    <div class="search-box">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
      <input class="input" id="rc-search" placeholder="搜索报表…">
    </div>
    <a class="btn btn-primary" href="/config/reports/add">+ 新建报表</a>
  </div>
</div>
"""
    # 批次6#22：最近查看挂载点（公共 JS initRecentReports 渲染）
    body += """
<div class="card">
  <div class="card-head"><h2>最近查看</h2></div>
  <div id="recent-reports-mount"><div class="muted" id="rc-recent-empty">暂无最近查看记录</div></div>
</div>
"""
    body += (
        '<div class="split">'
        '<aside class="card">'
        '<div class="card-head"><h2>分类</h2></div>'
        f'<div class="tree" id="rc-tree">{tree_html}</div>'
        "</aside>"
        "<div>" + right_html + "</div>"
        "</div>"
    )
    body += """
<script>
(function () {
  var kw = "", cat = "all";
  var search = document.getElementById('rc-search');
  var empty = document.getElementById('rc-empty');
  var grid = document.getElementById('rc-grid');
  function apply() {
    if (!grid) return;
    var shown = 0;
    Array.prototype.forEach.call(grid.querySelectorAll('.report-card'), function (a) {
      var okCat = (cat === 'all') || (a.getAttribute('data-cat') === cat);
      var okKw = !kw || (a.getAttribute('data-kw') || '').indexOf(kw) >= 0;
      var show = okCat && okKw;
      a.style.display = show ? '' : 'none';
      if (show) shown++;
    });
    grid.style.display = shown ? '' : 'none';
    if (empty) empty.style.display = shown ? 'none' : 'block';
  }
  if (search) search.addEventListener('input', function () {
    kw = this.value.trim().toLowerCase(); apply();
  });
  var tree = document.getElementById('rc-tree');
  if (tree) {
    tree.addEventListener('click', function (e) {
      var node = e.target.closest('.cat, .leaf');
      if (!node || !tree.contains(node)) return;
      if (e.target.closest('[data-chevron]')) {
        var kids = node.nextElementSibling;
        if (kids && kids.classList.contains('kids')) kids.classList.toggle('on');
        var chev = node.querySelector('[data-chevron]');
        if (chev) chev.style.transform = kids && kids.classList.contains('on') ? 'rotate(90deg)' : '';
        e.preventDefault();
        return;
      }
      Array.prototype.forEach.call(tree.querySelectorAll('.cat, .leaf'), function (x) {
        x.classList.remove('active');
      });
      node.classList.add('active');
      cat = node.getAttribute('data-cat') || 'all';
      apply();
      /* 交互统一（BUG-3 同源）：行点击只做筛选/选中；展开折叠属于独立箭头
         [data-chevron] 的分支，不在这里再做一次。历史写法在本分支又 toggle 了
         一次 .kids，导致「点一下既筛选又折叠」，与 /config/reports 左树行为冲突。 */
    });
  }
  // 最近查看挂载点：有记录时隐藏占位
  var mount = document.getElementById('recent-reports-mount');
  if (mount) {
    var mo = new MutationObserver(function () {
      var ph = document.getElementById('rc-recent-empty');
      if (ph && mount.querySelectorAll('.report-card').length) ph.remove();
    });
    mo.observe(mount, {childList: true, subtree: true});
  }
})();
</script>
"""
    body += _footer()
    return body


def render_report_page(conn, report_id: int, page: int = 1,
                       page_size: Optional[int] = None,
                       pool_override: Optional[dict] = None,
                       sorts=None, filters=None,
                       refresh: bool = False,
                       cols_raw: str = None,
                       sql_override: str = None,
                       active_index: int = 0,
                       result_names_override: str = None,
                       flash: str = None,
                       report_override: dict = None,
                       nested_filter: dict = None,
                       freeze: int = None) -> str:
    """
    渲染报表数据展示页，支持多字段排序/筛选/自定义列/多结果集。
    cols_raw: 原始 cols 参数字符串（如 "id,name,age"），由 execute_report 结果中的列名解析。
               为 None 表示全部显示。
    sql_override: 预览模式时替代 report["sql_query"] 的临时 SQL，不保存到数据库。
    active_index: 当前激活的结果集索引。
    flash: 操作结果提示（如 API 快捷开关回跳），None=不显示。
    report_override: 预览报表配置 dict（新建表单预览等无库中报表的场景），
                     提供后不再按 report_id 从库中读取。
    freeze: URL 显式指定的前 N 列固定数（None 表示未指定，按 0 处理）。
    """
    if report_override is not None:
        report = report_override
    else:
        report = db.get_report(conn, report_id)
    if not report:
        return _render_page_header() + '<div class="flash flash-error">错误: 报表不存在</div>' + _footer()

    if page_size is None or page_size < 1:
        page_size = report["default_page_size"]

    if pool_override:
        pool_config = pool_override
    else:
        pool_id = report["pool_id"]
        if pool_id is None:
            return (_render_page_header() +
                    f'<div class="flash flash-error">该报表 "{_escape(report["name"])}" 关联的连接池已被删除。'
                    f' 请前往 <a href="/config">配置管理</a> 重新指定连接池。</div>' +
                    _footer())
        pool_config = db.get_pool(conn, pool_id)
        if not pool_config:
            return (_render_page_header() +
                    render_sql_error_section(
                        f'报表「{report["name"]}」关联的连接池不存在',
                        f'报表 #{report_id} 关联的连接池（pool_id={pool_id}）在配置中不存在',
                        report_id=report_id, guide_key="pool_missing") +
                    _footer())

    actual_sql = sql_override or report["sql_query"]
    try:
        result = execute_report(report_id, actual_sql, pool_config,
                                page, page_size, sorts or [], filters or [], refresh,
                                active_index, report, conn,
                                read_timeout=30, nested_filter=nested_filter)
    except Exception as e:
        logging.error("报表 %d 查询执行失败: %s", report_id, e, exc_info=True)
        pool_name = pool_config.get("name", "?")
        pool_host = pool_config.get("host", "?")
        pool_port = pool_config.get("port", "?")
        pool_user = pool_config.get("user", "?")
        friendly, raw = humanize_db_error(e)
        return (_render_page_header() +
                render_sql_error_section(friendly, raw, report_id=report_id,
                                         error=e) +
                f'<div class="flash flash-error">连接池: {_escape(str(pool_name))}'
                f' ({_escape(str(pool_host))}:{pool_port}, 用户: {_escape(str(pool_user))})'
                f'</div>' + _footer())

    # 越界/空结果集安全：以执行结果为准对 active_index 做上界 clamp（保留 -1 哨兵），
    # 防止调用方构造越界 ReportResult 时 result.columns 等属性抛 IndexError 导致 500。
    if result.results:
        if result.active_index != -1:
            result.active_index = min(max(result.active_index, 0), len(result.results) - 1)
    elif result.active_index != -1:
        result.active_index = 0
    active_index = result.active_index

    # 从原始 cols 字符串解析自定义列（利用 execute_report 已获取的列名）
    all_cols = result.columns
    if cols_raw:
        display_columns = _parse_cols({"cols": [cols_raw]}, all_cols)
    else:
        display_columns = None

    return _build_report_html(conn, report, result, pool_config,
                              sorts or [], filters or [], refresh,
                              display_columns, sql_override, active_index,
                              result_names_override=result_names_override,
                              flash=flash, nested_filter=nested_filter,
                              freeze=freeze)


# ===================================================================
# HTML 构建（核心）
# ===================================================================


def _build_report_html(conn, report: dict, result: ReportResult,
                       pool_config: dict = None,
                       sorts=None, filters=None,
                       refresh: bool = False,
                       display_columns: list[str] = None,
                       sql_override: str = None,
                       active_index: int = 0,
                       result_names_override: str = None,
                       flash: str = None,
                       nested_filter: dict = None,
                       freeze: int = None) -> str:
    """
    构建完整的报表 HTML，支持多结果集下拉切换。
    sorts/filters 均为列表。
    display_columns: 用户自定义的显示列列表（顺序 + 可见性），None 表示全部显示。
    sql_override: 预览模式时替代 report["sql_query"] 的临时 SQL。
    active_index: 当前激活的结果集索引。
    flash: 操作结果提示（如 API 快捷开关回跳），None=不显示。
    freeze: URL 显式指定的前 N 列固定数（None 表示未指定，按 0 处理）。
    """
    sorts = sorts or []
    filters = filters or []
    report_id = report["id"]
    actual_sql = sql_override or report["sql_query"]
    qs_page_size = result.page_size
    all_columns = list(result.columns)
    if display_columns is None:
        display_columns = all_columns
    cols_param = _build_cols_param(display_columns, all_columns)
    freeze_cols = 0
    if freeze is not None:
        try:
            freeze_cols = min(max(0, int(freeze)), len(display_columns))
        except (TypeError, ValueError):
            freeze_cols = 0
    freeze_param = f"freeze={freeze_cols}" if freeze is not None else ""
    freeze_attr = f' data-freeze="{freeze_cols}" data-freeze-explicit="{"1" if freeze is not None else "0"}"'

    # ---- 多结果集 ----
    num_results = len(result.results)
    # 解析 result_names（每行一个名称，JSON 格式字符串），补齐/截断到实际结果数
    result_names_raw = result_names_override if result_names_override else (report.get("result_names", "") or "")
    result_names = parse_result_names(result_names_raw, num_results)
    swi = ("report" if not sql_override else "report/preview")
    result_selector_html = build_result_selector_html(
        report_id, qs_page_size, result_names, active_index, sql_override, swi,
        filters=filters, sorts=sorts, freeze_param=freeze_param)

    # ---- Debug 信息、当前规则、备注均委托给 render.py 渲染 ----
    debug_html = build_debug_section_html(
        pool_config, actual_sql, active_index, num_results, result_names, filters, sorts)
    presets = []
    if report_id > 0:
        try:
            presets = db.list_report_presets(conn, report_id)
        except Exception as e:  # noqa: BLE001
            logging.warning("加载报表 %d 规则预设失败: %s", report_id, e)
            presets = []
    current_rules_html = build_current_rules_section_html(
        filters, sorts, display_columns, all_columns, nested_filter=nested_filter,
        presets=presets, report_id=report_id, active_index=active_index,
        result_names=result_names, num_results=num_results,
        page_size=qs_page_size, page=result.page,
        freeze_cols=freeze_cols)
    memo_html = build_memo_section_html(report.get("memo") or "", report_id)

    # ---- API URL 区域 ----
    try:
        api_endpoints = db.get_api_endpoints_by_report(conn, report_id)
        # base_url 仅作服务端兜底值（无 JS 时可用）；页面加载后 JS 用
        # window.location.origin 覆盖（与 API 配置后台一致，显示用户实际访问的地址）
        base_url = app_config.get_server_base_url()
        api_urls_html = build_api_urls_section_html(api_endpoints, base_url)
    except Exception:
        api_urls_html = ""
        api_endpoints = []

    # 备注或任一 API 接口说明含 ```mermaid 块时按需注入 mermaid 渲染脚本
    # （api-desc-markdown T5；渐进增强：JS 加载失败时页面显示 <pre class="mermaid">
    # 转义源码，不空白；无 mermaid 内容时零请求）
    # startOnLoad 由 _MERMAID_INIT_JS 锁定为 false：备注/接口页卡初始 display:none，
    # 隐藏容器里量测全 0 → mermaid 会渲染成 16×16 空图并打上 data-processed（事后 run
    # 会跳过它）→ 改由页卡可见时渲染（_FOOTER_GLUE 的 renderTabMermaid，2026-10-09 修复）。
    mermaid_sources = [report.get("memo") or ""]
    mermaid_sources += [ep.get("description") or "" for ep in api_endpoints]
    mermaid_scripts = ""
    if any(markdown_render.contains_mermaid(s) for s in mermaid_sources):
        mermaid_scripts = (
            f'<script src="{markdown_render.MERMAID_JS_URL}"></script>\n'
            '<script>if (window.mermaid) { '
            + _MERMAID_INIT_JS +
            ' }</script>\n')

    # ---- 结果参数（多结果集时附加到 URL） ----
    result_param = f"result={active_index}" if num_results > 1 else ""

    # ---- 构建表单隐藏字段（排序、列等状态通过隐藏 input 保留） ----
    filter_form_id = "ff"
    form_hidden = [f'<input type="hidden" name="id" value="{report_id}">',
                   f'<input type="hidden" name="page_size" value="{qs_page_size}">']
    if result_param:
        form_hidden.append(f'<input type="hidden" name="result" value="{active_index}">')
    for col, dir_ in sorts:
        form_hidden.append(f'<input type="hidden" name="sort" value="{_escape(col)}">')
        form_hidden.append(f'<input type="hidden" name="dir" value="{_escape(dir_)}">')
    if cols_param:
        form_hidden.append(f'<input type="hidden" name="cols" value="{_escape(",".join(display_columns))}">')
    if nested_filter:
        # 保留嵌套筛选参数（FR-005）：随筛选表单提交原样带回
        nf_val = urllib.parse.quote(json.dumps(nested_filter, ensure_ascii=False), safe='')
        form_hidden.append(f'<input type="hidden" name="nested_filter" value="{_escape(nf_val)}">')
    if freeze is not None:
        form_hidden.append(f'<input type="hidden" name="freeze" value="{freeze_cols}">')
    form_hidden_str = "\n    ".join(form_hidden)

    # ---- 排序栏、表头、数据行、缓存标记、控制栏、面板均由 render.py 渲染 ----
    sort_bar_html = build_sort_bar_html(
        report_id, qs_page_size, sorts, filters, cols_param, result_param,
        nested_filter=nested_filter, freeze_param=freeze_param)
    display_indices = column_indices(display_columns, all_columns)
    hidden_columns = [c for c in all_columns if c not in set(display_columns)]
    hidden_indices = column_indices(hidden_columns, all_columns)
    thead_str = build_table_header_html(
        all_columns, display_columns, sorts, filters, report_id, qs_page_size, cols_param, result_param,
        nested_filter=nested_filter, hidden_columns=hidden_columns,
        freeze_param=freeze_param)

    # 批次5#19：空态区分——有筛选时显示「没有符合筛选条件的行」+ 清除筛选链接
    clear_filters_href = build_clear_filters_href(
        report_id, qs_page_size, sorts, cols_param, result_param,
        nested_filter=nested_filter, freeze_param=freeze_param)
    tbody = build_table_body_html(result.rows, display_indices,
                                  filters=filters or None,
                                  clear_filters_href=clear_filters_href,
                                  display_columns=display_columns,
                                  hidden_indices=hidden_indices,
                                  hidden_columns=hidden_columns)

    # R2-D：详情页表格下方恒显分页条（单页/空结果也显示 ‹ 1 › + 跳转）
    pagination = _build_pagination(report_id, result.page, result.total_pages,
                                    result.page_size, result.total, sorts, filters, cols_param, result_param if num_results > 1 else "",
                                    nested_filter=nested_filter, always=True,
                                    freeze_param=freeze_param)

    cache_badge = build_cache_badge_html(result.cache_info,
        prefer_cache=bool(report.get("prefer_cache")),
        cache_ttl_hours=int(report.get("cache_ttl_hours") or 0))

    # R2-D：结果集 segment 并入工具行（多结果集时；build_controls_bar_html
    # 的 result_html 槽位），不再单独占一行
    controls = build_controls_bar_html(
        report_id, qs_page_size, sorts, filters, cols_param, display_columns,
        active_index, cache_badge, result.total, result.total_pages,
        result_param=result_param, page=result.page, nested_filter=nested_filter,
        result_html=result_selector_html, freeze_param=freeze_param)

    filter_action_html, clear_html = build_filter_action_html(
        report_id, qs_page_size, sorts, cols_param, result_param, filters,
        nested_filter=nested_filter, freeze_param=freeze_param)

    first_row_samples = {}
    if result.rows:
        _first_row = result.rows[0]
        for _idx, _col in enumerate(all_columns):
            if _idx < len(_first_row):
                first_row_samples[_col] = format_cell(_first_row[_idx])
    field_settings_html = build_field_settings_panel_html(
        all_columns, display_columns, first_row=first_row_samples)
    sort_settings_html = build_sort_settings_panel_html(sorts, all_columns)
    filter_form_html = build_filter_form_html(filter_form_id, form_hidden_str)

    # ---- 组装最终 HTML ----
    flash_html = build_flash_html(flash) if flash else ""
    # PH-05 写操作警示条：allow_write=1 且实际 SQL 含写语句 → 页面顶部显著警示
    # （allow_write=0 时执行已被 execute_report 拦截，不会到达渲染）
    write_banner = ''
    if int(report.get("allow_write", 1) or 0) and sql_contains_write(actual_sql):
        write_banner = ('<div class="flash-warn" style="'
                        + _BANNER_STYLE + '">'
                        f'{_icon("alert")} {WRITE_ALLOWED_BANNER}'
                        '</div>')
    # PH-07 截断提示条：本次执行发生 max_rows 截断时，页面顶部提示
    # （编辑页「允许全部输出」可关闭截断；提示中的 N 取当前配置的 max_rows）
    trunc_banner = ''
    if result.truncated:
        trunc_banner = ('<div class="flash-warn" style="'
                        + _BANNER_STYLE + '">'
                        f'{_icon("alert")} 结果超过 '
                        + str(int(report.get("max_rows") or 100000))
                        + ' 行，已截断显示前 '
                        + str(int(report.get("max_rows") or 100000))
                        + ' 行；如需全量输出请在编辑页开启「允许全部输出」'
                        '</div>')
    # 无库中报表的预览（新建表单预览，report_id=0）不显示编辑入口
    edit_btn = ''
    if report_id > 0:
        edit_btn = (f'<div>'
                    f'<a href="/config/reports/{report_id}/edit" class="btn btn-outline btn-sm" target="_blank" rel="noopener">编辑</a>'
                    f'</div>')

    # ---- 批次6 页内脚本（spec ux-optimization）----
    # #25 列设置记忆：页面加载时按 URL cols 参数写 / 按 localStorage 读应用。
    # #22 最近查看：正式查看（非预览）成功渲染后写 sqlreport_recent；
    # 预览模式不记录（临时 SQL 不算「查看该报表」）。报表名经 _js_string
    # 安全内嵌，防 </script> 提前闭合。report_id 为 0（无库报表预览）时不注入。
    b6_scripts = ""
    if report_id > 0:
        recent_call = (f"    saveRecentVisit({int(report_id)}, "
                       f"{_js_string(report['name'])});\n"
                       if not sql_override else "")
        b6_scripts = (
            "<script>\n"
            "onReady(function() {\n"
            f"    applyStoredCols({int(report_id)});\n"
            f"{recent_call}"
            "});\n"
            "</script>\n")

    # ---- 页头 + 横幅 + 备注摘要 + Tab 分组（T7.4 详情重构）----
    pool_name_esc = _escape(str((pool_config or {}).get("name") or ""))
    compact_switch = _build_compact_switcher(conn, report_id)
    edit_action = ""
    if report_id > 0:
        edit_action = (
            f'<a href="/config/reports/{report_id}/edit" class="btn btn-secondary" '
            f'target="_blank" rel="noopener">编辑</a>')
    quality_action = ""
    if report_id > 0 and not sql_override:
        if sql_has_write_statement(actual_sql):
            quality_action = (
                '<button type="button" class="btn btn-secondary" disabled '
                'title="含写入语句的报表不提供主动检测；将在报表实际执行时自动记录检测结果">质量检测</button>')
        else:
            # 只查看该报表最近一次检测结果；发起新检测需在结果页点击「开始检测/重新检测」，避免每次查看都触发新一轮检测
            quality_cols = f"&{cols_param}" if cols_param else ""
            quality_freeze = f"&{freeze_param}" if freeze_param else ""
            quality_action = (
                f'<a href="/quality/report?id={report_id}{quality_cols}{quality_freeze}" '
                f'class="btn btn-secondary" '
                'title="查看该报表的质量检测结果">质量检测</a>')
    page_head = f'''
<div class="page-head">
  <div>
    <div class="crumb"><a href="/report">报表中心</a></div>
    <h1>{_escape(report["name"])}{compact_switch}</h1>
    <div class="sub">连接池：{pool_name_esc}</div>
  </div>
  <div class="actions">
    <span class="summary-line">{cache_badge}</span>
    {quality_action}
    {edit_action}
    <button type="button" class="btn btn-secondary" onclick="openPanel('modal-export')">导出</button>
    <form method="post" action="/report" style="display:inline">
      <input type="hidden" name="action" value="refresh_cache">
      <input type="hidden" name="id" value="{report_id}">
      <input type="hidden" name="page" value="{result.page}">
      <input type="hidden" name="page_size" value="{qs_page_size}">
      {"".join(f'<input type="hidden" name="sort" value="{_escape(c)}"><input type="hidden" name="dir" value="{_escape(d)}">' for c, d in sorts)}
      {filter_hidden_inputs(filters or []) if filters else ""}
      {f'<input type="hidden" name="cols" value="{_escape(",".join(display_columns))}">' if cols_param else ""}
      {f'<input type="hidden" name="nested_filter" value="{_escape(urllib.parse.quote(json.dumps(nested_filter, ensure_ascii=False), safe=""))}">' if nested_filter else ""}
      {f'<input type="hidden" name="freeze" value="{freeze_cols}">' if freeze is not None else ""}
      {f'<input type="hidden" name="result" value="{active_index}">' if result_param else ""}
      <button type="submit" class="btn btn-primary">刷新数据</button>
    </form>
  </div>
</div>
'''
    preview_banner = (
        '<div class="flash flash-warn" style="' + _BANNER_STYLE + '">'
        f'{_icon("search")} 预览模式 — 当前显示的是未保存的临时 SQL 查询结果，点击筛选/排序将跳转到正式报表。'
        '</div>' if sql_override else '')

    memo_text = (report.get("memo") or "").strip()
    memo_bar = ""
    if memo_text:
        memo_one = _escape(memo_text.replace("\n", " ")[:80] + ("…" if len(memo_text) > 80 else ""))
        memo_bar = (
            '<div class="memo-bar"><strong style="flex:0 0 auto">备注</strong>'
            f'<span class="txt">{memo_one}</span>'
            '<button type="button" class="btn btn-sm btn-ghost" onclick="gotoTab(\'memo\')">查看全文</button>'
            '</div>')

    def _tab(key: str, label: str, active: bool = False, badge: str = "") -> str:
        cls = "tab active" if active else "tab"
        return f'<button type="button" class="{cls}" role="tab" data-tab="{key}" onclick="gotoTab(\'{js_arg(key)}\')">{label}{badge}</button>'

    api_badge = (f'<span class="badge badge-info">'
                 f'{len(api_endpoints)}</span>') if api_endpoints else ""
    tabs_nav = ('<div class="tabs" role="tablist">'
                + _tab("data", "数据", True)
                + _tab("rules", "规则")
                + _tab("api", "接口", badge=api_badge)
                + _tab("debug", "调试")
                + _tab("memo", "备注")
                + "</div>")

    data_panel = (
        f'<div class="tabpanel active" data-panel="data" id="reportDataPanel"{freeze_attr}>'
        + '<div class="report-data-workspace" id="reportDataWorkspace">'
        + controls
        + filter_action_html + clear_html
        + sort_bar_html
        + filter_form_html
        + f'<div class="table-wrap" id="reportDataTableWrap" data-freeze="{freeze_cols}">'
          '<table id="reportDataTable" class="report-data-table">'
          + thead_str + tbody + "</table></div>"
        + pagination
        + "</div>"
        + build_cell_pop_html()
        + "</div>"
    )
    rules_panel = ('<div class="tabpanel" data-panel="rules">' + current_rules_html + "</div>")
    # R2-D（原型 page-detail「接口」页签）：card + card-head 标题/入口按钮，
    # 内容为与列表页同一实现的 api-row 卡片行（build_api_urls_section_html
    # 委托 build_api_endpoints_list_html，禁止复制第二套实现）。
    # 入口按钮：「新增 API 接口」（本报表上下文，report_id>0 才有新建表单）
    # +「管理全部接口」；空态同样给出新增入口。
    api_new_btn = (
        f'<a class="btn btn-sm btn-primary" '
        f'href="/config/reports/{report_id}/api_endpoints/new">新增 API 接口</a>'
        if report_id > 0 else "")
    api_actions = (f'<div class="actions">{api_new_btn}'
                   '<a class="btn btn-sm btn-outline" href="/config/api-endpoints">管理全部接口</a>'
                   '</div>')
    api_panel_inner = (
        '<div class="card"><div class="card-head">'
        '<h2>本报表的 API 接口</h2>'
        + api_actions +
        '</div>'
        + (api_urls_html or '<div class="muted">本报表尚未发布 API 接口。</div>')
        + '</div>')
    api_panel = ('<div class="tabpanel" data-panel="api">' + api_panel_inner + "</div>")
    debug_panel = '<div class="tabpanel" data-panel="debug">' + debug_html + "</div>"
    memo_panel = '<div class="tabpanel" data-panel="memo">' + memo_html + "</div>"

    backdrop = '<div class="backdrop" id="report-backdrop"></div>'

    body = (_render_page_header(
                title=f'{_escape(report["name"])} - SqlReport') +
            page_head +
            preview_banner +
            write_banner +
            trunc_banner +
            flash_html +
            _build_redis_banners(result.cache_info) +
            memo_bar +
            tabs_nav +
            data_panel +
            rules_panel +
            api_panel +
            debug_panel +
            memo_panel +
            field_settings_html +
            sort_settings_html +
            build_export_modal_html(
                report_id, sorts, filters, cols_param, display_columns,
                active_index, result_param=result_param,
                nested_filter=nested_filter) +
            backdrop +
            mermaid_scripts +
            b6_scripts +
            _footer())
    return body



def _build_compact_switcher(conn, current_id: int = None) -> str:
     """详情页头部紧凑报表切换 select（按分类层级树状呈现）。"""
     if not current_id:
         return ""
     reports = db.get_all_reports(conn)
     cat_tree = db.get_category_tree(conn)
     cat_reports: dict = {}
     for r in reports:
         cid = r.get("category_id")
         if cid is not None:
             cat_reports.setdefault(cid, []).append(r)
     uncategorized = [r for r in reports if r.get("category_id") is None]

     def _render_tree(nodes: list[dict], depth: int = 0) -> str:
         html = ""
         indent = "　" * depth
         for node in nodes:
             cid = node["id"]
             rpts = cat_reports.get(cid, [])
             if rpts or node.get("children", []):
                 html += f'<option value="" disabled>{indent}{_escape(node["name"])}</option>'
                 for r in rpts:
                     sel = ' selected' if r["id"] == current_id else ''
                     html += f'<option value="{r["id"]}"{sel}>{indent}　{_escape(r["name"])}</option>'
                 if node.get("children", []):
                     html += _render_tree(node["children"], depth + 1)
             else:
                 html += f'<option value="" disabled>{indent}({_escape(node["name"])} - 无报表)</option>'
                 if node.get("children", []):
                     html += _render_tree(node["children"], depth + 1)
         return html

     opts = _render_tree(cat_tree)
     for r in uncategorized:
         sel = ' selected' if r["id"] == current_id else ''
         opts += f'<option value="{r["id"]}"{sel}>(未分类) {_escape(r["name"])}</option>'
     if not any(r["id"] == current_id for r in reports):
         opts = f'<option value="{current_id}" selected>（当前报表）</option>' + opts
     return (
         '<select class="select compact-switch" '
         "onchange=\"if(this.value)navigateTo('/report?id='+this.value)\" "
         'aria-label="切换报表">' + opts + "</select>"
     )


def _build_report_switcher(conn, current_id: int = None) -> str:
    """构建报表切换下拉框（按分类层级树状呈现）"""
    reports = db.get_all_reports(conn)
    all_cats = db.get_all_categories(conn)
    cat_tree = db.get_category_tree(conn)
    return build_report_switcher_html(reports, all_cats, cat_tree, current_id)


# ===================================================================
# 入口（_build_pagination 已移至 render.py，通过别名保持 API 兼容）
# ===================================================================


def _handle_refresh_cache(conn, form_data: dict) -> tuple[int, str, dict]:
    """处理「重建缓存」POST：强制刷新缓存后 302 回跳报表页。

    回跳保留当前视图全部状态参数（page/page_size/sort/dir/filters/cols/result），
    并附带 flash 提示（复用 config 表单 POST + 回跳模式）：预填成功 →
    「缓存已重建」；报表/连接池缺失或执行异常 → 错误提示（不以成功文案
    掩盖失败，spec ux-optimization 批次1#2）。
    预填失败不影响回跳（错误在回跳后的页面展示）。
    """
    try:
        report_id = int(_qs_val(form_data, "id", "") or "")
    except (ValueError, TypeError):
        return 302, "/report", {}
    if report_id <= 0:
        return 302, "/report", {}
    report = db.get_report(conn, report_id)
    # flash 默认成功；预填未执行（报表/连接池缺失）或执行异常时改为错误提示，
    # 避免「假绿色横幅」（spec ux-optimization 批次1#2）
    refresh_ok = bool(report)
    if report:
        pool_id = report.get("pool_id")
        pool_config = db.get_pool(conn, pool_id) if pool_id else None
        if not pool_config:
            refresh_ok = False
        else:
            page = max(1, app_config.safe_int(_qs_val(form_data, "page"), 1))
            page_size = None
            parsed_page_size = app_config.safe_int(_qs_val(form_data, "page_size"), None)
            if parsed_page_size is not None:
                page_size = _clamp_ui_page_size(parsed_page_size)
            sorts = parse_sorts(form_data)
            filters = _parse_filters(form_data)
            active_index = parse_result_index(form_data)
            try:
                execute_report(report_id, report["sql_query"], pool_config,
                               page, page_size, sorts, filters, True,
                               active_index, report, conn,
                               read_timeout=30)
            except Exception as e:
                logging.warning("refresh_cache 预填失败: %s", e)
                refresh_ok = False
    # 回跳：保留视图状态参数 + flash（parse_qs → urlencode 往返保持编码一致；
    # urlencode 自动百分号编码中文，规避 latin-1 响应头限制）
    flash_msg = ("缓存已重建" if refresh_ok
                 else "错误: 缓存重建失败，数据未刷新，请稍后重试或检查数据库连接")
    keep = {"id": [str(report_id)], "flash": [flash_msg]}
    for key, vals in form_data.items():
        if key in ("page", "page_size", "sort", "dir", "cols", "result", "freeze", "nested_filter"):
            keep[key] = vals
        elif key.startswith("f_") or key.startswith("op_"):
            keep[key] = vals
    return 302, "/report?" + urllib.parse.urlencode(keep, doseq=True), {}


# ---------------------------------------------------------------------------
# 报表规则预设（保存 / 应用 / 改名 / 删除）
# ---------------------------------------------------------------------------

def _form_int(form_data: dict, key: str, default=None):
    raw = _qs_val(form_data, key, "")
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _rules_dict_from_form(form_data: dict):
    """从表单隐藏域 rule_json 解析规则对象；空视为 {}，非法/非对象返回 None。"""
    raw = _qs_val(form_data, "rule_json", "") or ""
    if not raw.strip():
        return {}
    try:
        rules = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    return rules if isinstance(rules, dict) else None


def _result_index_from_rules(rules: dict, fallback=None):
    """规则 JSON 的 result 键优先（与子表格关联）；否则用表单 result 回退。"""
    raw = rules.get("result") if isinstance(rules, dict) else None
    if raw is None:
        return fallback
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return fallback


def _report_url_with_rules(report_id: int, rules: dict,
                           result_index=None, page: int = 1,
                           page_size: int = None, flash: str = None) -> str:
    """由规则 JSON 构造报表页 URL（应用预设 / 保存等回跳的单一构造）。

    显式只带 id/page/page_size + 规则 JSON 对应参数：应用预设时即等价于
    用预设规则整体替换当前报表规则（旧筛选/排序/字段/嵌套条件全部丢弃）。
    """
    rules = rules if isinstance(rules, dict) else {}
    pairs = [("id", str(int(report_id))), ("page", str(max(1, int(page or 1))))]
    if page_size:
        try:
            ps = int(page_size)
        except (TypeError, ValueError):
            ps = 0
        if ps > 0:
            pairs.append(("page_size", str(ps)))
    filters = rules.get("filters")
    if isinstance(filters, list):
        for f in filters:
            if not isinstance(f, dict):
                continue
            col = f.get("col")
            if col is None or str(col) == "":
                continue
            col = str(col)
            val = f.get("val", f.get("value", ""))
            if val is None:
                val = ""
            pairs.append(("f_" + col, str(val)))
            op = f.get("op") or DEFAULT_OP
            if str(op) not in (DEFAULT_OP, "nofilter"):
                pairs.append(("op_" + col, str(op)))
    sorts = rules.get("sorts")
    if isinstance(sorts, list):
        for s in sorts:
            if not isinstance(s, dict):
                continue
            col = s.get("col")
            if col is None or str(col) == "":
                continue
            d = s.get("dir") if s.get("dir") in ("asc", "desc") else "asc"
            pairs.append(("sort", str(col)))
            pairs.append(("dir", d))
    cols = rules.get("columns")
    if isinstance(cols, list):
        cols = ",".join(str(c) for c in cols)
    if cols:
        pairs.append(("cols", str(cols)))
    nf = rules.get("nested_filter")
    if nf:
        if isinstance(nf, (dict, list)):
            pairs.append(("nested_filter", json.dumps(nf, ensure_ascii=False)))
        elif isinstance(nf, str) and nf.strip():
            pairs.append(("nested_filter", nf))
    if result_index is None and "result" in rules:
        result_index = _result_index_from_rules(rules)
    if result_index is not None:
        try:
            ri = max(0, int(result_index))
        except (TypeError, ValueError):
            ri = None
        # 单结果集且无 result 字段的规则不带 result，保持既有 URL 形态；
        # 多结果集（含 result=0）或显式索引 >0 时保留关联。
        if ri is not None and (ri > 0 or "result" in rules):
            pairs.append(("result", str(ri)))
    freeze_raw = rules.get("freeze_cols", rules.get("freeze"))
    if freeze_raw is not None and freeze_raw != "":
        try:
            fz = int(freeze_raw)
            if fz >= 0:
                pairs.append(("freeze", str(fz)))
        except (TypeError, ValueError):
            pass
    if flash:
        pairs.append(("flash", flash))
    return "/report?" + urllib.parse.urlencode(pairs)


_JSON_HEADERS = {"Content-Type": "application/json; charset=utf-8"}


def _preset_json(payload: dict, status: int = 200) -> tuple:
    # MySQL 行含 datetime（created_at/updated_at），统一转字符串避免 JSON 500
    return status, json.dumps(payload, ensure_ascii=False, default=str), dict(_JSON_HEADERS)


def _report_result_names(conn, report_id: int) -> list:
    report = db.get_report(conn, report_id) if report_id else None
    if not report:
        return []
    return parse_result_names((report.get("result_names") or "").strip())


def _handle_apply_preset(conn, report_id: int, preset_id: int,
                         page_size: int = None) -> tuple[int, str, dict]:
    """应用预设：302 到「预设规则整体替换当前规则」的报表 URL。

    这是唯一会改变报表视图/规则的动作；保存/改名/删除均只写预设表。
    """
    report = db.get_report(conn, report_id) if report_id and report_id > 0 else None
    if not report:
        return 302, ("/report?flash=" + urllib.parse.quote(
            "错误: 报表不存在")), {}
    preset = db.get_report_preset(conn, preset_id) if preset_id else None
    if not preset or int(preset.get("report_id") or 0) != int(report_id):
        return 302, _report_url_with_rules(
            report_id, {}, page_size=page_size,
            flash="错误: 预设不存在或不属于当前报表"), {}
    try:
        rules = json.loads(preset.get("rules_json") or "{}")
    except (json.JSONDecodeError, TypeError, ValueError):
        rules = None
    if not isinstance(rules, dict):
        return 302, _report_url_with_rules(
            report_id, {}, page_size=page_size,
            flash="错误: 该预设的规则 JSON 已损坏，无法应用"), {}
    result_index = _result_index_from_rules(
        rules, fallback=preset.get("result_index"))
    return 302, _report_url_with_rules(
        report_id, rules, result_index=result_index,
        page=1, page_size=page_size,
        flash=f"已应用预设：{preset.get('name') or ''}"), {}


def _save_preset_record(conn, form_data: dict):
    """保存预设记录（仅写 report_presets）；返回 (preset_dict, error)。"""
    report_id = _form_int(form_data, "id")
    if not report_id or report_id <= 0:
        return None, "报表不存在"
    rules = _rules_dict_from_form(form_data)
    if rules is None:
        return None, "规则 JSON 格式无效"
    name = (_qs_val(form_data, "preset_name", "") or "").strip()
    result_index = _result_index_from_rules(
        rules, fallback=_form_int(form_data, "result", 0) or 0)
    rules_json = json.dumps(rules, ensure_ascii=False)
    try:
        preset_id = db.add_report_preset(
            conn, report_id, name, rules_json,
            result_index=result_index or 0)
    except ValueError as e:
        return None, str(e)
    except Exception as e:  # noqa: BLE001
        logging.exception("保存报表 %d 预设失败: %s", report_id, e)
        return None, "保存预设失败，请稍后重试"
    return {
        "id": preset_id,
        "name": name,
        "rules_json": rules_json,
        "result_index": result_index or 0,
    }, None


def _handle_save_preset_json(conn, form_data: dict) -> tuple:
    """异步保存预设：只创建预设记录并返回新行 HTML，不跳转/不改规则。"""
    report_id = _form_int(form_data, "id")
    preset, err = _save_preset_record(conn, form_data)
    if err:
        return _preset_json({"ok": False, "error": err})
    result_names = _report_result_names(conn, report_id)
    result_label = _qs_val(form_data, "result_label", None)
    num_results = 2 if (result_label or result_names) else 1
    item_html = build_report_preset_item_html(
        preset, report_id, result_names=result_names,
        num_results=num_results,
        page_size=_form_int(form_data, "page_size"),
        result_label=result_label)
    return _preset_json({
        "ok": True,
        "message": f"已保存预设：{preset['name']}",
        "preset": preset,
        "item_html": item_html,
    })


def _handle_rename_preset_json(conn, form_data: dict) -> tuple:
    """异步修改预设别名：只更新 name 并返回更新后的行 HTML，不跳转。"""
    report_id = _form_int(form_data, "id")
    preset_id = _form_int(form_data, "preset_id")
    if not report_id or report_id <= 0:
        return _preset_json({"ok": False, "error": "报表不存在"})
    preset = db.get_report_preset(conn, preset_id) if preset_id else None
    if not preset or int(preset.get("report_id") or 0) != int(report_id):
        return _preset_json(
            {"ok": False, "error": "预设不存在或不属于当前报表"})
    new_name = (_qs_val(form_data, "preset_name", "") or "").strip()
    try:
        ok = db.rename_report_preset(conn, preset_id, new_name)
    except ValueError as e:
        return _preset_json({"ok": False, "error": str(e)})
    except Exception as e:  # noqa: BLE001
        logging.exception("修改预设 %s 别名失败: %s", preset_id, e)
        return _preset_json(
            {"ok": False, "error": "修改预设别名失败，请稍后重试"})
    if not ok:
        return _preset_json({"ok": False, "error": "预设不存在"})
    updated = db.get_report_preset(conn, preset_id) or dict(
        preset, name=new_name)
    result_names = _report_result_names(conn, report_id)
    num_results = 2 if (result_names
                        or int(updated.get("result_index") or 0) > 0) else 1
    item_html = build_report_preset_item_html(
        updated, report_id, result_names=result_names,
        num_results=num_results,
        page_size=_form_int(form_data, "page_size"))
    return _preset_json({
        "ok": True,
        "message": f"已修改预设别名：{new_name}",
        "preset": updated,
        "item_html": item_html,
    })


def _handle_delete_selected_presets_json(conn, form_data: dict) -> tuple:
    """异步批量删除预设：只删除当前报表勾选的预设，不跳转/不刷新。"""
    report_id = _form_int(form_data, "id")
    if not report_id or report_id <= 0:
        return _preset_json({"ok": False, "error": "报表不存在"})
    ids = []
    for raw in (form_data.get("preset_ids") or []):
        try:
            v = int(raw)
        except (TypeError, ValueError):
            continue
        if v > 0 and v not in ids:
            ids.append(v)
    if not ids:
        return _preset_json({"ok": False, "error": "请先选择要删除的预设"})
    owned = [p["id"] for p in db.list_report_presets(conn, report_id)
             if p.get("id") in ids]
    if not owned:
        return _preset_json(
            {"ok": False, "error": "所选预设不存在或不属于当前报表"})
    try:
        count = db.delete_report_presets_by_ids(conn, report_id, owned)
    except Exception as e:  # noqa: BLE001
        logging.exception("批量删除报表 %d 预设失败: %s", report_id, e)
        return _preset_json(
            {"ok": False, "error": "批量删除预设失败，请稍后重试"})
    if not count:
        return _preset_json({"ok": False, "error": "预设不存在"})
    return _preset_json({
        "ok": True,
        "message": f"已删除 {count} 个预设",
        "deleted": owned,
    })


def _handle_delete_preset_json(conn, form_data: dict) -> tuple:
    """异步删除预设：只删除记录，不跳转/不弹 URL flash。"""
    report_id = _form_int(form_data, "id")
    preset_id = _form_int(form_data, "preset_id")
    if not report_id or report_id <= 0:
        return _preset_json({"ok": False, "error": "报表不存在"})
    preset = db.get_report_preset(conn, preset_id) if preset_id else None
    if not preset or int(preset.get("report_id") or 0) != int(report_id):
        return _preset_json(
            {"ok": False, "error": "预设不存在或不属于当前报表"})
    name = preset.get("name") or ""
    try:
        ok = db.delete_report_preset(conn, preset_id)
    except Exception as e:  # noqa: BLE001
        logging.exception("删除预设 %s 失败: %s", preset_id, e)
        return _preset_json(
            {"ok": False, "error": "删除预设失败，请稍后重试"})
    if not ok:
        return _preset_json({"ok": False, "error": "预设不存在"})
    return _preset_json({
        "ok": True,
        "message": f"已删除预设：{name}",
        "id": preset_id,
    })


_OP_SYMBOLS = {"gt": ">", "lt": "<", "gte": "≥", "lte": "≤"}


def _filter_warning_flash(filters, existing_flash: str = "") -> str:
    """检测非法数值筛选并生成提示 flash（spec ux-optimization 批次1#3）。

    filter_rows 对 gt/lt/gte/lte 遇非数值条件静默跳过，用户看到的是
    「被悄悄忽略」的结果；本函数把被忽略的条件显式回传给页面。
    仅 Web 报表页调用；API / 导出路径行为不变。
    """
    bad = invalid_numeric_filters(filters)
    if not bad:
        return existing_flash
    items = "；".join(
        f"{col} {_OP_SYMBOLS.get(op, op)} {val}"
        for col, op, val in bad)
    warn = f"错误: 筛选条件 {items} 的值不是有效数字，已忽略对应条件"
    if existing_flash:
        return f"{warn}；{existing_flash}"
    return warn


def handle_request(conn, method: str, path: str, query: str,
                   form_body: str = None,
                   pool_override: Optional[dict] = None) -> tuple[int, str, dict]:
    """
    报表页面请求入口。
    解析多字段排序/刷新缓存等参数。
    支持 POST 预览模式（/report/preview），不保存配置，临时查看。
    """
    norm_path = path.rstrip("/") if path and path != "/" else path
    # 规则预设的异步写接口：只改预设表并返回 JSON，不跳转/不改当前规则
    if method == "POST" and norm_path in (
            "/report/preset/save", "/report/preset/rename",
            "/report/preset/delete", "/report/preset/delete-batch"):
        form_data = urllib.parse.parse_qs(form_body or "", keep_blank_values=True)
        if norm_path.endswith("/save"):
            return _handle_save_preset_json(conn, form_data)
        if norm_path.endswith("/rename"):
            return _handle_rename_preset_json(conn, form_data)
        if norm_path.endswith("/delete-batch"):
            return _handle_delete_selected_presets_json(conn, form_data)
        return _handle_delete_preset_json(conn, form_data)

    # 预览模式：不保存配置，临时以表单中的 SQL 在新窗口中查看。
    # 支持无 id（新建/复制表单预览）：POST sql_query + pool_id 构造临时报表配置，
    # allow_write 取表单值（checkbox+hidden 提交顺序为 0,1，取最后一个，与
    # parse_form_urlencoded 的重复键语义一致）。
    if path == "/report/preview" and method == "POST":
        form_data = urllib.parse.parse_qs(form_body or "", keep_blank_values=True)

        def _last(key, default=None):
            return (form_data.get(key) or [default])[-1]

        sql_override = _last("sql_query", "") or ""
        preview_result = parse_result_index(form_data)
        preview_names = _last("result_names")
        try:
            preview_id = int(_last("id", "") or "")
        except (ValueError, TypeError):
            preview_id = None
        if preview_id is not None and preview_id > 0:
            # 有 id 预览：报表配置取自库中；若表单提交了 allow_write（编辑表单
            # 开关 + hidden 保底），以表单值为准——表单开关状态与预览执行联动
            report_cfg = db.get_report(conn, preview_id)
            if report_cfg is not None and "allow_write" in form_data:
                report_cfg = dict(report_cfg)
                report_cfg["allow_write"] = int(_last("allow_write", "0") or "0")
            try:
                preview_nested = parse_nested_filter(form_data)
            except ValueError:
                preview_nested = None
            preview_freeze = None
            raw_freeze = _last("freeze", None)
            if raw_freeze is not None and str(raw_freeze) != "":
                try:
                    preview_freeze = max(0, int(raw_freeze))
                except (TypeError, ValueError):
                    preview_freeze = None
            return 200, render_report_page(conn, preview_id, sql_override=sql_override,
                                             report_override=report_cfg,
                                             active_index=preview_result,
                                             result_names_override=preview_names or None,
                                             nested_filter=preview_nested,
                                             freeze=preview_freeze), {}
        # 无 id：新建预览（缺少 pool_id 或 SQL 时回退报表选择页，兼容历史行为）
        pool_id_raw = _last("pool_id", "") or ""
        if not pool_id_raw or not sql_override:
            return 200, render_report_selector(conn), {}
        try:
            pool_id = int(pool_id_raw)
        except (ValueError, TypeError):
            return 200, render_report_selector(conn), {}
        preview_report = {
            "id": 0,
            "name": "新建报表预览",
            "pool_id": pool_id,
            "sql_query": sql_override,
            "default_page_size": app_config.safe_int(_last("default_page_size", "20"), 20),
            "category_id": None,
            "memo": None,
            "result_names": preview_names or "",
            "prefer_cache": 0,
            "cache_ttl_hours": 0,
            "allow_write": int(_last("allow_write", "0") or "0"),
        }
        try:
            preview_nested = parse_nested_filter(form_data)
        except ValueError:
            preview_nested = None
        preview_freeze = None
        raw_freeze = _last("freeze", None)
        if raw_freeze is not None and str(raw_freeze) != "":
            try:
                preview_freeze = max(0, int(raw_freeze))
            except (TypeError, ValueError):
                preview_freeze = None
        return 200, render_report_page(conn, 0, sql_override=sql_override,
                                         report_override=preview_report,
                                         active_index=preview_result,
                                         result_names_override=preview_names or None,
                                         nested_filter=preview_nested,
                                         freeze=preview_freeze), {}

    qs = urllib.parse.parse_qs(query, keep_blank_values=True)

    # PH-08 破坏性操作 POST 化：「重建缓存」经 POST 表单触发，GET 不再产生副作用
    if method == "POST" and path == "/report":
        form_data = urllib.parse.parse_qs(form_body or "", keep_blank_values=True)
        action = _qs_val(form_data, "action")
        if action == "refresh_cache":
            return _handle_refresh_cache(conn, form_data)
        if action == "save_preset":
            return _handle_save_preset_json(conn, form_data)
        if action == "rename_preset":
            return _handle_rename_preset_json(conn, form_data)
        if action == "delete_preset":
            return _handle_delete_preset_json(conn, form_data)
        if action == "apply_preset":
            return _handle_apply_preset(
                conn, _form_int(form_data, "id") or 0,
                _form_int(form_data, "preset_id") or 0,
                page_size=_form_int(form_data, "page_size"))

    if "id" not in qs or not qs["id"][0]:
        return 200, render_report_selector(conn), {}


    try:
        report_id = int(qs["id"][0])
    except (ValueError, IndexError):
        return 200, render_report_selector(conn), {}

    # 应用规则预设：302 到以预设规则整体替换当前规则的报表 URL
    if qs.get("apply_preset") and qs["apply_preset"][0]:
        try:
            preset_id = int(qs["apply_preset"][0])
        except (TypeError, ValueError):
            preset_id = 0
        ps = None
        if qs.get("page_size") and qs["page_size"][0]:
            parsed_ps = app_config.safe_int(qs["page_size"][0], None)
            if parsed_ps is not None:
                ps = _clamp_ui_page_size(parsed_ps)
        return _handle_apply_preset(conn, report_id, preset_id, page_size=ps)

    page = 1
    if "page" in qs and qs["page"][0]:
        page = max(1, app_config.safe_int(qs["page"][0], 1))

    page_size = None
    if "page_size" in qs and qs["page_size"][0]:
        parsed_page_size = app_config.safe_int(qs["page_size"][0], None)
        if parsed_page_size is not None:
            page_size = _clamp_ui_page_size(parsed_page_size)

    # 多字段排序
    sorts = parse_sorts(qs)
    # 多字段筛选
    filters = _parse_filters(qs)

    # 嵌套筛选（FR-005/FR-007）：解析并校验，非法则忽略并提示，不阻断渲染
    flash_msg = _filter_warning_flash(filters, _qs_val(qs, "flash"))
    nested_filter = None
    try:
        nested_filter = parse_nested_filter(qs)
    except ValueError as ve:
        try:
            _err = json.loads(ve.args[0])
            _msg = _err.get("errors", [{}])[0].get("message", "嵌套筛选格式有误")
        except Exception:
            _msg = "嵌套筛选格式有误"
        flash_msg = (flash_msg + "；" if flash_msg else "") + "嵌套筛选格式有误，已忽略：" + _msg
        nested_filter = None

    # 自定义列顺序/可见性（原始参数字符串，推迟到 render_report_page 中解析）
    cols_raw = _qs_val(qs, "cols")

    # 多结果集索引
    active_index = parse_result_index(qs)

    # 冻结列：显式 freeze=0 也要保留（可覆盖配置默认）
    freeze_val = None
    raw_freeze = _qs_val(qs, "freeze")
    if raw_freeze is not None and raw_freeze != "":
        try:
            freeze_val = max(0, int(raw_freeze))
        except (TypeError, ValueError):
            freeze_val = None

    html = render_report_page(conn, report_id, page, page_size, pool_override,
                              sorts, filters, False, cols_raw,
                              active_index=active_index, flash=flash_msg,
                              nested_filter=nested_filter, freeze=freeze_val)
    return 200, html, {}
