r"""
result_transform.py — 结果集变换模块（纯函数，无 IO）

职责：
- 对已取回的结果集（rows + columns）执行内存变换：筛选、排序、列选择、列索引映射
- 报表页面（report.py）、导出（export.py）、API（api_handler.py）三处调用方共用
- 不感知数据来源（MySQL / Redis / 静态文件），不负责分页语义（调用方协议）

领域约定（三处调用方一致，勿单边修改）：
- 筛选操作符：contains / eq / neq / gt / lt / gte / lte / isempty / notempty
- 筛选值匹配表达式（全系统统一语法，parse_filter_expr）：`*` 通配符（任意位置/多次，非正则）、
  英文逗号多值（段 strip、空段忽略，多值之间 OR）、`\*` / `\,` / `\\` 转义；
  仅 contains / eq / neq 生效（contains 不敏感，eq/neq 敏感），无通配符输入保持既有语义
- 排序：稳定排序；数值（含数值字符串）按数值大小比较，非数值按字符串比较且
  恒排在全部数值之后（同向）；None 值始终在最后，不受升降序影响
- 列选择：仅保留存在且不重复的列（保序）；空请求或全部无效时回退全部列
- 总页数：page_size 或 total 非正时返回 1（防除零），否则向上取整
"""

import ast
import math
import re
import datetime
import calendar
from decimal import Decimal

# ---------------------------------------------------------------------------


def calc_total_pages(total: int, page_size: int) -> int:
    """计算总页数。

    边界保护（与既有调用方行为一致）：
    - page_size <= 0 或 total <= 0 → 返回 1（防止除零）
    - 其余 → math.ceil(total / page_size) 向上取整
    """
    if page_size <= 0 or total <= 0:
        return 1
    return math.ceil(total / page_size)


def _try_float(val):
    """尝试将值转为 float，失败或非有限值（NaN/Inf）返回 None。

    NaN 参与数值比较恒为 False 会产生「静默清空结果集」的错误答案，
    Inf 无业务意义；统一按不可比较处理（独立找茬中危项 #3）。
    """
    if val is None:
        return None
    # 已是 int/float 的值走快速路径，避免每次都构造一次 ValueError 再捕获。
    # bool 不在此特判之列：既有代码对 bool 无特殊处理（float(True)==1.0），
    # 快速路径不得改变这一既有行为。
    if isinstance(val, (int, float)):
        return val if math.isfinite(val) else None
    try:
        num = float(val)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(num):
        return None
    return num


def parse_filter_expr(raw) -> list[list[tuple]]:
    """解析筛选值表达式 → 多值段列表（多值之间 OR 语义，全系统统一语法）。

    语法（报表页 / 导出 / API / 审计页一致）：
    - `*` 通配符：任意位置、可多次，匹配任意内容（非正则，仅 `*` 为元字符）
    - 英文逗号：拆分多个值（段级 strip 前后空格，空段忽略）；多值任一命中即匹配
    - 转义：`\\*` 字面星号、`\\,` 字面逗号（不拆分为多值）、`\\\\` 字面反斜杠
    - 无裸逗号时按单值处理（不 strip，保持既有行为）

    返回段列表，每段为 token 列表：[("lit", ch), ...] 与 [("wild",), ...] 的混合；
    全空多值（如 " , "）返回空列表，调用方应视为条件忽略。
    """
    if not isinstance(raw, str):
        raw = str(raw)
    segments = []
    parts = _split_filter_value(raw)
    for seg in parts:
        tokens = []
        i = 0
        n = len(seg)
        while i < n:
            ch = seg[i]
            if ch == "\\":
                if i + 1 < n and seg[i + 1] in ("*", ",", "\\"):
                    tokens.append(("lit", seg[i + 1]))
                    i += 2
                    continue
                tokens.append(("lit", "\\"))
                i += 1
                continue
            if ch == "*":
                tokens.append(("wild",))
                i += 1
                continue
            tokens.append(("lit", ch))
            i += 1
        segments.append(tokens)
    return segments


def _split_filter_value(raw: str) -> list[str]:
    """按裸英文逗号拆分段（`\\,` 为字面逗号不拆分）。

    转义判定：逗号前连续反斜杠为奇数 → 该逗号被转义（字面）；
    偶数 → 裸逗号（分隔符）。如 `a\\\\,b` = 字面反斜杠 + 分隔 → 两段，
    `a\\,b` = 字面反斜杠 + 字面逗号 → 单段。

    含裸逗号时逐段 strip 且空段忽略；不含裸逗号时返回原串单段（不 strip）。
    """
    has_comma = False
    parts = []
    cur = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\\":
            if i + 1 < n and raw[i + 1] == "\\":
                cur.append("\\")
                cur.append("\\")
                i += 2
                continue
            if i + 1 < n and raw[i + 1] == ",":
                cur.append("\\")
                cur.append(",")
                i += 2
                continue
            cur.append(ch)
            i += 1
            continue
        if ch == ",":
            has_comma = True
            parts.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    parts.append("".join(cur))
    if has_comma:
        parts = [p.strip() for p in parts if p.strip()]
    return parts


def _segment_regex(tokens: list[tuple]) -> str:
    """段 token 列表 → 正则模式（`*` → `.*`，字面量 re.escape）。"""
    parts = []
    for tok in tokens:
        if tok[0] == "wild":
            parts.append(".*")
        else:
            parts.append(re.escape(tok[1]))
    return "".join(parts)


def _compile_segments(segments: list[list[tuple]], ignorecase: bool) -> list:
    """多值段 → 编译后的正则列表（contains 不敏感，eq/neq 敏感）。"""
    flags = re.IGNORECASE if ignorecase else 0
    return [re.compile(_segment_regex(seg), flags) for seg in segments]


def _compile_alternation(segments: list[list[tuple]], ignorecase: bool):
    """把多值段合并为**单条** alternation 正则，返回其 search/fullmatch 方法。

    为什么合并：每单元格逐个 `any(rx.search(...))` 会为每个值付一次正则调用 +
    generator 开销；合并后只付一次。实测 100k 行：单值 2.54×、三值 3.59×。

    ⚠️ 等价性前提：`_segment_regex` 只产出 `re.escape(字面量)` 与 `.*`，结构上
    不含裸 `|`，故 `(?:s1)|(?:s2)` 与「逐个 any」结果严格一致（不要改用
    `lower() in`——Unicode 折叠语义有差异）。
    """
    flags = re.IGNORECASE if ignorecase else 0
    pattern = "|".join("(?:%s)" % _segment_regex(seg) for seg in segments)
    rx = re.compile(pattern, flags)
    return rx.search, rx.fullmatch


def _cell_str(val) -> str:
    """行值字符串化（None → 空串，保持既有 contains/eq/neq 语义）。"""
    return str(val) if val is not None else ""


def filter_rows(rows: list[tuple], columns: list[str],
                filters=None) -> list[tuple]:
    """
    在内存中按多字段筛选（AND 逻辑），支持多种操作符。

    filters: list[(col, op, val), ...]
    操作符说明：
      contains  — 不区分大小写的 LIKE '%val%'
      notcontains — contains 的取反：不区分大小写的 NOT LIKE '%val%'
      eq        — 字符串精确相等
      neq       — 字符串不相等
      gt / lt / gte / lte — 数值比较（尝试转 float，或 ISO 日期比较）
      isempty   — IS NULL OR = ''
      notempty  — IS NOT NULL AND != ''

    注：单一条件匹配逻辑抽取至 _apply_single_filter，供嵌套筛选（filter_rows_nested）
    复用，保证两套入口语义一致（复用优先，FR-014）。

    性能实测（C-1c，曾尝试单趟化后回退）：把 M 个条件编译成行判定函数、
    一趟遍历同时应用，10 万行实测**慢 41%~72%**——每个单元格多一层闭包
    函数调用的开销，压过了省下的遍历（M 个条件链式过滤时中间列表逐级缩小，
    总访问量本就不高）。故保留链式实现。
    """
    if not filters:
        return rows
    result = list(rows)
    for col_name, op, q in filters:
        result = _apply_single_filter(result, columns, col_name, op, q)
    return result


def sort_rows(rows: list[tuple], columns: list[str],
              sorts=None) -> list[tuple]:
    """
    在内存中按多字段排序。

    sorts: list[(col, dir), ...]  按优先级从高到低
    使用稳定排序，从最低优先级到最高优先级依次排序。
    调用方应保证 sorts 中无重复列名。
    排序分区见 _ordered_by_column：数值（含数值字符串）按数值序且恒在
    文本之前，文本按字符串序；None 值始终排在最后，不受升降序影响。

    性能（C-1c）：改前每个排序键要遍历 4 趟（None 分离 2 趟 + 分区 1 趟 +
    结果拼接 1 趟）。现把 None 分离并入 _ordered_by_column 的一次遍历，
    每个排序键只剩 1 趟分区遍历。稳定性与多字段优先级不变：仍从低优先级到
    高优先级依次应用，Python 排序稳定故等价。
    """
    if not sorts:
        return rows
    result = list(rows)
    # 从低优先级到高优先级应用（稳定排序保证优先级）
    for col_name, dir_ in reversed(sorts):
        if col_name not in columns:
            continue
        result = _ordered_by_column(result, columns.index(col_name),
                                    dir_.lower() == "desc")
    return result


def _ordered_by_column(part: list[tuple], col_idx: int,
                       reverse: bool) -> list[tuple]:
    """单列分区排序，一次遍历完成 None / 数值 / 文本三分区
    （spec ux-optimization 批次1#1；C-1c 起并入 None 分区）。

    数值（int/float/Decimal/数值字符串）与文本分成两组：
    - 数值组恒排在文本组之前（不随方向翻转——"数字优先、文本垫底"）；
    - 组内分别按数值大小 / 字符串字典序，受 reverse 控制。
    None 恒排最后，不受 reverse 影响（C-1c 前由 sort_rows 单独分离，
    那需要额外两趟遍历）。
    """
    none_part = []
    numeric = []
    text = []
    for r in part:
        val = r[col_idx]
        if val is None:
            none_part.append(r)
            continue
        num = _try_float(val)
        if num is not None:
            numeric.append((num, r))
        else:
            text.append((str(val), r))
    numeric.sort(key=lambda pair: pair[0], reverse=reverse)
    text.sort(key=lambda pair: pair[0], reverse=reverse)
    return ([r for _, r in numeric] + [r for _, r in text] + none_part)


# gt / lt / gte / lte — filter_rows 中要求条件值可转 float 的操作符集合
NUMERIC_FILTER_OPS = ("gt", "lt", "gte", "lte")


def invalid_numeric_filters(filters) -> list[tuple]:
    """返回条件值无法转为有限数值/日期/日期时间的数值比较条目 [(col, op, val), ...]。

    NaN/Inf 同样视为无效（float() 可转但比较无意义，独立找茬中危项 #3）。
    filter_rows 对这类条目静默跳过（既有语义保持不变）；本函数供 Web 报表页
    在渲染前检测被忽略的条件并回传提示。API 与导出路径不调用本函数，
    行为保持不变。
    注意：列名有效性不在检测范围（filter_rows 对未知列同样跳过该条件，
    其提示属后续工作）；本函数只保证「值不是有效数字/日期/日期时间」的归因成立。
    """
    bad = []
    for col_name, op, q in (filters or []):
        if op not in NUMERIC_FILTER_OPS:
            continue
        num, temporal = _parse_numeric_or_date(q)
        if num is None and temporal is None:
            bad.append((col_name, op, q))
    return bad


def select_columns(all_columns: list[str], requested=None) -> list[str]:
    """
    从 all_columns 中选择要显示的列（按请求顺序，去重，仅保留存在的列）。

    requested: 列名列表 / 逗号分隔字符串 / None。
    None 或空请求 → 返回全部列。
    全部请求列均无效 → 回退返回全部列。
    """
    if requested is None:
        return list(all_columns)
    if isinstance(requested, str):
        requested = [c.strip() for c in requested.split(",") if c.strip()]
    valid_set = set(all_columns)
    seen = set()
    result = []
    for c in requested:
        c = c.strip()
        if c in valid_set and c not in seen:
            result.append(c)
            seen.add(c)
    return result if result else list(all_columns)


# ---------------------------------------------------------------------------
# 嵌套筛选（NestedFilter）— T-001
# 在现有 filter_rows 的单一条件匹配基础上，支持 and/or 递归条件树，
# 并在 value 字段支持表达式语法（now()/today()/date_add()/...）。
# 全部为纯函数、无 IO、无外部依赖，并复用既有操作符语义（FR-014）。
# ---------------------------------------------------------------------------

_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
# 日期+时间：支持 YYYY-MM-DD HH:MM[:SS[.ffffff]] 与 ISO T 分隔；
# 年月日/时/分/秒允许非零填充（如 2026-1-1、2021-01-01 0:0:0），兼容用户手输。
_DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{1,2})-(\d{1,2})[T ](\d{1,2}):(\d{1,2})"
    r"(?::(\d{1,2}))?(?:\.(\d+))?$"
)


def _coerce_temporal(s):
    """将字符串解析为 datetime.date / datetime.datetime，无法解析返回 None。"""
    if not isinstance(s, str):
        s = str(s)
    s = s.strip()
    if not s:
        return None
    # 纯日期优先（保持既有 date 语义）
    m = _DATE_RE.match(s)
    if m:
        try:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = _DATETIME_RE.match(s)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hour, minute = int(m.group(4)), int(m.group(5))
        second = int(m.group(6)) if m.group(6) is not None else 0
        micro = 0
        if m.group(7):
            # 小数秒右补零到 6 位，超出截断
            micro = int((m.group(7) + "000000")[:6])
        try:
            return datetime.datetime(year, month, day, hour, minute, second, micro)
        except ValueError:
            return None
    # 兜底：fromisoformat 可识别部分变体（如带时区偏移的 ISO 字符串会抛错则忽略）
    try:
        dt = datetime.datetime.fromisoformat(s)
    except Exception:
        return None
    # fromisoformat 对纯日期也返回 datetime（Py3.11+）— 保持纯日期为 date
    if _DATE_RE.match(s):
        return dt.date()
    return dt


def _temporal_cmp(left, right):
    """比较两个 temporal（date/datetime），返回 -1/0/1。

    date 与 datetime 混比时按当日 00:00:00 归一；带时区与不带时区的
    datetime 混比时忽略时区按墙上时间比较（避免 Python 抛 TypeError）。
    """
    if isinstance(left, datetime.date) and not isinstance(left, datetime.datetime):
        left = datetime.datetime(left.year, left.month, left.day)
    if isinstance(right, datetime.date) and not isinstance(right, datetime.datetime):
        right = datetime.datetime(right.year, right.month, right.day)
    left_aware = left.tzinfo is not None and left.utcoffset() is not None
    right_aware = right.tzinfo is not None and right.utcoffset() is not None
    if left_aware != right_aware:
        if left_aware:
            left = left.replace(tzinfo=None)
        else:
            right = right.replace(tzinfo=None)
    return (left > right) - (left < right)


def _parse_numeric_or_date(s):
    """将值解析为 (num, temporal)：可转 float → (float, None)；
    ISO 日期/日期时间 → (None, date|datetime)。两者皆不可解析 → (None, None)。

    temporal 支持：datetime.date、datetime.datetime 对象；YYYY-MM-DD；
    YYYY-MM-DD HH:MM[:SS[.fff]]（空格或 T 分隔，时分秒允许非零填充）。
    """
    if s is None:
        return (None, None)
    if isinstance(s, bool):
        return (None, None)
    # datetime 是 date 的子类，必须先判 datetime
    if isinstance(s, datetime.datetime):
        return (None, s)
    if isinstance(s, datetime.date):
        return (None, s)
    # 数值快速路径：int / float / Decimal 免去 str().strip() + 日期正则 + float()
    # 三连。Decimal 必须在此列——MySQL 的 DECIMAL 列返回 decimal.Decimal，
    # 不加会让每个金额单元格都走最慢的解析路径（性能基线 S3/S4 的主要来源）。
    # 快速路径内仍保留 isfinite 检查：Decimal('Infinity') 转 float 得 inf，
    # 必须与既有 NaN/Inf 语义一致按不可比较处理。
    if isinstance(s, (int, float, Decimal)):
        num = float(s)
        return (num, None) if math.isfinite(num) else (None, None)
    temporal = _coerce_temporal(s)
    if temporal is not None:
        return (None, temporal)
    try:
        num = float(str(s).strip())
    except (ValueError, TypeError):
        return (None, None)
    return (num, None) if math.isfinite(num) else (None, None)


def _apply_single_filter(result, columns, col_name, op, q, value_type="literal"):
    """对 result 应用单一筛选条件（与 filter_rows 既有语义一致），返回新列表。

    q 为字面量/字段名/表达式，具体语义由 value_type 决定：
    - literal（默认）：q 先经 resolve_expression 解析，再按原有语义比较；
    - field：q 为列名，每行取该列值与 col_name 比较；
    - expr：q 为安全表达式，每行求值后与 col_name 比较。
    未知列 / 无法比较的值 → 条件静默跳过（保持 filter_rows 行为）。
    """
    if col_name not in columns:
        return result
    col_idx = columns.index(col_name)
    vt = (value_type or "literal").lower()

    if op in ("contains", "notcontains", "eq", "neq"):
        if vt == "literal":
            segments = parse_filter_expr(q)
            if not segments:
                return result
            search, fullmatch = _compile_alternation(
                segments, ignorecase=(op in ("contains", "notcontains")))
            if op == "contains":
                return [r for r in result if search(_cell_str(r[col_idx]))]
            if op == "notcontains":
                return [r for r in result if not search(_cell_str(r[col_idx]))]
            if op == "eq":
                return [r for r in result if fullmatch(_cell_str(r[col_idx]))]
            return [r for r in result if not fullmatch(_cell_str(r[col_idx]))]

        # field / expr：按行取右值，与左值做字符串比较（contains 不敏感，eq/neq 敏感）
        ignorecase = op in ("contains", "notcontains")
        out = []
        for r in result:
            rhs, _ = _resolve_rhs(q, vt, r, columns)
            if rhs is None:
                # field 引用不存在列时 _resolve_rhs 返回 (None, True)；None 值本身也可能是合法列值，
                # 但 field/expr 解析失败统一跳过，避免把解析失败当成空串匹配。
                if vt == "field" and isinstance(q, str) and q not in columns:
                    continue
                if vt == "expr":
                    continue
                # rhs 是真实 None 列值时，按空串参与字符串比较
                rhs_s = ""
            else:
                rhs_s = _cell_str(rhs)
            left_s = _cell_str(r[col_idx])
            if ignorecase:
                left_cmp, rhs_cmp = left_s.lower(), rhs_s.lower()
            else:
                left_cmp, rhs_cmp = left_s, rhs_s
            if op == "contains":
                ok = rhs_cmp in left_cmp
            elif op == "notcontains":
                ok = rhs_cmp not in left_cmp
            elif op == "eq":
                ok = left_cmp == rhs_cmp
            else:
                ok = left_cmp != rhs_cmp
            if ok:
                out.append(r)
        return out

    if op in ("gt", "lt", "gte", "lte"):
        if vt == "literal":
            q_num, q_date = _parse_numeric_or_date(q)
            if q_num is None and q_date is None:
                return result
            out = []
            for r in result:
                cell = r[col_idx]
                cell_num, cell_date = _parse_numeric_or_date(cell)
                if q_date is not None and cell_date is not None:
                    cmp = _temporal_cmp(cell_date, q_date)
                elif q_num is not None and cell_num is not None:
                    cmp = (cell_num > q_num) - (cell_num < q_num)
                else:
                    continue
                if (op == "gt" and cmp > 0) or (op == "lt" and cmp < 0) \
                   or (op == "gte" and cmp >= 0) or (op == "lte" and cmp <= 0):
                    out.append(r)
            return out

        out = []
        for r in result:
            rhs, _ = _resolve_rhs(q, vt, r, columns)
            if rhs is None and (vt == "expr" or (vt == "field" and isinstance(q, str) and q not in columns)):
                continue
            rhs_num, rhs_date = _parse_numeric_or_date(rhs)
            if rhs_num is None and rhs_date is None:
                continue
            cell = r[col_idx]
            cell_num, cell_date = _parse_numeric_or_date(cell)
            if rhs_date is not None and cell_date is not None:
                cmp = _temporal_cmp(cell_date, rhs_date)
            elif rhs_num is not None and cell_num is not None:
                cmp = (cell_num > rhs_num) - (cell_num < rhs_num)
            else:
                continue
            if (op == "gt" and cmp > 0) or (op == "lt" and cmp < 0) \
               or (op == "gte" and cmp >= 0) or (op == "lte" and cmp <= 0):
                out.append(r)
        return out

    if op == "isempty":
        return [r for r in result
                if r[col_idx] is None or str(r[col_idx]).strip() == ""]
    if op == "notempty":
        return [r for r in result
                if r[col_idx] is not None and str(r[col_idx]).strip() != ""]
    # 未知操作符：静默跳过（与 filter_rows 历史行为一致）
    return result


def resolve_expression(value):
    """解析 value 字段中的表达式语法 → 字面量字符串。不区分大小写（统一转小写）。

    支持：
      now() / today()              → 今日日期 YYYY-MM-DD
      yesterday() / tomorrow()    → 昨/明日期
      date_add(base, n, unit)     → 在 base 上偏移 n 个单位
      date_sub(base, n, unit)     → 在 base 上反向偏移 n 个单位
      date('YYYY-MM-DD')          → 字面日期
    base 可为 now()/today()/yesterday()/tomorrow() 或 'YYYY-MM-DD'。
    unit ∈ day/week/month/year（可带 s 复数）。
    非表达式或无法识别 → 原样返回（不报错），交由后续匹配/校验处理。
    """
    if not isinstance(value, str):
        return value
    s = value.strip().lower()
    if s in ("now()", "today()"):
        return datetime.date.today().isoformat()
    if s == "yesterday()":
        return (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    if s == "tomorrow()":
        return (datetime.date.today() + datetime.timedelta(days=1)).isoformat()

    m = re.match(r"date\(\s*'(\d{4}-\d{2}-\d{2})'\s*\)", s)
    if m:
        return m.group(1)

    # 单位允许单/双引号包裹（前端帮助示例与日期表单统一输出 'day'/'month'/'year'），
    # 也兼容不带引号的写法。
    m = re.match(
        r"date_add\(\s*(.+?)\s*,\s*(-?\d+)\s*,\s*['\"]?([A-Za-z]+)['\"]?\s*\)", s)
    if m:
        base = _parse_date_base(m.group(1))
        if base is None:
            return value
        return _shift_date(base, int(m.group(2)), m.group(3)).isoformat()

    m = re.match(
        r"date_sub\(\s*(.+?)\s*,\s*(-?\d+)\s*,\s*['\"]?([A-Za-z]+)['\"]?\s*\)", s)
    if m:
        base = _parse_date_base(m.group(1))
        if base is None:
            return value
        return _shift_date(base, -int(m.group(2)), m.group(3)).isoformat()

    return value  # 字面量或无法识别，原样返回


def _parse_date_base(base):
    """解析 date_add/date_sub 的 base 参数 → date；无法解析返回 None。"""
    base = base.strip().strip("'\"").strip()
    if base in ("now()", "today()"):
        return datetime.date.today()
    if base == "yesterday()":
        return datetime.date.today() - datetime.timedelta(days=1)
    if base == "tomorrow()":
        return datetime.date.today() + datetime.timedelta(days=1)
    m = re.match(r"date\(\s*['\"](\d{4}-\d{2}-\d{2})['\"]\s*\)", base)
    if m:
        try:
            return datetime.date.fromisoformat(m.group(1))
        except ValueError:
            return None
    try:
        return datetime.date.fromisoformat(base)
    except ValueError:
        return None


def _shift_date(d, n, unit):
    """在日期 d 上偏移 n 个 unit（unit∈day/week/month/year，可带 s）。"""
    unit = unit.rstrip("s")
    if unit == "day":
        return d + datetime.timedelta(days=n)
    if unit == "week":
        return d + datetime.timedelta(weeks=n)
    if unit == "month":
        total = (d.year * 12 + (d.month - 1)) + n
        y, m = divmod(total, 12)
        m += 1
        last = calendar.monthrange(y, m)[1]
        return d.replace(year=y, month=m, day=min(d.day, last))
    if unit == "year":
        y = d.year + n
        last = calendar.monthrange(y, d.month)[1]
        return d.replace(year=y, day=min(d.day, last))
    return d


def filter_rows_nested(rows, columns, nested_filter):
    """按嵌套筛选条件树（and/or 递归）在内存中筛选，返回新列表（不修改入参）。

    nested_filter 结构：
      {"op": "and"|"or", "conditions": [节点, ...]}
      节点可为：分组节点（含 op+conditions）或叶节点 {"col", "op", "value"}。
    空 dict / None / 空 conditions → 视为 no-op，返回原全部行（不污染缓存，FR-006）。
    """
    if nested_filter is None or (isinstance(nested_filter, dict) and not nested_filter):
        return list(rows)
    return _eval_node(list(rows), columns, nested_filter)


def _eval_node(rows, columns, node):
    """递归求值单个条件节点。rows 为本节点作用域内的候选行。"""
    if not isinstance(node, dict):
        return list(rows)
    op = (node.get("op") or "").lower()
    if op in ("and", "or"):
        conditions = node.get("conditions")
        if not isinstance(conditions, list) or not conditions:
            return list(rows)  # 空分组：no-op
        if op == "and":
            result = list(rows)
            for c in conditions:
                result = _eval_node(result, columns, c)
            return result
        # or：对原始候选行分别求值后取并集（按对象身份去重）
        seen = set()
        out = []
        for c in conditions:
            for r in _eval_node(list(rows), columns, c):
                if id(r) not in seen:
                    seen.add(id(r))
                    out.append(r)
        return out
    # 叶节点：具体筛选条件
    col = node.get("col")
    cop = node.get("op")
    val = node.get("value")
    value_type = (node.get("value_type") or "literal")
    if col is None or cop is None:
        return list(rows)
    if str(value_type).lower() == "literal":
        resolved = resolve_expression(val) if isinstance(val, str) else val
        return _apply_single_filter(list(rows), columns, col, cop, resolved, value_type="literal")
    return _apply_single_filter(list(rows), columns, col, cop, val, value_type=str(value_type).lower())


# 嵌套筛选支持的叶节点操作符集合
_NESTED_LEAF_OPS = ("contains", "notcontains", "eq", "neq",
                    "gt", "lt", "gte", "lte", "isempty", "notempty")
_NF_VALUE_TYPES = ("literal", "field", "expr")

# 安全表达式白名单（用于 value_type=expr）
_EXPR_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.FloorDiv)
_EXPR_ALLOWED_UNARYOPS = (ast.UAdd, ast.USub)


def _eval_safe_expr(expr, row, columns):
    """安全求值嵌套筛选表达式（value_type=expr）。

    仅允许：列名（Name）、数字常量、+ - * / % //、括号、一元正负。
    列名解析为当前行对应列的值；不可解析/非法语法/除零返回 None。
    """
    if not isinstance(expr, str):
        return None
    expr = expr.strip()
    if not expr:
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except Exception:
        return None

    col_index = {c: i for i, c in enumerate(columns)}

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                return None
            return node.value
        if isinstance(node, ast.Num):  # Py<3.8 兼容（仓库实际 3.x）
            if isinstance(node.n, bool) or not isinstance(node.n, (int, float)):
                return None
            return node.n
        if isinstance(node, ast.Name):
            if node.id not in col_index:
                return None
            return row[col_index[node.id]]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, _EXPR_ALLOWED_UNARYOPS):
            v = _eval(node.operand)
            if v is None or isinstance(v, bool):
                return None
            try:
                v = float(v)
            except Exception:
                return None
            return +v if isinstance(node.op, ast.UAdd) else -v
        if isinstance(node, ast.BinOp) and isinstance(node.op, _EXPR_ALLOWED_BINOPS):
            lv = _eval(node.left)
            rv = _eval(node.right)
            if lv is None or rv is None or isinstance(lv, bool) or isinstance(rv, bool):
                return None
            try:
                lv = float(lv)
                rv = float(rv)
            except Exception:
                return None
            try:
                if isinstance(node.op, ast.Add):
                    return lv + rv
                if isinstance(node.op, ast.Sub):
                    return lv - rv
                if isinstance(node.op, ast.Mult):
                    return lv * rv
                if isinstance(node.op, ast.Div):
                    return lv / rv
                if isinstance(node.op, ast.Mod):
                    return lv % rv
                if isinstance(node.op, ast.FloorDiv):
                    return lv // rv
            except Exception:
                return None
            return None
        return None

    return _eval(tree)


def _resolve_rhs(value, value_type, row, columns):
    """按 value_type 解析右值。literal 返回 (value, False)；field/expr 返回 (resolved, True)。"""
    vt = (value_type or "literal").lower()
    if vt == "field":
        if not isinstance(value, str) or value not in columns:
            return (None, True)
        return (row[columns.index(value)], True)
    if vt == "expr":
        return (_eval_safe_expr(value, row, columns), True)
    return (value, False)


def _validate_expr(expr, available_columns=None):
    """校验 expr 是否为安全表达式；返回错误字符串或 None。"""
    if not isinstance(expr, str) or not expr.strip():
        return "表达式不能为空"
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except Exception:
        return "语法错误"
    allowed_bin = _EXPR_ALLOWED_BINOPS
    allowed_unary = _EXPR_ALLOWED_UNARYOPS
    for node in ast.walk(tree):
        if isinstance(node, (ast.Expression, ast.Load, ast.BinOp, ast.UnaryOp,
                             ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod,
                             ast.FloorDiv, ast.UAdd, ast.USub, ast.Constant, ast.Num, ast.Name)):
            if isinstance(node, ast.BinOp) and not isinstance(node.op, allowed_bin):
                return "包含不支持的运算符"
            if isinstance(node, ast.UnaryOp) and not isinstance(node.op, allowed_unary):
                return "包含不支持的一元运算符"
            if isinstance(node, ast.Constant) and (isinstance(node.value, bool) or not isinstance(node.value, (int, float))):
                return "只允许数字常量"
            if isinstance(node, ast.Num) and (isinstance(node.n, bool) or not isinstance(node.n, (int, float))):
                return "只允许数字常量"
            if isinstance(node, ast.Name):
                if available_columns is not None and node.id not in available_columns:
                    return f"引用了不存在的列：{node.id}"
            continue
        return "包含不支持的语法"
    # 简单检查：至少有内容
    return None


def validate_nested_filter(nested_filter, available_columns=None):
    """校验嵌套筛选 JSON 结构，返回 {'valid': bool, 'errors': [...]}。

    errors 每项：{'path', 'message', 'suggestion'}——指明问题条件位置、原因，
    并基于实际输入给出修正建议（FR-012，假设用户无编程基础）。
    available_columns：可选列名白名单；提供时检测非法列名并给出可用列名建议。
    """
    errors = []

    def walk(node, path):
        if not isinstance(node, dict):
            errors.append({
                "path": path,
                "message": "条件节点必须是对象（{...}）",
                "suggestion": "请检查该条件是否为合法 JSON 对象，例如 {\"col\":\"姓名\",\"op\":\"contains\",\"value\":\"张\"}",
            })
            return
        op = node.get("op")
        if op in ("and", "or"):
            conds = node.get("conditions")
            if not isinstance(conds, list) or not conds:
                errors.append({
                    "path": path + ".conditions",
                    "message": f"\"{op}\" 分组必须包含非空的 conditions 数组",
                    "suggestion": f"请在 \"{op}\" 下至少添加一个条件，例如 \"conditions\": [{{\"col\":\"姓名\",\"op\":\"contains\",\"value\":\"张\"}}]",
                })
                return
            for i, c in enumerate(conds):
                walk(c, f"{path}.conditions[{i}]")
            return
        # 叶节点
        col = node.get("col")
        if col is None or (isinstance(col, str) and col.strip() == ""):
            errors.append({
                "path": path,
                "message": "筛选条件缺少必填字段 col（列名）",
                "suggestion": "请添加 \"col\": \"列名\"；" + (
                    "可用列名：" + ", ".join(available_columns) if available_columns
                    else "列名即报表中的字段名，如「姓名」「年龄」"),
            })
        elif available_columns is not None and col not in available_columns:
            errors.append({
                "path": path + ".col",
                "message": f"列名不存在：{col}",
                "suggestion": "请使用报表中真实存在的列名；可用列名：" + ", ".join(available_columns),
            })
        cop = node.get("op")
        if cop is None or (isinstance(cop, str) and cop.strip() == ""):
            errors.append({
                "path": path,
                "message": "筛选条件缺少必填字段 op（操作符）",
                "suggestion": "请添加 \"op\": \"contains\"；支持的操作符：" + ", ".join(_NESTED_LEAF_OPS),
            })
        elif cop not in _NESTED_LEAF_OPS:
            errors.append({
                "path": path + ".op",
                "message": f"不支持的操作符：{cop}",
                "suggestion": "请使用支持的操作符：" + ", ".join(_NESTED_LEAF_OPS),
            })
        else:
            # 校验 value（isempty/notempty 无需 value）
            if cop not in ("isempty", "notempty"):
                val = node.get("value")
                vtype = str(node.get("value_type") or "literal").lower()
                if vtype not in _NF_VALUE_TYPES:
                    errors.append({
                        "path": path + ".value_type",
                        "message": f"不支持的 value_type：{node.get('value_type')}",
                        "suggestion": "请使用 value_type：literal / field / expr（不填默认 literal）",
                    })
                elif val is None or (isinstance(val, str) and val.strip() == ""):
                    errors.append({
                        "path": path + ".value",
                        "message": "筛选条件缺少必填字段 value（值）",
                        "suggestion": (
                            f"请为操作符 {cop} 提供 value；field 类型填列名，expr 类型填表达式如 B*2，literal 填固定值。"
                        ),
                    })
                elif vtype == "field":
                    if not isinstance(val, str) or (available_columns is not None and val not in available_columns):
                        errors.append({
                            "path": path + ".value",
                            "message": f"字段比较引用的列不存在：{val}",
                            "suggestion": "请使用报表中真实存在的列名；" + (
                                "可用列名：" + ", ".join(available_columns) if available_columns
                                else "列名即报表中的字段名"),
                        })
                elif vtype == "expr":
                    expr_err = _validate_expr(val, available_columns)
                    if expr_err:
                        errors.append({
                            "path": path + ".value",
                            "message": f"表达式无效：{expr_err}",
                            "suggestion": "请使用安全表达式，如 B*2、单价*数量，仅允许列名、数字、+ - * / % // ( )",
                        })
                else:
                    resolved = resolve_expression(val) if isinstance(val, str) else val
                    if cop in ("gt", "lt", "gte", "lte") \
                            and _parse_numeric_or_date(resolved) == (None, None):
                        errors.append({
                            "path": path + ".value",
                            "message": f"数值/日期操作符 {cop} 的值无法解析为数字、日期或日期时间：{val}",
                            "suggestion": "请改为数字（如 30）、日期（如 2026-02-01）、日期时间（如 2026-02-01 12:00:00）或日期表达式（如 date_add(now(),7,day) / date('2026-02-01')）",
                        })
                # contains/eq/neq 接受任意字符串值，无需数值校验

    walk(nested_filter, "$")
    return {"valid": len(errors) == 0, "errors": errors}


def column_indices(display_cols: list[str], all_columns: list[str]) -> list[int]:
    """将显示列列表映射为在 all_columns 中的索引列表（调用方保证列存在）。"""
    index_map = {name: idx for idx, name in enumerate(all_columns)}
    return [index_map[c] for c in display_cols]


def transform_rows(all_rows, columns, filters, sorts, nested_filter):
    """筛选 → 嵌套筛选 → 排序（报表页 / 导出 / API 共用的单一实现）。

    语义与 report._transform_rows 逐字一致：
      * ``filters`` 为 None/空 → 恒等（filter_rows 内部处理）；
      * ``nested_filter`` 为假值 → 跳过嵌套筛选（FR-013：与普通 filters 并存）；
      * ``sorts`` 为 None/空 → 恒等（sort_rows 对空 sorts 直接返回原列表）。
    纯函数，不含分页/截断逻辑（分页不属变换层）。
    """
    filtered = filter_rows(all_rows, columns, filters or [])
    if nested_filter:
        filtered = filter_rows_nested(filtered, columns, nested_filter)
    return sort_rows(filtered, columns, sorts or [])
