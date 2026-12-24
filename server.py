#!/usr/bin/env python3
"""
server.py — HTTP 服务器入口

职责：
- 创建并启动 HTTPServer
- URL 路由分发到各模块
- Cookie 认证中间件（未登录重定向到登录页）
- 登录页、退出、首页

路由表：
  GET  /              → 首页（重定向到 /report）
  GET  /login         → 登录页
  POST /login         → 登录表单提交
  GET  /logout        → 退出（清除 session）
  GET  /api/checkall  → 免登录 API 可用性探针页（独立页，需放在 /api/ 通配之前）
  /config*            → config.py
  /report*            → report.py
  /export*            → export.py
"""

import sys
import os
import re
import json
import time
import logging
import urllib.parse
import http.server
import html as _html_mod
import threading
import db
import auth
import branding
import config
import report
import scheduler
import render
import export as export_mod
import api_handler
import api_probe
import audit_db
import audit_page
import file_permissions
import static_cache
from app_config import get_server_config, get_log_config, get_error_log_config, get_audit_db_config, get_trust_xff

# ---------------------------------------------------------------------------
# 配置（从 app_config.json 加载，支持环境变量 HOST / PORT 覆盖）
# ---------------------------------------------------------------------------

HOST, PORT = get_server_config()
_start_time = time.time()

# ---------------------------------------------------------------------------
# 登录页 HTML
# ---------------------------------------------------------------------------
# 公共基础片段（reset / body 字体栈 / fadeUp 关键帧）来自 render._BASE_CSS，
# 与全站页面（render._COMMON_CSS）保持单一来源。

_LOGIN_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SqlReport - 登录</title>
<style>""" + render._BASE_CSS + """</style>
</head>
<body>
<div class="login-box">
  <h1><span class="logo">SR</span> SqlReport</h1>
  <p class="login-subtitle">登录以访问报表工作台</p>
  {error}
  <form method="post" action="/login">
    {next_field}
    <label for="login_username">用户名</label>
    <input type="text" id="login_username" name="username" required autofocus autocomplete="username">
    <label for="login_password">密码</label>
    <input type="password" id="login_password" name="password" required autocomplete="current-password">
    <button type="submit">登录</button>
  </form>
  <p class="login-footer">SqlReport · 报表与 API 工作台</p>
</div>
</body>
</html>"""


def _render_login_page(error: str = "") -> str:
    """渲染登录页，可选显示错误消息"""
    return _render_login_page_ex(error=error)


def _render_login_page_ex(error: str = "", expired: bool = False,
                          next_url: str = "") -> str:
    """渲染登录页（批次3#9 扩展）：过期提示 + hidden next 透传。

    next 仅接受站内绝对路径（/ 开头且非 //），防开放重定向；
    外部 URL 一律忽略（回落默认 /report）。
    """
    if expired:
        notice = ('<div class="notice">会话已过期，请重新登录</div>')
        err_html = (error and f'<div class="error">{error}</div>') or ""
        err_html = notice + err_html
    else:
        err_html = f'<div class="error">{error}</div>' if error else ""
    safe_next = _sanitize_next_url(next_url)
    next_field = (f'<input type="hidden" name="next" value="{_html_mod.escape(safe_next)}">'
                  if safe_next else "")
    return _LOGIN_PAGE.replace("{error}", err_html).replace(
        "{next_field}", next_field)


def _sanitize_next_url(next_url: str) -> str:
    """next 回跳白名单：仅站内绝对路径（批次3#9）。

    拒绝外部 URL、协议相对路径（//）、反斜杠变体；空值返回空串。
    """
    if not next_url or not next_url.startswith("/"):
        return ""
    if next_url.startswith("//") or next_url.startswith("/\\"):
        return ""
    return next_url


def _safe_next_target(next_url: str) -> str:
    """登录成功后的跳转目标：合法 next 或默认 /report。"""
    return _sanitize_next_url(next_url) or "/report"


def _render_error_page(status: int, title: str) -> str:
    """统一错误页模板（spec ux-optimization 批次3#8）。

    所有页面级错误（404/405/400/500）共用：状态码 + 人话标题 + 返回报表页
    导航入口，避免死胡同。异常详情一律只进日志、不进响应体（防信息泄露）。
    """
    return ("""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>""" + str(status) + """ - """ + _html_mod.escape(title) + """</title>
<style>""" + render._BASE_CSS + """</style>
</head>
<body>
<div class="err-box">
  <p class="err-code">""" + str(status) + """</p>
  <p class="err-title">""" + _html_mod.escape(title) + """</p>
  <a class="err-back" href="/report">返回报表页</a>
</div>
</body>
</html>""")


# 内置图标字节（spec ux-optimization 批次6#27b；site-branding 起迁至
# branding.py 统一三模式产出，本别名保留供既有测试与回退引用）
_FAVICON_BYTES = branding.DEFAULT_FAVICON_BYTES


class RouteEntry:
    """路由条目。

    将 URL 路径模式与处理方法绑定，附带认证和数据库需求标记。
    所有路由按 ROUTES 列表的顺序进行匹配，首次匹配优先。
    """

    __slots__ = ("pattern", "method", "needs_auth", "needs_db", "handler")

    def __init__(self, pattern: str, method: str,
                 needs_auth: bool, needs_db: bool, handler: str):
        """
        初始化路由条目。

        Args:
            pattern: URL 路径正则模式（如 r'^/login$'）。
            method: HTTP 方法（GET/POST），'*' 表示任意方法。
            needs_auth: 是否需要用户认证。
            needs_db: 是否需要数据库连接。
            handler: 处理方法名（ReportHandler 的方法名）。
        """
        self.pattern = re.compile(pattern)
        self.method = method
        self.needs_auth = needs_auth
        self.needs_db = needs_db
        self.handler = handler

    def __repr__(self) -> str:
        return (f"Route({self.method} {self.pattern.pattern}, "
                f"auth={self.needs_auth}, db={self.needs_db})")


# 路由表 — 顺序优先，首次匹配即生效
ROUTES = [
    RouteEntry(r"^/favicon\.ico$", "GET", False, False, "_handle_favicon"),
    RouteEntry(r"^/login$", "GET", False, False, "_handle_login_get"),
    RouteEntry(r"^/login$", "POST", False, False, "_handle_login"),
    RouteEntry(r"^/health$", "GET", False, False, "_handle_health"),
    RouteEntry(r"^/?$", "GET", True, False, "_handle_home_redirect"),
    RouteEntry(r"^/logout$", "GET", True, False, "_handle_logout"),
    RouteEntry(r"^/config/api-endpoints$", "GET", True, True, "_handle_config_api_endpoints"),
    RouteEntry(r"^/config/api-endpoints$", "POST", True, True, "_handle_config_api_endpoints"),
    RouteEntry(r"^/config/reports$", "GET", True, True, "_handle_config_reports"),
    RouteEntry(r"^/config/reports/memo-preview$", "POST", True, False, "_handle_config"),
    RouteEntry(r"^/config/api-endpoints/description-preview$", "POST", True, False, "_handle_config"),
    RouteEntry(r"^/config/categories$", "GET", True, True, "_handle_config_categories"),
    RouteEntry(r"^/config/site-branding$", "POST", True, True, "_handle_config_site_branding"),
    RouteEntry(r"^/config($|/)", "*", True, True, "_handle_config"),
    RouteEntry(r"^/quality($|/)", "*", True, True, "_handle_quality"),
    RouteEntry(r"^/report($|/)", "*", True, True, "_handle_report"),
    RouteEntry(r"^/export($|/)", "*", True, True, "_handle_export"),
    # 探针页必须排在 ^/api/ 通配之前，否则会被 API 路由吃掉
    RouteEntry(r"^/api/checkall$", "GET", False, True, "_handle_api_probe"),
    RouteEntry(r"^/api/", "*", False, True, "_handle_api"),
    RouteEntry(r"^/audit($|/)", "*", True, False, "_handle_audit"),
]

# ---------------------------------------------------------------------------
# 白名单静态文件服务（唯一例外，不推广为通用静态服务）
# /static/vendor/<name@version>/<file> — 仅服务 vendor 根目录内文件。
# 资产版本锁 URL，随仓库提交，无鉴权（与 CDN 直出定位一致）。
# ---------------------------------------------------------------------------

_VENDOR_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "static", "vendor")

_VENDOR_STATIC_PREFIX = "/static/vendor/"

# MIME 按扩展名映射（不猜类型，仅白名单扩展名）
_VENDOR_MIME_MAP = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".map": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
}


def _vendor_real_path(rel_path: str) -> str | None:
    """将 /static/vendor/ 后的相对路径规范化为 vendor 根内的绝对路径。

    返回安全的文件绝对路径；相对路径逃出 vendor 根（.. 穿越）返回 None。
    """
    root_real = os.path.realpath(_VENDOR_ROOT)
    candidate = os.path.realpath(os.path.join(root_real, rel_path))
    if candidate != root_real and not candidate.startswith(root_real + os.sep):
        return None
    return candidate


def _vendor_mime_for(path: str) -> str | None:
    """按扩展名返回 MIME，白名单外扩展名返回 None。"""
    ext = os.path.splitext(path)[1].lower()
    return _VENDOR_MIME_MAP.get(ext)


def _scan_routes(path: str, method: str | None = None
                 ) -> tuple[RouteEntry | None, list[str]]:
    """单次遍历路由表，返回 (匹配条目, 该路径允许的方法列表)。

    B8-2：404/405 路径原先要扫两遍 ROUTES（`_match_route` 未命中后
    再调 `_allowed_methods_for_path`）；合并为一次遍历，可观测行为
    （405 的 Allow 头内容与顺序、404/405 分流条件）完全不变。

    Args:
        path: URL 路径。
        method: 请求方法；None 表示只收集该路径允许的方法。

    Returns:
        (匹配的 RouteEntry 或 None, 允许的方法列表)。
    """
    matched: RouteEntry | None = None
    methods: set[str] = set()
    for route in ROUTES:
        if not route.pattern.search(path):
            continue
        if route.method == "*":
            # 通配路由仅实际分发 GET/POST/OPTIONS，其余方法视为不支持
            methods.update(("GET", "POST", "OPTIONS"))
            if matched is None and method in ("GET", "POST", "OPTIONS"):
                matched = route
        else:
            methods.add(route.method)
            if matched is None and method == route.method:
                matched = route
    return matched, sorted(methods, key=_METHOD_ORDER.get)


_METHOD_ORDER = {m: i for i, m in enumerate(
    ("GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"))}


def _match_route(method: str, path: str) -> RouteEntry | None:
    """在路由表中查找匹配的路由条目（薄包装，保留给既有调用方/测试）。"""
    return _scan_routes(path, method)[0]


def _allowed_methods_for_path(path: str) -> list[str]:
    """计算路径允许的 HTTP 方法列表（用于 405 响应 Allow 头；薄包装）。"""
    return _scan_routes(path)[1]


class BodyReadError(Exception):
    """请求体读取/解码失败（客户端请求错误，应返回 400）。"""


# URL 结构保留字符 + 百分号（避免双重编码已编码部分），供 Location 兜底编码使用
_LOCATION_SAFE = "/:?&=@+$#%;,~!*'()[]-._"


def _safe_location(location: str) -> str:
    """确保 Location 头值可被 latin-1 编码（http.server 响应头编码限制）。

    调用方应显式百分号编码（如 flash 消息用 urllib.parse.quote）；此函数仅
    作为兜底：检测到非 ASCII 字符时对整个 Location 做百分号编码（保留 URL
    结构字符），并记录警告提示调用方修复。ASCII 输入原样返回。
    """
    try:
        location.encode("latin-1")
        return location
    except UnicodeEncodeError:
        logging.warning(
            "302 Location 含非 ASCII 字符未编码，自动百分号编码（调用方应显式编码）: %s",
            location)
        return urllib.parse.quote(location, safe=_LOCATION_SAFE)


# ---------------------------------------------------------------------------
# 请求处理器
# ---------------------------------------------------------------------------


class ReportHandler(http.server.BaseHTTPRequestHandler):
    """HTTP 请求处理器

    B6-4：请求读阶段限时（防慢连接无限占线程）。

    为什么是读阶段而不是类属性 ``timeout``：
    ``BaseHTTPRequestHandler.setup()`` 会把 ``self.timeout`` 设到**整个请求
    socket** 上，而 ``wbufsize=0`` 时 ``self.wfile`` 是直接写 socket 的
    ``_SocketWriter``——于是类属性 timeout 同样作用于**响应写**。L2 实测
    （run-logs/b6-4-l2-throttle-20261010.py）在 8 MiB 导出 / 500 KB/s 慢链路下：

    * 类属性 ``timeout=10`` → 服务端 ``TimeoutError``，客户端只收到
      7283712/8388611 字节，**大导出被静默截断**；
    * 本方案（读阶段限时、写阶段取消）→ 同样链路下响应完整
      8388611/8388611 字节。

    故此处只对**请求读取**设限，响应头解析完成后立即取消超时。
    """

    # 请求读阶段超时（秒）。取值依据见 ``setup()`` 注释与 L2 实测报告：
    # 正常客户端发完请求头远快于此值；slowloris 只连不发会被回收。
    REQUEST_READ_TIMEOUT = 30

    def setup(self):
        """B6-4：先按父类建立 connection/rfile/wfile，再只给读阶段设超时。

        注意顺序：``self.connection`` 是父类 ``setup()`` 里才赋值的
        （``self.connection = self.request``），所以必须 ``super().setup()``
        在前，不能先 settimeout。
        """
        super().setup()
        self._arm_read_timeout()

    def _arm_read_timeout(self) -> None:
        """给读阶段武装超时（连接可能已被关闭，忽略异常）。"""
        try:
            self.connection.settimeout(self.REQUEST_READ_TIMEOUT)
        except (AttributeError, OSError, ValueError):
            pass

    def _clear_read_timeout(self) -> None:
        """解除读超时，让响应写不受限（连接可能已空，忽略异常）。"""
        try:
            self.connection.settimeout(None)
        except (AttributeError, OSError, ValueError):
            pass

    def handle_one_request(self):
        """B6-4：每个请求开始前重新武装读超时。

        keep-alive 连接会反复进来，所以必须**每次**重新武装；
        真正的解除发生在 ``parse_request()``（请求头读完、还未派发 do_*）。
        """
        self._arm_read_timeout()
        try:
            return super().handle_one_request()
        finally:
            # 兵底：若在 parse_request 前就失败（如请求行过长/空连接），
            # 也不能把超时留给后续写阶段。
            self._clear_read_timeout()

    def parse_request(self):
        """B6-4：请求行与请求头读完后立即解除超时。

        ⚠️ 为什么在这里而不是 ``handle_one_request`` 的 finally：
        父类 ``handle_one_request()`` 把**读请求**与**调 do_* + flush 响应**
        包在同一个调用里，finally 要等响应写完才执行 —— 等于写阶段仍在
        吃超时，大导出照旧会被静默截断（实测：2s 超时 + 客户端暂停 3s →
        4 MiB 响应只发出 2588672 字节）。
        ``parse_request()`` 是请求头读完、派发 do_* 之前的最后一道钩子，
        在此解除才能让写阶段真正不受限。
        """
        ok = super().parse_request()
        self._clear_read_timeout()
        return ok

    # HTTP 请求日志（日志关闭时静默，开启时写入文件）
    def log_message(self, format, *args):
        logging.info("%s - %s", self.client_address[0], format % args)

    # ---- 路由 ----

    def do_GET(self):
        # 找茬 L1：入口显式复位 _suppress_body——当前 HTTP/1.0 每请求
        # 新建实例无泄漏风险，但未来升 keep-alive 时同连接复用实例，
        # HEAD 标志残留会吞掉后续 GET 的响应体。
        self._suppress_body = False
        self._handle("GET")

    def do_POST(self):
        self._suppress_body = False
        self._handle("POST")

    def do_HEAD(self):
        """HEAD 支持（spec ux-optimization 批次6#27c）：按 GET 路由分发，
        响应头照常返回、仅省略响应体（_write_body 统一拦截）。"""
        self._suppress_body = True
        self._handle("GET")

    def do_OPTIONS(self):
        self._handle("OPTIONS")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def do_PATCH(self):
        self._handle("PATCH")

    def _handle(self, method: str):
        """基于路由表分发请求"""
        self._session_token = None
        # 请求级配置库连接复位（keep-alive 下防止读到上一请求的残留）
        self._req_conn = None
        # 请求级用户名复位（公开页/未登录为 None；认证成功后重新注入）
        render.set_request_user(None)
        parsed = urllib.parse.urlparse(self.path)
        raw_path = parsed.path.rstrip("/") or "/"
        path = urllib.parse.unquote(raw_path)
        query = parsed.query

        # 白名单静态文件服务（路由表之前：仅 /static/vendor/ 前缀走静态，
        # 其余路径零影响；非 GET 返回 405）
        if path.startswith(_VENDOR_STATIC_PREFIX):
            if method != "GET":
                return self._send_html(
                    405, _render_error_page(405, "方法不允许"),
                    {"Allow": "GET"})
            return self._serve_static_vendor(path)

        route, allowed = _scan_routes(path, method)
        if route is None:
            if allowed:
                return self._send_html(
                    405, _render_error_page(405, "方法不允许"),
                    {"Allow": ", ".join(allowed)})
            return self._send_html(
                404, _render_error_page(404, "页面不存在"))

        # B2-1：请求内复用——连拿一次，认证段与 handler 段共用
        self._req_conn = db.get_config_db() if route.needs_db else None
        if route.needs_auth and not self._authenticate():
            # 认证失败会 send_redirect 并 return —— 必须先把连接还回去，否则泄漏
            if self._req_conn is not None:
                self._req_conn.close()
                self._req_conn = None
            return

        if route.needs_db:
            conn = self._req_conn
            try:
                getattr(self, route.handler)(method, path, query, conn)
            except BodyReadError as e:
                logging.warning("请求体读取失败: %s", e)
                self._send_html(400, _render_error_page(
                    400, "请求无效"), {"Content-Type": "text/html; charset=utf-8"})
            except Exception as e:
                logging.error("未捕获异常: %s", e, exc_info=True)
                # 异常详情只进日志，不进响应体（批次3#8 防信息泄露）
                self._send_html(500, _render_error_page(500, "服务器内部错误"))
            finally:
                conn.close()
        else:
            try:
                getattr(self, route.handler)(method, path, query, None)
            except BodyReadError as e:
                logging.warning("请求体读取失败: %s", e)
                self._send_html(400, _render_error_page(
                    400, "请求无效"), {"Content-Type": "text/html; charset=utf-8"})
            except Exception as e:
                logging.error("未捕获异常: %s", e, exc_info=True)
                self._send_html(500, _render_error_page(500, "服务器内部错误"))

    # ---- 认证 ----

    def _authenticate(self) -> bool:
        """检查 session cookie，未认证则重定向到登录页。

        批次3#9：携带 next=<原路径> 与 expired=1，登录成功后回到原页面
        （POST 表单数据无法恢复——零框架边界，至少不迷路）。
        """
        cookie_header = self.headers.get("Cookie", "")
        cookies = auth.parse_cookie(cookie_header)
        token = cookies.get("session_id")
        user = auth.get_session_user(token) if token else None
        if user is None:
            # 全量编码（safe=""）：路径内含 & 的 query 不会被外层参数截断
            target = urllib.parse.quote((self.path or "/"), safe="")
            self._send_redirect(f"/login?expired=1&next={target}")
            return False
        # 滑动过期：刷新 session 时间戳 + 下行 cookie Max-Age
        # B2-1：复用本请求已借出的连接（None 时 refresh_session 自建并自关）
        _auth_conn = getattr(self, "_req_conn", None)
        auth.refresh_session(token, conn=_auth_conn)
        self._session_token = token
        # 注入当前登录用户名，供侧栏账户区等渲染层读取
        render.set_request_user(user)
        return True

    def _get_current_user(self) -> str | None:
        """从 cookie 中获取当前登录用户名。"""
        cookie_header = self.headers.get("Cookie", "")
        cookies = auth.parse_cookie(cookie_header)
        token = cookies.get("session_id")
        return auth.get_session_user(token) if token else None

    def _handle_login_get(self, method, path, query, conn=None):
        """显示登录页。

        批次3#9：query 带 expired=1 时显示会话过期提示；
        next 参数经白名单校验后以 hidden 字段透传给 POST /login。
        """
        qs = urllib.parse.parse_qs(query or "", keep_blank_values=True)
        expired = qs.get("expired", [""])[0] == "1"
        next_url = qs.get("next", [""])[0]
        self._send_html(200, _render_login_page_ex(
            expired=expired, next_url=next_url))

    def _handle_home_redirect(self, method, path, query, conn=None):
        """首页重定向到 /report"""
        self._send_redirect("/report")

    def _handle_health(self, method, path, query, conn=None):
        """健康检查端点，返回 JSON 状态"""
        uptime = int(time.time() - _start_time)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self._write_body(json.dumps({
            "status": "ok",
            "uptime": uptime,
        }).encode("utf-8"))

    def _handle_api_probe(self, method, path, query, conn=None):
        """免登录 API 探针页：服务端注入启用接口清单，浏览器端串行只读探测。"""
        body = api_probe.build_page(conn)
        self._send_html(200, body)

    def _handle_login(self, method=None, path=None, query=None, conn=None):
        """处理登录表单提交。

        批次3#11：被限流的用户名直接返回提示页（模糊措辞，不透露账号
        是否存在），不再触达用户查询与密码校验。
        批次3#9：登录成功后跳转表单携带的 next（站内路径白名单校验）。
        """
        form_body = self._read_body()
        data = urllib.parse.parse_qs(form_body, keep_blank_values=True)
        username = data.get("username", [""])[0]
        password = data.get("password", [""])[0]
        next_url = data.get("next", [""])[0]

        if auth.is_login_blocked(username):
            auth._record_auth_event(username, "login_throttled")
            self._send_html(200, _render_login_page(
                "尝试过于频繁，请稍后再试"))
            return

        conn = db.get_config_db()
        try:
            user = db.get_user(conn, username)
            if user and auth.verify_password(password, user["password_hash"]):
                token = auth.create_session(username)
                auth.clear_login_failures(username)
                auth._record_auth_event(username, "login")
                self._session_token = token
                self._send_redirect(_safe_next_target(next_url))
                return
        finally:
            conn.close()

        # 登录失败
        auth.register_login_failure(username)
        auth._record_auth_event(username, "login_failed")
        self._send_html(200, _render_login_page("用户名或密码错误"))

    def _handle_logout(self, method=None, path=None, query=None, conn=None):
        """处理退出"""
        cookie_header = self.headers.get("Cookie", "")
        cookies = auth.parse_cookie(cookie_header)
        token = cookies.get("session_id")
        current_user = self._get_current_user()
        if current_user:
            auth._record_auth_event(current_user, "logout")
        if token:
            auth.remove_session(token)
        self.send_response(302)
        self.send_header("Location", "/login")
        self.send_header("Set-Cookie", auth.make_expire_cookie_header())
        self.end_headers()

    # ---- 各功能路由 ----

    def _handle_config_api_endpoints(self, method: str, path: str, query: str, conn):
        """API 端点独立管理页"""
        form_body = self._read_body() if method == "POST" else None
        session_user = self._get_current_user()
        code, body, headers = config.handle_api_endpoints_request(
            conn, method, path, query, form_body, session_user=session_user)
        self._log_web_access(path, method, code, request_body=form_body)
        if code == 302:
            self._send_redirect(body)
        else:
            self._send_html(code, body, headers)

    def _handle_config_reports(self, method: str, path: str, query: str, conn):
        """报表管理独立页（/config/reports）"""
        qs = urllib.parse.parse_qs(query, keep_blank_values=True)
        flash = qs.get("flash", [None])[0]
        body = config.render_reports_page(conn, flash)
        self._log_web_access(path, method, 200)
        self._send_html(200, body, {})

    def _handle_config_categories(self, method: str, path: str, query: str, conn):
        """分类管理已并入报表管理页（/config/reports），旧地址重定向兼容"""
        self._log_web_access(path, method, 302)
        self._send_redirect("/config/reports")

    def _handle_config_site_branding(self, method: str, path: str, query: str, conn):
        """站点标识保存（spec site-branding）：表单 POST → 整单校验落库 →
        重定向回 /config。审计由 handle_site_branding_save 内部记录前后快照，
        web 访问日志不记原始 body（自定义图片为 base64 大对象）——必须显式
        传空串：None 会触发 _read_body 惰性重读已耗尽的流而挂死请求。"""
        form_body = self._read_body() if method == "POST" else None
        session_user = self._get_current_user()
        code, body, headers = config.handle_site_branding_save(
            form_body, session_user=session_user)
        self._log_web_access(path, method, code, request_body="")
        if code == 302:
            self._send_redirect(body)
        else:
            self._send_html(code, body, headers)

    def _handle_config(self, method: str, path: str, query: str, conn):
        """委托给 config.py，使用 _handle() 传入的共享连接"""
        form_body = self._read_body() if method == "POST" else None
        session_user = self._get_current_user()
        code, body, headers = config.handle_request(conn, method, path, query, form_body, session_user=session_user)
        self._log_web_access(path, method, code,
                             request_body=form_body)

        if code == 302:
            self._send_redirect(body)
        else:
            self._send_html(code, body, headers)

    def _handle_quality(self, method: str, path: str, query: str, conn):
        """委托给 quality_page.py（报表质量检测中心）。"""
        import quality_page
        form_body = self._read_body() if method == "POST" else None
        session_user = self._get_current_user()
        code, body, headers = quality_page.handle_request(
            conn, method, path, query, form_body, session_user=session_user)
        self._log_web_access(path, method, code, request_body=form_body)
        if code == 302:
            self._send_redirect(body)
        else:
            self._send_html(code, body, headers)

    def _handle_report(self, method: str, path: str, query: str, conn):
        """委托给 report.py，使用 _handle() 传入的共享连接"""
        form_body = self._read_body() if method == "POST" else None
        code, body, headers = report.handle_request(conn, method, path, query, form_body)
        self._log_web_access(path, method, code,
                             request_body=form_body)

        if code == 302:
            self._send_redirect(body)
        else:
            self._send_html(code, body, headers)

    def _handle_export(self, method: str, path: str, query: str, conn):
        """委托给 export.py，使用 _handle() 传入的共享连接。

        批次3#8：非 200 的错误分支（404 报表不存在 / 403 写拒绝等）
        收口为统一 HTML 错误页——导出消费者是人（浏览器下载），
        纯文本错误既难看又无返回入口。
        """
        code, body, headers = export_mod.handle_export(conn, query)
        if code != 200:
            params = urllib.parse.parse_qs(query, keep_blank_values=True)
            target = (params.get("target", ["file"])[0] or "file").strip().lower()
            if target in ("table", "text"):
                # 剪贴板出口由前端 fetch 发起：回纯文本文案，HTML 错误页会污染复制流程
                text = body if isinstance(body, str) else str(body)
                self.send_response(code)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self._write_body(text.encode("utf-8"))
                return
            self._send_html(code, _render_error_page(code, "导出失败"))
            return

        self.send_response(code)
        for key, val in headers.items():
            self.send_header(key, val)
        self.end_headers()
        if isinstance(body, bytes):
            self._write_body(body)
        else:
            self._write_body(body.encode("utf-8"))

    def _handle_api(self, method: str, path: str, query: str, conn=None):
        """
        处理 API 请求（不需要 session 认证，使用 API Key 鉴权）。

        调用 api_handler.handle_api_request 时传入 conn，
        由调用方管理连接生命周期。
        """
        query_params = urllib.parse.parse_qs(query, keep_blank_values=True)
        try:
            body = self._read_body() if method == "POST" else ""
        except BodyReadError as e:
            self._send_html(400, f"请求体读取失败: {e}",
                            {"Content-Type": "text/plain; charset=utf-8"})
            return

        client_ip = _get_client_ip(self.headers, self.client_address)
        start = time.time()
        status, resp_body, resp_headers = api_handler.handle_api_request(
            conn=conn,
            path=path,
            method=method,
            headers=dict(self.headers),
            body=body,
            query_params=query_params,
            client_ip=client_ip,
        )
        duration_ms = int((time.time() - start) * 1000)

        # 记录 API 审计日志（与 _log_api_call 共用，内联块语义一致）
        api_key = query_params.get("api_key", [""])[0] or ""
        if not api_key:
            auth_header = dict(self.headers).get("Authorization", "")
            api_key = auth.extract_bearer_token(auth_header) or ""
        self._log_api_call(path, method, status, api_key=api_key,
                           duration_ms=duration_ms,
                           request_body=body if method == "POST" else "")

        self.send_response(status)
        found_content_type = False
        for key, val in resp_headers.items():
            self.send_header(key, val)
            if key.lower() == "content-type":
                found_content_type = True
        if not found_content_type:
            self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        # 客户端断开由 _write_body 统一静默处理（常见于全量输出等大响应）
        if isinstance(resp_body, str):
            self._write_body(resp_body.encode("utf-8"))
        elif isinstance(resp_body, bytes):
            self._write_body(resp_body)
        else:
            self._write_body(str(resp_body).encode("utf-8"))

    # ---- 辅助方法 ----

    def _write_body(self, payload: bytes):
        """写出响应体（spec ux-optimization 批次6#27c）。

        HEAD 请求（_suppress_body=True）时仅发送头、跳过 body；
        客户端断开（BrokenPipe/ConnectionReset）静默放弃。
        """
        if getattr(self, "_suppress_body", False):
            return
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle_favicon(self, method, path, query, conn=None):
        """favicon 三模式动态服务（spec site-branding）：default 内置 /
        color 动态生成 / custom 上传图片，任何异常回退内置；公开无认证。
        Cache-Control no-cache（修订 M13：协商缓存——服务端有进程内缓存，
        成本可忽略；保存后刷新立即生效，不再容忍 5 分钟浏览器强缓存窗口）。"""
        payload = branding.resolve_favicon_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "image/x-icon")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self._write_body(payload)

    def _write_audit_log(self, *, log_type, session_user, action, entity_type,
                         entity_name, http_method, http_path, http_status,
                         duration_ms, ip_address, request_body):
        """统一写入审计日志（get_audit_db → insert_audit_log → close）。

        页面访问（_log_web_access）与 API 调用（_log_api_call）共用的
        写入链路；request_body 为 None 时按 POST 惰性读取；异常静默吞掉，
        避免审计失败影响业务处理。
        """
        try:
            audit_conn = audit_db.get_audit_db()
            try:
                if request_body is None:
                    request_body = self._read_body() if http_method == "POST" else ""
                audit_db.insert_audit_log(
                    audit_conn,
                    type=log_type,
                    session_user=session_user,
                    action=action,
                    entity_type=entity_type,
                    entity_name=entity_name,
                    http_method=http_method,
                    http_path=http_path,
                    http_status=http_status,
                    duration_ms=duration_ms,
                    ip_address=ip_address,
                    request_body=request_body,
                )
            finally:
                audit_conn.close()
        except Exception:
            pass

    def _log_web_access(self, path: str, method: str, status: int,
                        duration_ms: int = 0, request_body: str = None):
        """记录页面访问（web_access 类型）到审计日志。

        参数:
            request_body: 外部传入已读取的请求体。
                          为 None 时尝试通过 _read_body() 读取（注意：
                          只能在流未被消耗时使用）。
        """
        user = self._get_current_user()
        if not user:
            return
        self._write_audit_log(
            log_type="web_access",
            session_user=user,
            action="page_view",
            entity_type="page",
            entity_name=path,
            http_method=method,
            http_path=path,
            http_status=status,
            duration_ms=duration_ms,
            ip_address=_get_client_ip(self.headers, self.client_address),
            request_body=request_body,
        )

    def _log_api_call(self, path: str, method: str, status: int,
                      api_key: str = "", duration_ms: int = 0,
                      request_body: str = None):
        """记录 API 调用（api 类型）到审计日志。"""
        self._write_audit_log(
            log_type="api",
            session_user=f"api_key:{api_key}" if api_key else "anonymous",
            action="api_call",
            entity_type="api_endpoint",
            entity_name=path,
            http_method=method,
            http_path=path,
            http_status=status,
            duration_ms=duration_ms,
            ip_address=_get_client_ip(self.headers, self.client_address),
            request_body=request_body,
        )

    def _handle_audit(self, method: str, path: str, query: str, conn=None):
        """委托给 audit_page.py，使用 _handle() 传入的共享连接"""
        form_body = self._read_body() if method == "POST" else None
        code, body, headers = audit_page.handle_audit_request(
            method, query, form_body)
        self._log_web_access(path, method, code, request_body=form_body)

        if code == 302:
            self._send_redirect(body)
            return
        if isinstance(body, bytes):
            self.send_response(code)
            for key, val in headers.items():
                self.send_header(key, val)
            self.end_headers()
            self._write_body(body)
        else:
            self._send_html(code, body, headers)

    def _read_body(self) -> str:
        """读取 POST 请求体；读取或解码失败时抛出 BodyReadError。"""
        try:
            length = int(self.headers.get("Content-Length", 0))
        except (ValueError, TypeError):
            raise BodyReadError("无效的 Content-Length")
        if length > 0:
            try:
                return self.rfile.read(length).decode("utf-8")
            except (UnicodeDecodeError, ValueError, OSError) as e:
                raise BodyReadError(f"请求体读取失败: {e}") from e
        return ""

    def _serve_static_vendor(self, path: str):
        """服务 /static/vendor/ 下的白名单静态文件（版本锁 URL，无鉴权）。

        路径穿越/白名单外扩展名/文件缺失 → 404。响应带 immutable
        Cache-Control（资产 URL 锁定版本，首次加载后零请求）。
        """
        rel_path = path[len(_VENDOR_STATIC_PREFIX):]
        real = _vendor_real_path(rel_path)
        mime = _vendor_mime_for(rel_path)
        if real is None or mime is None:
            return self._send_html(404, "<h1>404 — 页面不存在</h1>")
        if not os.path.isfile(real):
            return self._send_html(404, "<h1>404 — 页面不存在</h1>")
        try:
            with open(real, "rb") as f:
                payload = f.read()
        except OSError:
            return self._send_html(404, "<h1>404 — 页面不存在</h1>")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self._write_body(payload)

    def _send_html(self, status: int, body: str, extra_headers: dict = None):
        """发送 HTML 响应

        extra_headers 中的 Content-Type 可覆盖默认 text/html（如真实数据
        预览返回 JSON），调用方自行保证 body 编码与之匹配。
        """
        extra_headers = extra_headers or {}
        self.send_response(status)
        self.send_header("Content-Type",
                         extra_headers.get("Content-Type", "text/html; charset=utf-8"))
        # HTML 是动态 + 会话相关的：禁缓存，保证刷新（甚至返回本页）一定拿到最新内联 JS。
        # 历史教训：修复已上线，但用户标签页仍执行旧的内联脚本 → 表现为「功能坏了」。
        # 静态资产走 /static/vendor（内容哈希 + immutable），不受此影响。
        self.send_header("Cache-Control", "no-store, must-revalidate")
        if self._session_token:
            self.send_header("Set-Cookie", auth.make_set_cookie_header(self._session_token))
        for k, v in extra_headers.items():
            if k.lower() != "content-type":
                self.send_header(k, v)
        self.end_headers()
        self._write_body(body.encode("utf-8"))

    def _send_redirect(self, location: str):
        """发送 302 重定向"""
        self.send_response(302)
        self.send_header("Location", _safe_location(location))
        if self._session_token:
            self.send_header("Set-Cookie", auth.make_set_cookie_header(self._session_token))
        self.end_headers()


# ---------------------------------------------------------------------------
# 代理辅助函数
# ---------------------------------------------------------------------------


def _get_client_ip(headers, client_address) -> str:
    """
    获取客户端 IP。

    默认取 socket 对端地址（client_address[0]）；仅当 server.trust_xff
    配置开启时才信任 X-Forwarded-For 首 IP。X-Forwarded-For 可由客户端
    直接伪造，未置于可信代理之后时无条件信任存在 IP 伪造风险。
    """
    if not get_trust_xff():
        return client_address[0]
    xff = headers.get("X-Forwarded-For", "")
    if xff:
        ips = [ip.strip() for ip in xff.split(",")]
        if ips:
            return ips[0]
    return client_address[0]


# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------


def setup_logging():
    """根据 app_config.json 配置初始化日志系统。"""
    enabled, log_path = get_log_config()
    if not enabled:
        logging.basicConfig(level=logging.WARNING, force=True)
    else:
        log_dir = os.path.dirname(log_path)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)

        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
            filename=log_path,
            filemode="a",
            force=True,
        )
        logging.info("日志系统已初始化，文件: %s", os.path.abspath(log_path))

    error_log_cfg = get_error_log_config()
    if error_log_cfg["enable"]:
        error_handler = logging.FileHandler(error_log_cfg["path"], encoding="utf-8")
        error_handler.setLevel(logging.WARNING)
        error_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logging.getLogger().addHandler(error_handler)


# ---------------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------------


def main():
    setup_logging()
    # 公共 CSS/JS 外链化预热（spec ux-optimization 批次6#28）：
    # 启动时按内容 hash 写入 static/vendor/self@{hash8}/，页头/页尾输出
    # 版本锁外链；写入失败时渲染层自动回退内联，功能不降级。
    try:
        asset_urls = render.ensure_common_assets()
        if asset_urls:
            logging.info("公共静态资产已就绪: %s", asset_urls[0])
        else:
            logging.warning("公共静态资产写入失败，公共 CSS/JS 回退内联模式")
    except Exception as e:
        logging.warning("公共静态资产生成异常（回退内联）: %s", e)
    # 初始化运行时文件权限（仅 static_cache 缓存落点 {dir}/api）：
    # 启动时对缓存目录树整树刷新属主/权限，覆盖历史遗留 root:root 文件。
    # 以 {dir}/api 为起点而非 {dir}：dir 可能指向包含其他程序的目录，
    # 权限调整不得波及缓存之外的内容。
    if file_permissions.load_permissions():
        cache_root = static_cache.permissions_root()
        file_permissions.refresh_tree(cache_root)
    try:
        # 初始化配置数据库
        conn = db.get_config_db()
        try:
            db.init_db(conn)

            # 自动创建默认管理员（仅首次启动）
            if not db.get_all_users(conn):
                pw_hash = auth.hash_password("admin123")
                db.add_user(conn, "admin", pw_hash)
                logging.info("首次启动检测：默认管理员已创建")
                logging.info("  用户名: admin")
                logging.info("  密  码: admin123")
                logging.warning("  ⚠️  请尽快登录 /config 修改密码")
        finally:
            conn.close()

        # 质量检测：重启后把残留 running 运行标记为 interrupted
        try:
            import quality_store
            changed = quality_store.mark_interrupted()
            if changed:
                logging.info("已标记 %d 个被中断的质量检测运行", changed)
        except Exception as e:
            logging.warning("质量检测残留运行标记失败: %s", e)

        # 初始化审计数据库
        try:
            audit_conn = audit_db.get_audit_db()
            try:
                audit_db.init_audit_db(audit_conn)
                logging.info("审计数据库已初始化")
            finally:
                audit_conn.close()
        except Exception as e:
            logging.warning("审计数据库初始化失败: %s", e)

        # 从 SQLite 恢复 session（使重启后用户无需重新登录）
        auth.load_sessions()

        # 启动时清理过期审计日志
        audit_config = get_audit_db_config()
        if audit_config.get("retention_days", 0) > 0:
            try:
                audit_conn = audit_db.get_audit_db()
                try:
                    deleted = audit_db.rotate_audit_logs(audit_conn, audit_config["retention_days"])
                    if deleted > 0:
                        logging.info("启动时自动清理了 %d 条过期审计日志", deleted)
                finally:
                    audit_conn.close()
            except Exception as e:
                logging.warning("启动时审计日志轮转失败: %s", e)
    except KeyboardInterrupt:
        logging.info("启动被用户中断")
        sys.exit(0)

    # 创建 HTTP 服务器（允许地址重用，避免 Ctrl+Z 暂停后端口仍被占用）
    http.server.ThreadingHTTPServer.allow_reuse_address = True
    try:
        server = http.server.ThreadingHTTPServer((HOST, PORT), ReportHandler)
    except OSError as e:
        if e.errno == 98:  # Address already in use
            # 尝试自动清理占用端口的旧进程
            import subprocess
            try:
                subprocess.run(
                    ["fuser", "-k", f"{PORT}/tcp"],
                    capture_output=True, timeout=5
                )
                logging.info("已清理端口 %s，重新绑定...", PORT)
                server = http.server.ThreadingHTTPServer((HOST, PORT), ReportHandler)
            except Exception:
                logging.error("端口 %s 已被占用", PORT)
                logging.error("请手动执行: fuser -k %s/tcp", PORT)
                logging.error("或: kill -9 $(lsof -ti:%s)", PORT)
                sys.exit(1)
        else:
            raise

    logging.info("服务器已启动: http://%s:%s", HOST, PORT)
    logging.info("按 Ctrl+C 停止服务器")

    # 启动报表调度器（全局开关 scheduler.enable，默认停用；scheduler T3/T4）：
    # 必须在 HTTP 服务就绪后启动——保活/定时执行经 execute_report 走内部
    # 调用路径，但启动扫描的 misfire 补跑依赖已初始化的配置库与连接池。
    try:
        _sched_cfg = scheduler.get_scheduler_config()
        if scheduler.start_scheduler_from_config():
            logging.info("报表调度器已启动（tick=%ss, workers=%s）",
                         _sched_cfg["tick_seconds"], _sched_cfg["workers"])
    except Exception as e:
        logging.warning("报表调度器启动失败（不影响 Web 服务）: %s", e)

    # 在守护线程中运行 serve_forever，主线程用 join(timeout) 轮询，
    # 确保 Ctrl+C 能立即中断，不会因为 select() 阻塞而延迟
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    try:
        while server_thread.is_alive():
            server_thread.join(timeout=1)
    except KeyboardInterrupt:
        logging.info("正在关闭服务器...")
        # 停止调度器并等待在途任务收尾（B17 生命周期）
        try:
            scheduler.shutdown_scheduler()
        except Exception:
            pass
        # 关闭 socket 迫使 serve_forever 退出，避免 shutdown 阻塞
        try:
            server.shutdown()
        except KeyboardInterrupt:
            # 第二次 Ctrl+C 可能在 shutdown 阻塞期间发生
            pass
        server.server_close()
        logging.info("服务器已关闭")


if __name__ == "__main__":
    main()
