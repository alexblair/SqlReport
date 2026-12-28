"""filter_help.py — 筛选语法帮助内容与渲染（全系统单一来源）

所有筛选语法的用户可见文案集中在本模块，报表页与审计页共用：

- `filter_help_content()`: 结构化内容（分区标题/说明/案例表/要点），测试断言用
- `render_filter_help()`: 渲染 `?` 入口 + 弹窗（默认收起）+ 开关 JS，
  两页各调用一次即得完整片段，零复制

文案为面向非技术用户的语言，语义与 result_transform.parse_filter_expr
实现逐条一致（多值逗号 OR、`*` 通配、`\\*`/`\\,`/`\\\\` 转义、空段忽略、
等于操作符下通配仍生效、多列 AND）。
"""

import html

# 表头首列标签：普通筛选帮助与嵌套筛选帮助共用的单一来源，避免两处硬编码
_HEADER_FILTER_COL = "想筛选"

_FILTER_HELP_SECTIONS = [
    {
        "title": "多值匹配（或）",
        "desc": "用英文逗号分隔多个值，命中任一个就会显示。",
        "examples": [
            ("状态是“完成”或“失败”", "完成,失败", "两种状态都显示"),
            ("只看北京、上海、广州", "北京,上海,广州", "三个城市都显示"),
            ("名字里带“张”或“李”", "张,李", "两姓用户都显示"),
        ],
    },
    {
        "title": "通配符 *",
        "desc": "星号（*）可以代替任意内容，放在前面、中间或后面都可以。",
        "examples": [
            ("姓张的所有用户", "张*", "张飞、张丽…"),
            ("名称里包含“北京”", "*北京*", "含北京两个字的数据"),
            ("以“已发货”结尾", "*已发货", "已发货、已发货并签收…"),
        ],
    },
    {
        "title": "等于操作符",
        "desc": "操作符选“等于”时仍可使用通配符；不输入通配符则按完整内容匹配。",
        "examples": [
            ("状态恰好是“完成”", "完成", "只显示状态为“完成”"),
            ("编号恰好以 AB 开头", "AB*", "AB001、AB2024…"),
        ],
    },
    {
        "title": "不包含操作符",
        "desc": "操作符选“不包含”时，排除所有含该内容的行；通配符和多个值同样可用。",
        "examples": [
            ("排除名称里含“测试”的", "测试", "不含“测试”二字的数据"),
            ("排除北京或上海", "北京,上海", "含其中任一个的都排除"),
            ("排除以“临时”开头的", "临时*", "含“临时”开头的都排除"),
        ],
    },
    {
        "title": "特殊字符转义",
        "desc": "数据本身含有 * 、英文逗号或反斜杠时，在前面加反斜杠（\\）表示按普通字符匹配。",
        "examples": [
            ("名称里含有星号", "张\\*三", "只匹配“张*三”"),
            ("名称里含有英文逗号", "A\\,B", "只匹配“A,B”"),
            ("名称里含有反斜杠", "盘\\\\符", "只匹配“盘\\符”"),
        ],
    },
]

_FILTER_HELP_NOTES = [
    "多个筛选条件之间是“且”的关系（同时满足）。",
    "多个值之间多余的空格会自动忽略。",
    "不加通配符时按“包含”模糊匹配；多个值时命中任一个即显示。",
]

# 筛选输入框 placeholder 统一提示后缀（报表页列头 + 审计页关键字共用）
FILTER_HINT_SUFFIX = "（*通配,多值）"


# ---------------------------------------------------------------------------
# 嵌套筛选「值怎么写」帮助（FR-009/FR-010）
#
# 三端同一份内容源，分三层呈现（确认稿 2026-12-04）：
#   L1 浮层/抽屉：只显示与当前「操作符 + 值类型」相关的分区（ops/vtypes 元数据）；
#   L2 完整语法：同一批分区全量展开 + 搜索；
#   示例行统一带 data-fill，点「填入」覆盖发起帮助的那个值输入框。
# 面向非技术用户：主标题说人话，函数签名单独放 sig 小字。
# ---------------------------------------------------------------------------

_ALL_CMP_OPS = ["contains", "notcontains", "eq", "neq", "gt", "lt", "gte", "lte"]

_NESTED_FILTER_EXPR_SECTIONS = [
    {
        "id": "text",
        "cat": "文本",
        "title": "文本模糊匹配",
        "sig": "",
        "desc": "直接写文字就是“包含”；在文字前后加 * 可代替任意内容。",
        "ops": ["contains", "notcontains", "eq", "neq"],
        "vtypes": ["literal"],
        "fill": True,
        "examples": [
            ("姓名里含“张”", "张", "包含“张”字即命中"),
            ("以“李”开头", "李*", "“李”后面接任意内容"),
            ("以“已发货”结尾", "*已发货", "任意内容 + “已发货”"),
        ],
    },
    {
        "id": "multi",
        "cat": "文本",
        "title": "多个值（或）",
        "sig": "",
        "desc": "用英文逗号分隔多个值，命中任一个就会显示。",
        "ops": ["contains", "notcontains"],
        "vtypes": ["literal"],
        "fill": True,
        "examples": [
            ("完成或失败", "完成,失败", "两种状态都显示"),
            ("排除测试数据", "测试", "不含“测试”二字的数据"),
        ],
    },
    {
        "id": "compare",
        "cat": "数字 / 日期",
        "title": "比较大小",
        "sig": "",
        "desc": "选“大于/小于/大于等于/小于等于”时，填数字、日期（2026-01-01）或日期时间。",
        "ops": ["gt", "lt", "gte", "lte"],
        "vtypes": ["literal"],
        "fill": True,
        "examples": [
            ("金额大于 1000", "1000", "配合“大于”操作符"),
            ("到期日晚于今天", "today()", "今天 00:00 起算"),
        ],
    },
    {
        "id": "now",
        "cat": "动态日期",
        "title": "此刻 now()",
        "sig": "now()",
        "desc": "表示“此刻这一秒”，不用填参数。",
        "ops": ["gt", "lt", "gte", "lte", "eq", "neq"],
        "vtypes": ["literal"],
        "fill": True,
        "examples": [
            ("晚于此刻", "now()", "相当于当前时间点"),
        ],
    },
    {
        "id": "today",
        "cat": "动态日期",
        "title": "今天 today()",
        "sig": "today()",
        "desc": "表示“今天 00:00”，不用填参数。",
        "ops": ["gt", "lt", "gte", "lte", "eq", "neq"],
        "vtypes": ["literal"],
        "fill": True,
        "examples": [
            ("创建日期不早于今天", "today()", "今天 00:00 这一时刻"),
        ],
    },
    {
        "id": "addsub",
        "cat": "动态日期",
        "title": "往前 / 往后推一段时间",
        "sig": "date_add(基准, 数量, '单位') / date_sub(基准, 数量, '单位')",
        "desc": "date_add 往后加，date_sub 往前减；基准填 now() 或 today()，单位填 day / month / year。",
        "ops": ["gt", "lt", "gte", "lte", "eq", "neq"],
        "vtypes": ["literal"],
        "fill": True,
        "examples": [
            ("7 天后", "date_add(now(),7,'day')", "现在往后推 7 天"),
            ("30 天前", "date_sub(now(),30,'day')", "现在往前推 30 天"),
            ("1 年前", "date_sub(today(),1,'year')", "今天往前推 1 年"),
        ],
    },
    {
        "id": "field",
        "cat": "字段 / 表达式",
        "title": "与另一列比较",
        "sig": "",
        "desc": "值类型选“字段”，表示和同一行的另一列比较。",
        "ops": _ALL_CMP_OPS,
        "vtypes": ["field"],
        "fill": False,
        "examples": [
            ("A 大于等于 B", "选字段 B", "逐行比较两列"),
        ],
    },
    {
        "id": "expr",
        "cat": "字段 / 表达式",
        "title": "列名表达式",
        "sig": "仅支持列名、数字、+ - * / % // 和括号，不支持函数",
        "desc": "值类型选“表达式”后，可用列名做简单计算再比较。",
        "ops": _ALL_CMP_OPS,
        "vtypes": ["expr"],
        "fill": True,
        "examples": [
            ("A 大于 B*2", "B*2", "逐行计算后比较"),
            ("金额合计", "单价*数量", "列名参与算数"),
        ],
    },
]

# 常用示例 chip：按「操作符 + 值类型」选中第一组；顺序即优先级
_NESTED_FILTER_HELP_CHIPS = [
    {
        "key": "text",
        "ops": ["contains", "notcontains", "eq", "neq"],
        "vtypes": ["literal"],
        "items": ["张*", "*北京*", "完成,失败"],
    },
    {
        "key": "compare",
        "ops": ["gt", "lt", "gte", "lte"],
        "vtypes": ["literal"],
        "items": ["now()", "date_sub(now(),30,'day')", "date_add(today(),7,'day')"],
    },
    {
        "key": "expr",
        "ops": _ALL_CMP_OPS,
        "vtypes": ["expr"],
        "items": ["B*2", "单价*数量", "(A+B)/2"],
    },
]


def nested_filter_help_content() -> dict:
    """返回嵌套筛选「值怎么写」帮助的结构化内容（单一来源，渲染与测试共用）。"""
    return {
        "sections": _NESTED_FILTER_EXPR_SECTIONS,
        "chips": _NESTED_FILTER_HELP_CHIPS,
    }


def _nf_help_section_html(sec: dict) -> str:
    """渲染单个帮助分区（L1/L2 共用；L1 由 JS 按 ops/vtypes 过滤）。"""
    rows = ""
    for label, value, effect in sec["examples"]:
        fill_btn = ""
        if sec.get("fill"):
            fill_btn = (
                ' <button type="button" class="nf-help-ins" data-fill="'
                + html.escape(value, quote=True) + '">填入</button>'
            )
        rows += (
            "<tr><td>" + html.escape(label) + "</td>"
            "<td><code>" + html.escape(value) + "</code>" + fill_btn + "</td>"
            "<td>" + html.escape(effect) + "</td></tr>"
        )
    sig = ""
    if sec.get("sig"):
        sig = '<span class="nf-help-sig">' + html.escape(sec["sig"]) + "</span>"
    return (
        '<details class="nf-help-sec" data-ops="' + " ".join(sec["ops"])
        + '" data-vtypes="' + " ".join(sec["vtypes"]) + '">'
        "<summary><b>" + html.escape(sec["title"]) + "</b>"
        '<span class="nf-help-cat">' + html.escape(sec["cat"]) + "</span></summary>"
        + sig
        + '<p class="nf-help-desc">' + html.escape(sec["desc"]) + "</p>"
        + "<table><tr><th>" + _HEADER_FILTER_COL + "</th><th>填写</th><th>含义</th></tr>"
        + rows + "</table></details>"
    )


def render_nested_filter_help() -> str:
    """渲染嵌套筛选「值怎么写」三层帮助（确认稿 2026-12-04）。

    - L1：PC 锚定浮层 / 触屏底部抽屉，内容按当前操作符与值类型过滤；
    - L2：右侧 side-panel（PC）或全高抽屉（触屏），全量分区 + 搜索；
    - 内容只渲染一份到隐藏的 #nf-help-src，两个容器按需克隆；
    - 示例行统一 data-fill，点击由 document 级委托填入发起帮助的输入框。
    """
    sections_html = "".join(_nf_help_section_html(s) for s in _NESTED_FILTER_EXPR_SECTIONS)

    chips_html = ""
    for group in _NESTED_FILTER_HELP_CHIPS:
        chips_html += (
            '<div class="nf-help-chips" data-chips="' + group["key"]
            + '" data-ops="' + " ".join(group["ops"])
            + '" data-vtypes="' + " ".join(group["vtypes"]) + '">'
        )
        for item in group["items"]:
            chips_html += (
                '<button type="button" class="nf-help-chip" data-fill="'
                + html.escape(item, quote=True) + '">' + html.escape(item) + "</button>"
            )
        chips_html += "</div>"

    return (
        '<div id="nf-help-root">'
        # ---- L1：PC 浮层 ----
        '<div class="nf-help-pop" id="nf-help-pop" role="dialog" aria-label="值怎么写">'
        '<div class="nf-help-head"><b id="nf-help-pop-title">值怎么写</b>'
        '<button type="button" class="nf-help-x" aria-label="关闭帮助" onclick="nfHelpClose(true)">✕</button></div>'
        '<div class="nf-help-body" id="nf-help-pop-body"></div>'
        '<div class="nf-help-foot"><span class="nf-help-hint" id="nf-help-pop-hint">可直接点示例填入</span>'
        '<button type="button" class="nf-help-link" onclick="nfHelpOpenManual()">查看完整语法 →</button></div>'
        "</div>"
        # ---- 遮罩 + 底部抽屉（平板/移动，L1 与 L2 共用）----
        '<div class="nf-help-backdrop" id="nf-help-backdrop" onclick="nfHelpSheetClose()"></div>'
        '<section class="nf-help-sheet" id="nf-help-sheet" role="dialog" aria-modal="true" aria-label="值怎么写">'
        '<div class="nf-help-grip"></div>'
        '<div class="nf-help-head"><b id="nf-help-sheet-title">值怎么写</b>'
        '<button type="button" class="nf-help-x" aria-label="关闭帮助" onclick="nfHelpSheetClose(true)">✕</button></div>'
        '<div class="nf-help-current" id="nf-help-current"></div>'
        '<div class="nf-help-body" id="nf-help-sheet-body"></div>'
        '<div class="nf-help-foot"><span class="nf-help-hint" id="nf-help-sheet-hint">填入后自动解析</span>'
        '<button type="button" class="nf-help-link" id="nf-help-sheet-more" onclick="nfHelpOpenManual()">查看完整语法 →</button></div>'
        "</section>"
        # ---- L2：PC 右侧抽屉（复用 .side-panel）----
        '<aside class="side-panel nf-help-panel" id="nf-help-panel" role="dialog" aria-modal="true"'
        ' aria-label="值怎么写（完整语法）">'
        '<div class="panel-head"><h3>值怎么写（完整语法）</h3>'
        '<button type="button" class="nf-help-x" aria-label="关闭帮助" onclick="nfHelpManualClose(true)">✕</button></div>'
        '<div id="nf-help-panel-body">'
        '<div class="nf-help-search"><input type="search" id="nf-help-panel-search"'
        ' placeholder="搜「7 天前」「包含」「字段」" oninput="nfHelpSearch(this.value)"></div>'
        "</div></aside>"
        # ---- 内容单一来源（隐藏；JS 克隆）----
        '<div id="nf-help-src" hidden>' + sections_html + "</div>"
        '<div id="nf-help-chips-src" hidden>' + chips_html + "</div>"
        "</div>"
        # 帮助样式走公共 CSS（ui_assets.py），这里只放控制器
        "<script>" + _NF_HELP_JS + "</script>"
    )


_NF_HELP_JS = r"""
var nfHelpTarget = null, nfHelpPath = null, nfHelpTrigger = null;
var nfHelpIsOpen = false, nfHelpIsManual = false;

function nfHelpOpLabel(op){
  for (var i = 0; i < NF_OPLIST.length; i++) { if (NF_OPLIST[i][0] === op) return NF_OPLIST[i][1]; }
  return '值';
}
function nfHelpTitle(op, vt){
  if (vt === 'expr') return '表达式 · 用列名计算';
  if (vt === 'field') return '字段 · 和另一列比较';
  if (op === 'gt' || op === 'lt' || op === 'gte' || op === 'lte') return nfHelpOpLabel(op) + ' · 数字或时间怎么写';
  if (op === 'notcontains') return '不包含 · 排除哪些内容';
  return nfHelpOpLabel(op) + ' · 文本怎么写';
}
function nfHelpEsc(s){
  return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
function nfHelpSheetMode(){
  if (window.innerWidth < 768) return true;
  var coarse = false;
  try { coarse = window.matchMedia && window.matchMedia('(pointer:coarse)').matches; } catch (e) {}
  return !!(coarse && window.innerWidth < 1100);
}
function nfHelpCtx(){
  if (!nfHelpTarget) return null;
  var leaf = nfHelpTarget.closest && nfHelpTarget.closest('.nf-leaf');
  if (!leaf) return null;
  var node = nfGetNode(leaf.dataset.path);
  nfNormLeaf(node);
  return { op: node.op, vt: node.value_type };
}
function nfHelpResolveTarget(){
  if (nfHelpTarget && document.body.contains(nfHelpTarget)) return nfHelpTarget;
  if (nfHelpPath != null) {
    var el = document.querySelector('.nf-leaf[data-path="' + nfHelpPath + '"] .nf-val');
    if (el) { nfHelpTarget = el; return el; }
  }
  return null;
}

/* ---- 日期表达式解析（与 result_transform.resolve_expression 同语义）---- */
function nfHelpPad(n){ return (n < 10 ? '0' : '') + n; }
function nfHelpFmt(d){ return d.getFullYear() + '-' + nfHelpPad(d.getMonth() + 1) + '-' + nfHelpPad(d.getDate()); }
function nfHelpToday(){ var n = new Date(); return new Date(n.getFullYear(), n.getMonth(), n.getDate()); }
function nfHelpShift(d, n, unit){
  unit = String(unit || '').replace(/s$/, '');
  if (unit === 'day') return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
  if (unit === 'week') return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n * 7);
  if (unit === 'month') {
    var total = d.getFullYear() * 12 + d.getMonth() + n;
    var y = Math.floor(total / 12), m = total % 12;
    var last = new Date(y, m + 1, 0).getDate();
    return new Date(y, m, Math.min(d.getDate(), last));
  }
  if (unit === 'year') {
    var y = d.getFullYear() + n;
    var last = new Date(y, d.getMonth() + 1, 0).getDate();
    return new Date(y, d.getMonth(), Math.min(d.getDate(), last));
  }
  return d;
}
function nfHelpParseBase(raw){
  var s = String(raw || '').replace(/^\s+|\s+$/g, '').replace(/^['"]|['"]$/g, '').toLowerCase();
  if (s === 'now()' || s === 'today()') return nfHelpToday();
  if (s === 'yesterday()') return nfHelpShift(nfHelpToday(), -1, 'day');
  if (s === 'tomorrow()') return nfHelpShift(nfHelpToday(), 1, 'day');
  var m = s.match(/^date\(\s*'(\d{4})-(\d{2})-(\d{2})'\s*\)$/);
  if (m) return new Date(+m[1], +m[2] - 1, +m[3]);
  m = s.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (m) return new Date(+m[1], +m[2] - 1, +m[3]);
  return null;
}
function nfHelpResolve(v){
  var raw = String(v == null ? '' : v);
  var s = raw.replace(/^\s+|\s+$/g, '').toLowerCase();
  if (!s) return { kind: 'empty', text: '' };
  if (s === 'now()' || s === 'today()') return { kind: 'ok', text: nfHelpFmt(nfHelpToday()) };
  if (s === 'yesterday()') return { kind: 'ok', text: nfHelpFmt(nfHelpShift(nfHelpToday(), -1, 'day')) };
  if (s === 'tomorrow()') return { kind: 'ok', text: nfHelpFmt(nfHelpShift(nfHelpToday(), 1, 'day')) };
  var m = s.match(/^date\(\s*'(\d{4}-\d{2}-\d{2})'\s*\)$/);
  if (m) return { kind: 'ok', text: m[1] };
  m = s.match(/^date_(add|sub)\(\s*(.+?)\s*,\s*(-?\d+)\s*,\s*'?([a-z]+)'?\s*\)$/);
  if (m) {
    var base = nfHelpParseBase(m[2]);
    if (!base) return { kind: 'bad', text: raw };
    var n = parseInt(m[3], 10) * (m[1] === 'sub' ? -1 : 1);
    return { kind: 'ok', text: nfHelpFmt(nfHelpShift(base, n, m[4])) };
  }
  if (/^(now|today|yesterday|tomorrow|date_add|date_sub)\s*\(/.test(s)) return { kind: 'bad', text: raw };
  return { kind: 'literal', text: raw };
}

/* ---- 内容拼装 ---- */
function nfHelpPreviewHtml(){
  var ctx = nfHelpCtx();
  var v = nfHelpTarget ? nfHelpTarget.value : '';
  if (!String(v).replace(/^\s+|\s+$/g, '')) {
    return '<div class="nf-help-prev"><span class="nf-help-muted">点下面的示例可直接填入</span></div>';
  }
  if (ctx && ctx.vt === 'expr') {
    return '<div class="nf-help-prev">列表达式 <code>' + nfHelpEsc(v) + '</code>，按行计算后比较</div>';
  }
  var r = nfHelpResolve(v);
  if (r.kind === 'ok') return '<div class="nf-help-prev nf-help-ok">' + nfHelpEsc(v) + ' → <b>' + nfHelpEsc(r.text) + '</b></div>';
  if (r.kind === 'bad') return '<div class="nf-help-prev nf-help-warn">无法识别，将按原文比较：<code>' + nfHelpEsc(v) + '</code></div>';
  return '<div class="nf-help-prev"><span class="nf-help-muted">按字面文本匹配</span></div>';
}
function nfHelpChips(ctx){
  var groups = document.querySelectorAll('#nf-help-chips-src .nf-help-chips');
  for (var i = 0; i < groups.length; i++) {
    var ops = (groups[i].getAttribute('data-ops') || '').split(/\s+/);
    var vts = (groups[i].getAttribute('data-vtypes') || '').split(/\s+/);
    if (ops.indexOf(ctx.op) >= 0 && vts.indexOf(ctx.vt) >= 0) return groups[i].cloneNode(true);
  }
  return document.createElement('div');
}
function nfHelpSections(ctx, manual){
  var src = document.getElementById('nf-help-src');
  var box = document.createElement('div');
  box.innerHTML = src.innerHTML;
  var secs = box.querySelectorAll('.nf-help-sec');
  var shown = 0;
  Array.prototype.forEach.call(secs, function(sec){
    if (!manual) {
      var ops = (sec.getAttribute('data-ops') || '').split(/\s+/);
      var vts = (sec.getAttribute('data-vtypes') || '').split(/\s+/);
      if (ops.indexOf(ctx.op) < 0 || vts.indexOf(ctx.vt) < 0) { sec.parentNode.removeChild(sec); return; }
      if (shown === 0) sec.setAttribute('open', '');
      shown++;
    } else {
      sec.setAttribute('open', '');
    }
  });
  if (!manual && !shown) {
    var p = document.createElement('div');
    p.className = 'nf-help-muted';
    p.textContent = '这一类条件没有额外写法，直接填值即可。';
    box.appendChild(p);
  }
  return box;
}
function nfHelpUpdateCurrent(){
  var el = document.getElementById('nf-help-current');
  if (!el) return;
  var ctx = nfHelpCtx();
  var v = nfHelpTarget ? nfHelpTarget.value : '';
  var res = '<span>点示例可直接填入</span>';
  if (String(v).replace(/^\s+|\s+$/g, '') && ctx) {
    if (ctx.vt === 'expr') res = '<span class="nf-help-ok">按行计算</span>';
    else {
      var r = nfHelpResolve(v);
      if (r.kind === 'ok') res = '<span class="nf-help-ok">→ ' + nfHelpEsc(r.text) + '</span>';
      else if (r.kind === 'bad') res = '<span class="nf-help-warn">无法识别，按原文比较</span>';
      else res = '<span>按字面匹配</span>';
    }
  }
  el.innerHTML = '<span>当前值</span><b>' + (String(v).replace(/^\s+|\s+$/g, '') ? nfHelpEsc(v) : '（空）') + '</b>' + res;
}
function nfHelpRefreshPreview(){
  if (!nfHelpIsOpen || nfHelpIsManual) return;
  if (nfHelpSheetMode()) { nfHelpUpdateCurrent(); return; }
  var box = document.getElementById('nf-help-pop-prev');
  if (box) box.innerHTML = nfHelpPreviewHtml();
}

/* ---- 打开 / 关闭 ---- */
function nfHelpPlace(pop, anchor){
  var r = anchor.getBoundingClientRect();
  pop.style.visibility = 'hidden';
  var w = pop.offsetWidth, h = pop.offsetHeight;
  var vw = document.documentElement.clientWidth || window.innerWidth;
  var vh = window.innerHeight || document.documentElement.clientHeight;
  var top = r.bottom + 8;
  if (top + h > vh - 12) {
    var up = r.top - 8 - h;
    top = up >= 12 ? up : Math.max(12, vh - 12 - h);
  }
  var left = r.left;
  if (left + w > vw - 12) left = vw - 12 - w;
  if (left < 12) left = 12;
  pop.style.top = top + 'px';
  pop.style.left = left + 'px';
  pop.style.visibility = '';
}
function nfHelpOpen(btn){
  if (nfHelpIsOpen && !nfHelpIsManual && nfHelpTrigger === btn) { nfHelpClose(true); return; }
  nfHelpClose(false);
  var leaf = btn.closest('.nf-leaf');
  var node = leaf ? nfGetNode(leaf.dataset.path) : null;
  if (!node) return;
  nfNormLeaf(node);
  nfHelpTrigger = btn;
  nfHelpPath = leaf.dataset.path;
  nfHelpTarget = leaf.querySelector('.nf-val');
  if (!nfHelpTarget || nfHelpTarget.tagName !== 'INPUT') return;

  var ctx = { op: node.op, vt: node.value_type };
  var title = nfHelpTitle(ctx.op, ctx.vt);
  var sheet = document.getElementById('nf-help-sheet');
  var pop = document.getElementById('nf-help-pop');

  if (nfHelpSheetMode()) {
    document.getElementById('nf-help-sheet-title').textContent = title;
    document.getElementById('nf-help-sheet-hint').textContent = '填入后自动解析';
    document.getElementById('nf-help-sheet-more').hidden = false;
    var body = document.getElementById('nf-help-sheet-body');
    body.innerHTML = '';
    body.appendChild(nfHelpChips(ctx));
    body.appendChild(nfHelpSections(ctx, false));
    sheet.setAttribute('data-size', window.innerWidth >= 768 ? 'md' : 'lg');
    nfHelpUpdateCurrent();
    sheet.classList.add('on');
    document.getElementById('nf-help-backdrop').classList.add('on');
    nfHelpIsOpen = true;
    var x = sheet.querySelector('.nf-help-x');
    if (x) { try { x.focus(); } catch (e) {} }
  } else {
    document.getElementById('nf-help-pop-title').textContent = title;
    var pb = document.getElementById('nf-help-pop-body');
    pb.innerHTML = '<div id="nf-help-pop-prev">' + nfHelpPreviewHtml() + '</div>';
    pb.appendChild(nfHelpChips(ctx));
    pb.appendChild(nfHelpSections(ctx, false));
    pop.classList.add('on');
    nfHelpIsOpen = true;
    nfHelpPlace(pop, btn);
  }
  btn.setAttribute('aria-expanded', 'true');
}
function nfHelpOpenManual(){
  var ctx = nfHelpCtx();
  if (!ctx) return;
  var title = '值怎么写（完整语法）';
  nfHelpClose(false);
  nfHelpIsManual = true;
  if (nfHelpSheetMode()) {
    var sheet = document.getElementById('nf-help-sheet');
    document.getElementById('nf-help-sheet-title').textContent = title;
    document.getElementById('nf-help-sheet-hint').textContent = '点「填入」写回当前条件';
    document.getElementById('nf-help-sheet-more').hidden = true;
    var body = document.getElementById('nf-help-sheet-body');
    body.innerHTML = '<div class="nf-help-search"><input type="search" placeholder="搜「7 天前」「包含」「字段」" oninput="nfHelpSearch(this.value)"></div>';
    body.appendChild(nfHelpSections(ctx, true));
    sheet.setAttribute('data-size', 'lg');
    nfHelpUpdateCurrent();
    sheet.classList.add('on');
    document.getElementById('nf-help-backdrop').classList.add('on');
    nfHelpIsOpen = true;
  } else {
    var panel = document.getElementById('nf-help-panel');
    var pb = document.getElementById('nf-help-panel-body');
    var searchHtml = '<div class="nf-help-search"><input type="search" id="nf-help-panel-search" placeholder="搜「7 天前」「包含」「字段」" oninput="nfHelpSearch(this.value)"></div>';
    pb.innerHTML = searchHtml;
    pb.appendChild(nfHelpSections(ctx, true));
    panel.classList.add('on');
    nfHelpIsOpen = true;
    var si = document.getElementById('nf-help-panel-search');
    if (si) { try { si.focus(); } catch (e) {} }
  }
}
function nfHelpClose(returnFocus){
  if (!nfHelpIsOpen && !nfHelpIsManual) return;
  nfHelpIsOpen = false;
  nfHelpIsManual = false;
  var pop = document.getElementById('nf-help-pop');
  if (pop) { pop.classList.remove('on'); pop.style.visibility = ''; }
  document.getElementById('nf-help-sheet').classList.remove('on');
  document.getElementById('nf-help-backdrop').classList.remove('on');
  document.getElementById('nf-help-panel').classList.remove('on');
  document.getElementById('nf-help-sheet-more').hidden = false;
  if (nfHelpTrigger) nfHelpTrigger.setAttribute('aria-expanded', 'false');
  if (returnFocus && nfHelpTrigger) { try { nfHelpTrigger.focus(); } catch (e) {} }
}
function nfHelpManualClose(returnFocus){
  nfHelpIsManual = false;
  nfHelpIsOpen = false;
  document.getElementById('nf-help-panel').classList.remove('on');
  document.getElementById('nf-help-sheet').classList.remove('on');
  document.getElementById('nf-help-backdrop').classList.remove('on');
  document.getElementById('nf-help-sheet-more').hidden = false;
  if (returnFocus && nfHelpTrigger) { try { nfHelpTrigger.focus(); } catch (e) {} }
}
function nfHelpSheetClose(returnFocus){
  if (nfHelpIsManual) { nfHelpManualClose(returnFocus); return; }
  nfHelpClose(returnFocus);
}
function nfHelpFill(value){
  var input = nfHelpResolveTarget();
  if (!input) return;
  input.value = value;
  try { input.focus(); input.setSelectionRange(value.length, value.length); } catch (e) {}
  input.dispatchEvent(new Event('input', { bubbles: true }));
  nfHelpRefreshPreview();
}
function nfHelpSearch(q){
  q = String(q || '').replace(/^\s+|\s+$/g, '').toLowerCase();
  var rootId = nfHelpSheetMode() ? 'nf-help-sheet-body' : 'nf-help-panel-body';
  var root = document.getElementById(rootId);
  if (!root) return;
  var secs = root.querySelectorAll('.nf-help-sec');
  Array.prototype.forEach.call(secs, function(sec){
    var hit = !q || sec.textContent.toLowerCase().indexOf(q) >= 0;
    sec.style.display = hit ? '' : 'none';
  });
}

/* ---- 全局事件：填入委托 / 外部关闭 / Esc / 焦点循环 / 重定位 ---- */
document.addEventListener('click', function(e){
  var fill = e.target.closest && e.target.closest('[data-fill]');
  if (fill) { e.preventDefault(); nfHelpFill(fill.getAttribute('data-fill')); return; }
  if (!nfHelpIsOpen || nfHelpIsManual) return;
  // 在发起帮助的那个输入框里继续编辑：保持浮层，预览随输入实时更新
  var anchorLeaf = nfHelpTarget && nfHelpTarget.closest && nfHelpTarget.closest('.nf-leaf');
  if (anchorLeaf && anchorLeaf.contains(e.target)) return;
  if (e.target.closest('.nf-help-btn') || e.target.closest('.nf-help-pop') || e.target.closest('.nf-help-sheet')) return;
  if (nfHelpSheetMode()) return;   // 抽屉靠遮罩/✕ 关闭
  nfHelpClose(false);
});
document.addEventListener('keydown', function(e){
  if (!nfHelpIsOpen) return;
  if (e.key === 'Escape') {
    if (nfHelpIsManual) nfHelpManualClose(true); else nfHelpClose(true);
    return;
  }
  if (e.key !== 'Tab') return;
  var box = nfHelpIsManual
    ? (nfHelpSheetMode() ? document.getElementById('nf-help-sheet') : document.getElementById('nf-help-panel'))
    : (nfHelpSheetMode() ? document.getElementById('nf-help-sheet') : null);
  if (!box) return;
  var items = box.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])');
  if (!items.length) return;
  var first = items[0], last = items[items.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
});
window.addEventListener('resize', function(){
  if (!nfHelpIsOpen || nfHelpIsManual || nfHelpSheetMode()) return;
  var pop = document.getElementById('nf-help-pop');
  if (pop && pop.classList.contains('on') && nfHelpTrigger) nfHelpPlace(pop, nfHelpTrigger);
});
window.addEventListener('scroll', function(){
  if (!nfHelpIsOpen || nfHelpIsManual || nfHelpSheetMode()) return;
  var pop = document.getElementById('nf-help-pop');
  if (pop && pop.classList.contains('on') && nfHelpTrigger) nfHelpPlace(pop, nfHelpTrigger);
}, true);
"""


def filter_help_content() -> dict:
    """返回结构化帮助内容（单一来源，渲染与测试共用）。"""
    return {
        "sections": _FILTER_HELP_SECTIONS,
        "notes": _FILTER_HELP_NOTES,
    }


_FILTER_SYNTAX_HELP_JS = r"""
var fhTrigger = null, fhOpen = false, fhManual = false;

function fhSheetMode(){
  if (window.innerWidth < 768) return true;
  var coarse = false;
  try { coarse = window.matchMedia && window.matchMedia('(pointer:coarse)').matches; } catch (e) {}
  return !!(coarse && window.innerWidth < 1100);
}
function fhPlace(btn){
  var pop = document.getElementById('fh-pop'); if (!pop || !btn) return;
  var r = btn.getBoundingClientRect();
  pop.style.visibility = 'hidden';
  var w = pop.offsetWidth, h = pop.offsetHeight;
  var vw = document.documentElement.clientWidth || window.innerWidth;
  var vh = window.innerHeight || document.documentElement.clientHeight;
  /* 优先向按钮右侧展开，空间不足则翻到左侧；整体钳制在视口内，不被侧栏遮住 */
  var left = r.right + 8;
  if (left + w > vw - 12) left = r.left - w - 8;
  if (left < 12) left = Math.max(12, Math.min(vw - w - 12, r.left));
  var top = r.bottom + 8;
  if (top + h > vh - 12) {
    var up = r.top - 8 - h;
    top = up >= 12 ? up : Math.max(12, vh - 12 - h);
  }
  pop.style.left = left + 'px';
  pop.style.top = top + 'px';
  pop.style.visibility = '';
}
function fhCloneSections(manual){
  var box = document.createElement('div');
  box.innerHTML = document.getElementById('fh-src').innerHTML;
  var secs = box.querySelectorAll('.nf-help-sec');
  Array.prototype.forEach.call(secs, function(sec, i){
    if (manual || i === 0) sec.setAttribute('open', '');
  });
  return box;
}
function filterSyntaxHelpOpen(btn){
  if (fhOpen && !fhManual && fhTrigger === btn) { filterSyntaxHelpClose(true); return; }
  filterSyntaxHelpClose(false);
  fhTrigger = btn;
  fhManual = false;
  fhOpen = true;
  btn.setAttribute('aria-expanded', 'true');
  var pop = document.getElementById('fh-pop');
  var sheet = document.getElementById('fh-sheet');
  var backdrop = document.getElementById('fh-backdrop');
  if (fhSheetMode()){
    document.getElementById('fh-sheet-body').innerHTML = '';
    document.getElementById('fh-sheet-body').appendChild(fhCloneSections(true));
    sheet.classList.add('on');
    backdrop.classList.add('on');
    var x = sheet.querySelector('.nf-help-x'); if (x) try { x.focus(); } catch (e) {}
  } else {
    document.getElementById('fh-pop-body').innerHTML = '';
    document.getElementById('fh-pop-body').appendChild(fhCloneSections(false));
    pop.classList.add('on');
    fhPlace(btn);
    var px = pop.querySelector('.nf-help-x'); if (px) try { px.focus(); } catch (e) {}
  }
}
function filterSyntaxHelpClose(returnFocus){
  var pop = document.getElementById('fh-pop');
  var sheet = document.getElementById('fh-sheet');
  var panel = document.getElementById('fh-panel');
  var backdrop = document.getElementById('fh-backdrop');
  if (pop) { pop.classList.remove('on'); pop.style.visibility = ''; }
  if (sheet) sheet.classList.remove('on');
  if (panel) panel.classList.remove('on');
  if (backdrop) backdrop.classList.remove('on');
  if (fhTrigger) fhTrigger.setAttribute('aria-expanded', 'false');
  if (returnFocus && fhTrigger && fhTrigger.focus) { try { fhTrigger.focus(); } catch (e) {} }
  fhTrigger = null; fhOpen = false; fhManual = false;
}
function filterSyntaxHelpPanel(){
  var btn = fhTrigger;
  filterSyntaxHelpClose(false);
  fhTrigger = btn; fhOpen = true; fhManual = true;
  var body = document.getElementById('fh-panel-body');
  document.getElementById('fh-panel-search').value = '';
  body.innerHTML = '';
  body.appendChild(fhCloneSections(true));
  document.getElementById('fh-panel').classList.add('on');
  document.getElementById('fh-backdrop').classList.add('on');
  try { document.getElementById('fh-panel-search').focus(); } catch (e) {}
}
function filterSyntaxHelpSearch(q){
  q = String(q || '').replace(/^\s+|\s+$/g, '').toLowerCase();
  var root = document.getElementById('fh-panel-body'); if (!root) return;
  Array.prototype.forEach.call(root.querySelectorAll('.nf-help-sec'), function(sec){
    sec.style.display = (!q || sec.textContent.toLowerCase().indexOf(q) >= 0) ? '' : 'none';
  });
}
document.addEventListener('click', function(e){
  if (!fhOpen || fhManual) return;
  if (e.target.closest && (e.target.closest('.filter-help-btn') || e.target.closest('#fh-pop'))) return;
  if (fhSheetMode()) return;
  filterSyntaxHelpClose(false);
});
document.addEventListener('keydown', function(e){
  if (!fhOpen || e.key !== 'Escape') return;
  filterSyntaxHelpClose(true);
});
window.addEventListener('resize', function(){
  if (fhOpen && !fhManual && !fhSheetMode()) fhPlace(fhTrigger);
});
window.addEventListener('scroll', function(){
  if (fhOpen && !fhManual && !fhSheetMode()) fhPlace(fhTrigger);
}, true);
"""


def _filter_help_sections_html() -> str:
    """由结构化单一来源生成折叠分区 HTML（标题/说明/案例表 + 要点）。"""
    parts = []
    for sec in _FILTER_HELP_SECTIONS:
        rows = ""
        for row in sec["examples"]:
            rows += "<tr>"
            for idx, val in enumerate(row):
                if idx == 1:
                    rows += f'<td><code>{html.escape(val)}</code></td>'
                else:
                    rows += f"<td>{html.escape(val)}</td>"
            rows += "</tr>"
        parts.append(
            '<details class="nf-help-sec">'
            f'<summary><b>{html.escape(sec["title"])}</b></summary>'
            f'<p class="nf-help-desc">{html.escape(sec["desc"])}</p>'
            '<table><tr>'
            f'<th>{_HEADER_FILTER_COL}</th><th>输入</th><th>效果</th>'
            f'</tr>{rows}</table></details>'
        )
    notes = "".join(f"<li>{html.escape(n)}</li>" for n in _FILTER_HELP_NOTES)
    parts.append(f'<ul class="fh-notes">{notes}</ul>')
    return "".join(parts)


def render_filter_help() -> str:
    """渲染筛选语法帮助：? 入口 + 复用规则页卡 nf-help 三层组件。

    L1：PC 视口锚定浮层（#fh-pop）/ 触屏底部抽屉（#fh-sheet + #fh-backdrop）；
    L2：PC 右侧完整语法抽屉（.side-panel.nf-help-panel，含搜索）；
    内容与规则页卡同源原则一致，只渲染一份到隐藏的 #fh-src，打开时按需克隆。
    报表页筛选操作区与审计页筛选表单旁共用此函数。
    """
    return (
        '<button type="button" class="filter-help-btn" '
        'onclick="filterSyntaxHelpOpen(this)" title="筛选语法说明" '
        'aria-label="筛选语法说明" aria-expanded="false">?</button>'
        '<div class="nf-help-backdrop" id="fh-backdrop" '
        'onclick="filterSyntaxHelpClose(true)"></div>'
        '<div class="nf-help-pop" id="fh-pop" role="dialog" aria-label="筛选语法说明">'
        '<div class="nf-help-head"><b>筛选语法说明</b>'
        '<button type="button" class="nf-help-x" aria-label="关闭帮助" '
        'onclick="filterSyntaxHelpClose(true)">✕</button></div>'
        '<div class="nf-help-body" id="fh-pop-body"></div>'
        '<div class="nf-help-foot"><span class="nf-help-hint">支持多值、通配符与转义</span>'
        '<button type="button" class="nf-help-link" '
        'onclick="filterSyntaxHelpPanel()">查看完整语法 →</button></div>'
        '</div>'
        '<section class="nf-help-sheet" id="fh-sheet" role="dialog" aria-modal="true" '
        'aria-label="筛选语法说明">'
        '<div class="nf-help-grip"></div>'
        '<div class="nf-help-head"><b>筛选语法说明</b>'
        '<button type="button" class="nf-help-x" aria-label="关闭帮助" '
        'onclick="filterSyntaxHelpClose(true)">✕</button></div>'
        '<div class="nf-help-body" id="fh-sheet-body"></div>'
        '<div class="nf-help-foot"><span class="nf-help-hint">已展开全部语法</span>'
        '<button type="button" class="nf-help-link" '
        'onclick="filterSyntaxHelpPanel()">查看完整语法 →</button></div>'
        '</section>'
        '<aside class="side-panel nf-help-panel" id="fh-panel" role="dialog" aria-modal="true" '
        'aria-label="筛选语法（完整）">'
        '<div class="panel-head"><h3>筛选语法（完整）</h3>'
        '<button type="button" class="nf-help-x" aria-label="关闭帮助" '
        'onclick="filterSyntaxHelpClose(true)">✕</button></div>'
        '<div class="nf-help-search"><input type="search" id="fh-panel-search" '
        'placeholder="搜语法或示例" oninput="filterSyntaxHelpSearch(this.value)"></div>'
        '<div class="nf-help-body" id="fh-panel-body"></div>'
        '</aside>'
        '<div id="fh-src" hidden>' + _filter_help_sections_html() + '</div>'
        '<script>' + _FILTER_SYNTAX_HELP_JS + '</script>'
    )
