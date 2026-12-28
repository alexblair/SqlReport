"""
markdown_render.py — Markdown 渲染单一来源模块

将 Markdown 源文本渲染为已消毒（sanitize）的 HTML，供全项目 Markdown
消费点（报表备注 memo、未来的接口说明 description 等）共用，杜绝多实现漂移。

安全模型：
- markdown 库渲染（codehilite 高亮 + fenced_code + tables + nl2br），raw HTML 最终
  由白名单 sanitize 拦截；无配对闭合标签的 <tag> 视作字面文本（&lt;tag&gt;），
  避免 SQL 占位符 <id> 之类被当成 HTML 吞掉
- 渲染结果经白名单 sanitize（标准库 html.parser 自实现，不引 bleach）；
  sanitize 对未闭合标签做错误恢复，不让一个非法标签毒化后续全部标签
- URL 协议白名单：仅 http/https/mailto/#；javascript:/data: 等危险协议
  → 对应 <a> 成对剥离，内部文本保留为纯文本
- mermaid fenced 块输出 <pre class="mermaid">…</pre>（源码转义，不带 <code> 子元素：
  mermaid 11 的 run() 读取元素 innerHTML，套 <code> 会触发 UnknownDiagramError），
  由前端 mermaid.min.js 按需渲染
- 渲染前归一化列表边界：列表项前补空行、4+ 空格缩进压到顶格、顶格正文出现时
  结束列表（段落内缩进行原本被当作 lazy continuation，丢失列表语义）
"""

import html.parser
import html as html_mod
import re

import markdown as _markdown

# ---------------------------------------------------------------------------
# 渲染配置
# ---------------------------------------------------------------------------

_MARKDOWN_EXTENSIONS = [
    "fenced_code",
    "codehilite",
    "tables",
    "nl2br",
]

_MARKDOWN_EXTENSION_CONFIGS = {
    "codehilite": {
        "css_class": "highlight",
        "guess_lang": False,
    }
}


# ---------------------------------------------------------------------------
# Sanitize 白名单
# ---------------------------------------------------------------------------

# 允许保留的标签（其余标签成对剥离、内部文本保留为纯文本）
_ALLOWED_TAGS = frozenset({
    "p", "br", "h1", "h2", "h3", "h4", "ul", "ol", "li",
    "strong", "em", "code", "pre", "blockquote", "a",
    "table", "thead", "tbody", "tr", "th", "td", "img",
    "div", "span", "hr", "del",
})

# 允许的额外属性（class 全局允许，供 codehilite 高亮类与 pre.mermaid 使用）
_ALLOWED_ATTRS = {
    "a": {"href"},
    "img": {"src", "alt"},
}

# 无闭合标签（HTML void 元素）：输出后不入栈，避免吞掉后续结束标签
_VOID_TAGS = frozenset({"br", "hr", "img"})

_SAFE_URL_PROTOCOLS = ("http", "https", "mailto", "#")

_MERMAID_PLACEHOLDER = '<div class="mermaid-placeholder-{idx}"></div>'

# ASCII 标签名（如 <id>）会被 markdown 当 raw HTML 透传；无配对闭合标签时
# 转义成字面文本，保留 SQL 占位符语义并避免污染 sanitize 的标签栈。
_HTML_TAG_RE = re.compile(r'<(/?)([A-Za-z][A-Za-z0-9]*)(?:\s[^<>]*?)?(/?)>')
_CODE_SPAN_RE = re.compile(r'`[^`\n]+`')
_HTML_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})
# '- '/'1. ' 列表项紧跟正文时是 lazy continuation，markdown 不会当列表；
# 4+ 空格缩进的列表项还会被当成代码块，需压到顶格。
_LIST_RE = re.compile(r'^(\s*)([-+*]|\d{1,9}[.)])\s+\S')

# mermaid 前端资产（本地静态托管，版本锁 URL 随仓库提交）
MERMAID_VENDOR_VERSION = "11.16.1"
MERMAID_JS_URL = (f"/static/vendor/mermaid@{MERMAID_VENDOR_VERSION}"
                  "/mermaid.min.js")


def _escape_unmatched_tags(text: str) -> str:
    """把无配对闭合标签的 ASCII <tag> 转义成 &lt;tag&gt; 字面文本。

    有闭合标签的真实 HTML（<div>…</div> / <script>…</script>）、void/自闭合
    标签以及行内代码中的标签原样保留，仍交给白名单 sanitize 处理。
    """
    code_spans = [(m.start(), m.end()) for m in _CODE_SPAN_RE.finditer(text)]
    tags = [
        (m.start(), m.end(), m.group(2).lower(), bool(m.group(1)), bool(m.group(3)))
        for m in _HTML_TAG_RE.finditer(text)
    ]
    paired: set[int] = set()
    for i, (_, _, name, closing, self_closing) in enumerate(tags):
        if closing or self_closing or name in _HTML_VOID_TAGS:
            continue
        for j in range(i + 1, len(tags)):
            _, _, other, other_closing, _ = tags[j]
            if other_closing and other == name:
                paired.add(i)
                paired.add(j)
                break
    pieces: list[str] = []
    pos = 0
    for i, (start, end, name, closing, self_closing) in enumerate(tags):
        in_code = any(a <= start < b for a, b in code_spans)
        if (i in paired or closing or self_closing
                or name in _HTML_VOID_TAGS or in_code):
            continue
        pieces.append(text[pos:start])
        pieces.append("&lt;" + text[start + 1:end - 1] + "&gt;")
        pos = end
    pieces.append(text[pos:])
    return "".join(pieces)


def _normalize_lists(text: str) -> str:
    """补列表边界：列表项前/顶格正文前加空行，4+ 空格缩进压到顶格。

    markdown 把「紧跟正文的列表项」和「紧跟列表项的顶格正文」都当 lazy
    continuation：前者退化成普通文字，后者被吞进上一个 <li> 导致两组列表
    粘连。缩进 ≥4 的续行仍属于当前列表项，保持不动。
    """
    lines = text.split("\n")
    out: list[str] = []
    prev_item = False
    for line in lines:
        m = _LIST_RE.match(line)
        if m:
            if out and out[-1].strip() and not prev_item:
                out.append("")
            indent = len(m.group(1))
            if indent >= 4:
                line = line[indent:]
            out.append(line)
            prev_item = True
            continue
        if not line.strip():
            out.append(line)
            prev_item = False
            continue
        cur_indent = len(line) - len(line.lstrip())
        if prev_item and cur_indent <= 3:
            out.append("")
            prev_item = False
        out.append(line)
    return "\n".join(out)


def _preprocess_src(src: str) -> str:
    """渲染前预处理：fenced code 原文不动，其余做占位符转义与列表归一。"""
    out_lines: list[str] = []
    segment: list[str] = []
    fence_open = False

    def flush() -> None:
        if not segment:
            return
        if fence_open:
            out_lines.extend(segment)
        else:
            text = _escape_unmatched_tags(
                _normalize_lists("\n".join(segment)))
            out_lines.extend(text.split("\n"))
        segment.clear()

    for line in str(src).split("\n"):
        if line.lstrip().startswith("```"):
            flush()
            out_lines.append(line)
            fence_open = not fence_open
        else:
            segment.append(line)
    flush()
    return "\n".join(out_lines)


def _is_safe_href(href: str) -> bool:
    """URL 协议白名单校验。

    空 href（无协议）视为安全；含协议时仅 http/https/mailto/纯锚点 允许。
    对实体编码的协议（如 &#106;avascript:）先解码再校验。
    """
    value = html_mod.unescape(href).strip()
    if not value:
        return True
    if value.startswith("#"):
        return True
    lower = value.lower()
    if ":" not in lower:
        return True
    return any(lower.startswith(p + ":") for p in _SAFE_URL_PROTOCOLS)


class _Sanitizer(html.parser.HTMLParser):
    """白名单 HTML 消毒器。

    机制：
    - 白名单标签 + 属性合法 → 输出过滤后的标签
    - 白名单标签但 href 危险（<a>）→ 成对剥离（内部文本保留）
    - 非白名单标签 → 成对剥离（内部文本保留，子标签一并吞掉）
    - 事件属性（onclick 等）不在白名单 → 从标签中过滤掉
    """

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self._out: list[str] = []
        # 标签栈：元素 (tag, skip_flag)。skip=True 表示该标签对被剥离。
        self._stack: list[tuple[str, bool]] = []

    @property
    def _in_skip(self) -> bool:
        return any(skip for _, skip in self._stack)

    def _filter_attrs(self, tag: str, attrs) -> list[tuple[str, str | None]]:
        allowed = _ALLOWED_ATTRS.get(tag, ())
        result = []
        for name, value in attrs:
            if name == "class":
                result.append((name, value))
            elif name in allowed:
                if name == "href" and not _is_safe_href(value):
                    return None
                result.append((name, value))
        return result

    def _emit_start(self, tag: str, attrs) -> None:
        parts = [f'<{tag}']
        for name, value in attrs:
            if value is None:
                parts.append(f" {name}")
            else:
                # 属性值必须 HTML 转义：HTMLParser 已解码实体，原始引号若直接拼回
                # 可闭合属性并注入 onclick 等任意属性（白名单被绕过）。
                escaped = html_mod.escape(value, quote=True)
                parts.append(f' {name}="{escaped}"')
        parts.append(">")
        self._out.append("".join(parts))

    def _emit_end(self, tag: str) -> None:
        self._out.append(f"</{tag}>")

    def handle_starttag(self, tag: str, attrs) -> None:
        # void 标签不承载子元素，跳过态下输出也安全；否则未闭合的非法标签
        # 会把 nl2br 产生的 <br> 一并吞掉，表现为「后半段换行全丢」。
        if self._in_skip and tag not in _VOID_TAGS:
            return
        if tag not in _ALLOWED_TAGS:
            self._stack.append((tag, True))
            return
        filtered = self._filter_attrs(tag, attrs)
        if filtered is None:
            if tag not in _VOID_TAGS:
                self._stack.append((tag, True))
            return
        self._emit_start(tag, filtered)
        if tag not in _VOID_TAGS:
            self._stack.append((tag, False))

    def handle_startendtag(self, tag: str, attrs) -> None:
        # 自闭合标签（<br/> / <hr/> / <img … />）
        if self._in_skip:
            return
        if tag not in _ALLOWED_TAGS:
            return
        filtered = self._filter_attrs(tag, attrs)
        if filtered is None:
            return
        self._emit_start(tag, filtered)

    def handle_endtag(self, tag: str) -> None:
        # 错误恢复：未闭合的非法标签会留在栈中，若只看栈顶，后续 </p> 等
        # 结束标签全被忽略，段落永远不闭合。向下找同名标签，弹出其上所有
        # 未闭合项后按需输出结束标签。
        idx = next((i for i in range(len(self._stack) - 1, -1, -1)
                    if self._stack[i][0] == tag), None)
        if idx is None:
            return
        ancestor_skip = any(skip for _, skip in self._stack[:idx])
        _, skip = self._stack[idx]
        del self._stack[idx:]
        if not ancestor_skip and not skip:
            self._emit_end(tag)

    def handle_data(self, data: str) -> None:
        self._out.append(data)

    def handle_comment(self, data: str) -> None:
        # 注释一律剥离
        pass

    def handle_decl(self, decl: str) -> None:
        pass

    def handle_pi(self, data: str) -> None:
        pass

    def handle_entityref(self, name: str) -> None:
        # convert_charrefs=False 时实体原样保留（已是转义形态，安全）
        self._out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self._out.append(f"&#{name};")

    def output(self) -> str:
        return "".join(self._out)


def _sanitize_html(html_text: str) -> str:
    """白名单消毒 HTML（标准库 html.parser 自实现）。"""
    sanitizer = _Sanitizer()
    sanitizer.feed(html_text)
    sanitizer.close()
    return sanitizer.output()


# ---------------------------------------------------------------------------
# 对外 API
# ---------------------------------------------------------------------------


def _render_with_mermaid(src: str) -> tuple[str, list[tuple[str, str]]]:
    """提取 mermaid fenced 块并替换为占位符，返回 (处理后文本, 占位块列表)。

    markdown 的 codehilite 会把 ```mermaid 当普通代码块高亮，无法产出
    <pre class="mermaid">。故渲染前先将 mermaid 块整体提取为占位 div，
    渲染 + sanitize 后再原位替换为 <pre class="mermaid">…</pre>（无 <code> 子元素）。
    """
    blocks: list[tuple[str, str]] = []
    out_lines: list[str] = []
    lines = str(src).split("\n")
    i = 0
    n = len(lines)
    while i < n:
        s = lines[i].lstrip()
        if s.startswith("```") and s[3:].strip() == "mermaid":
            block_lines: list[str] = []
            j = i + 1
            while j < n and not lines[j].lstrip().startswith("```"):
                block_lines.append(lines[j])
                j += 1
            placeholder = _MERMAID_PLACEHOLDER.format(idx=len(blocks))
            blocks.append((placeholder, "\n".join(block_lines)))
            out_lines.append(placeholder)
            i = j + 1 if j < n else j
        else:
            out_lines.append(lines[i])
            i += 1
    return "\n".join(out_lines), blocks


def render_markdown(src: str | None) -> str:
    """将 Markdown 源文本渲染为已消毒的 HTML。

    Args:
        src: Markdown 源文本；None / 空白字符串返回空串。

    Returns:
        已消毒的 HTML 片段（无 <html>/<body> 包裹）。
    """
    if not src or not str(src).strip():
        return ""
    preprocessed, blocks = _render_with_mermaid(src)
    preprocessed = _preprocess_src(preprocessed)
    raw = _markdown.markdown(
        preprocessed,
        extensions=_MARKDOWN_EXTENSIONS,
        extension_configs=_MARKDOWN_EXTENSION_CONFIGS,
        output_format="html5",
    )
    sanitized = _sanitize_html(raw)
    for placeholder, block_src in blocks:
        escaped = html_mod.escape(block_src)
        sanitized = sanitized.replace(
            placeholder,
            f'<pre class="mermaid">{escaped}</pre>',
        )
    return sanitized


def contains_mermaid(src: str | None) -> bool:
    """判断源码是否包含 ```mermaid fenced 块（含未闭合块）。"""
    if not src:
        return False
    for line in str(src).splitlines():
        s = line.lstrip()
        if s.startswith("```") and s[3:].strip() == "mermaid":
            return True
    return False


def extract_mermaid_blocks(src: str | None) -> int:
    """返回源码中已闭合的 ```mermaid fenced 块数量（供测试断言）。"""
    if not src:
        return 0
    count = 0
    fence_open = False
    for line in str(src).splitlines():
        s = line.lstrip()
        if s.startswith("```"):
            if fence_open:
                fence_open = False
                count += 1
            elif s[3:].strip() == "mermaid":
                fence_open = True
    return count


_codehilite_css_cache: str | None = None


def codehilite_css() -> str:
    """返回 pygments 代码高亮 CSS（作用于 .highlight 容器）。

    渲染模块的配套样式，消费点（报表页、编辑预览面板）将其追加到页面
    <style> 中，使 render_markdown 产出的 <span class="..."> 高亮真正可见。
    monokai 为深色高亮色系，配套 .md-body 的深色 pre 代码块（见 render._MD_CSS）。
    """
    global _codehilite_css_cache
    if _codehilite_css_cache is None:
        from pygments.formatters import HtmlFormatter
        _codehilite_css_cache = HtmlFormatter(style="monokai").get_style_defs(
            ".highlight")
    return _codehilite_css_cache