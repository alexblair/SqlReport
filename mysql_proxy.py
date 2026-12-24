"""MySQL 连接代理支持（HTTP CONNECT / SOCKS5）。

背景：部分 MySQL 数据源只能经由代理访问。连接池表单支持勾选「使用代理」，
并可单独配置代理类型、主机、端口、用户名、密码；连接建立时先与代理握手，
再把底层 TCP 套接字交给 mysql-connector-python 完成 MySQL 协议握手。

实现只使用 Python 标准库（socket/base64/struct/ipaddress）：
- HTTP 代理：发送 `CONNECT host:port HTTP/1.1`，可选 Basic 认证；
- SOCKS5 代理：支持无认证与用户名/密码（RFC 1929）认证，目标地址支持
  IPv4 / IPv6 / 域名（域名交给代理解析，避免本地 DNS 不可达）。

注意：mysql.connector 的 C 扩展连接不支持替换底层 socket，因此走代理的连接
固定使用纯 Python `MySQLConnection` 并替换其 `_get_connection()`；
未启用代理的路径保持原有 `mysql.connector.connect(...)` 调用不变。
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import os
import socket
import struct

PROXY_TYPE_HTTP = "http"
PROXY_TYPE_SOCKS5 = "socks5"
PROXY_TYPES = (PROXY_TYPE_HTTP, PROXY_TYPE_SOCKS5)
PROXY_TYPE_LABELS = {
    PROXY_TYPE_HTTP: "HTTP",
    PROXY_TYPE_SOCKS5: "SOCKS5",
}

# 代理字段（连接池 / app_config 条目使用同一组键）
PROXY_FIELD_NAMES = (
    "proxy_enabled",
    "proxy_type",
    "proxy_host",
    "proxy_port",
    "proxy_user",
    "proxy_password",
)

DEFAULT_PROXY_TIMEOUT = 10


class ProxyError(Exception):
    """代理连接/握手失败（消息为可直接展示给用户的简体中文）。"""


def _to_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _to_port(value) -> int:
    try:
        return int(str(value).strip()) if value not in (None, "") else 0
    except (TypeError, ValueError):
        return 0


def normalize_proxy_type(value) -> str:
    raw = str(value or "").strip().lower()
    if raw in ("socks5", "socks5h", "socks"):
        return PROXY_TYPE_SOCKS5
    return PROXY_TYPE_HTTP


def proxy_config_from_dict(cfg: dict | None) -> dict:
    """从连接池/配置字典提取标准化代理配置（永不抛异常）。

    同时接受已标准化的 {enabled,type,host,port,user,password} 字典，
    便于 open_proxy_tunnel / test_proxy 内部透传而不会二次归一后丢字段。
    """
    cfg = cfg or {}
    if "proxy_enabled" not in cfg and "enabled" in cfg and "type" in cfg:
        return {
            "enabled": _to_bool(cfg.get("enabled")),
            "type": normalize_proxy_type(cfg.get("type")),
            "host": str(cfg.get("host") or "").strip(),
            "port": _to_port(cfg.get("port")),
            "user": str(cfg.get("user") or "").strip(),
            "password": "" if cfg.get("password") is None else str(cfg.get("password")),
        }
    return {
        "enabled": _to_bool(cfg.get("proxy_enabled", 0)),
        "type": normalize_proxy_type(cfg.get("proxy_type")),
        "host": str(cfg.get("proxy_host") or "").strip(),
        "port": _to_port(cfg.get("proxy_port")),
        "user": str(cfg.get("proxy_user") or "").strip(),
        "password": "" if cfg.get("proxy_password") is None else str(cfg.get("proxy_password")),
    }


def proxy_config_from_row(row: dict | None) -> dict:
    """集中代理记录（proxies 表行）→ 标准化代理配置（默认启用）。"""
    row = row or {}
    return {
        "enabled": True,
        "type": normalize_proxy_type(row.get("proxy_type")),
        "host": str(row.get("proxy_host") or "").strip(),
        "port": _to_port(row.get("proxy_port")),
        "user": str(row.get("proxy_user") or "").strip(),
        "password": "" if row.get("proxy_password") is None else str(row.get("proxy_password")),
    }


def is_proxy_enabled(cfg: dict | None) -> bool:
    return bool(proxy_config_from_dict(cfg)["enabled"])


def proxy_config_error(proxy: dict | None) -> str | None:
    """校验标准化代理配置；合法返回 None，否则返回中文错误说明。"""
    p = proxy or {}
    if not p.get("enabled"):
        return None
    ptype = p.get("type")
    if ptype not in PROXY_TYPES:
        return f"不支持的代理类型：{ptype}（仅支持 HTTP / SOCKS5）"
    host = str(p.get("host") or "").strip()
    if not host:
        return "启用代理时必须填写代理主机地址"
    if any(ch in host for ch in "\r\n"):
        return "代理主机地址不能包含换行符"
    port = p.get("port")
    if not isinstance(port, int) or port < 1 or port > 65535:
        return "代理端口必须是 1-65535 的整数"
    user = str(p.get("user") or "")
    password = str(p.get("password") or "")
    if ptype == PROXY_TYPE_SOCKS5:
        if password and not user:
            return "SOCKS5 代理配置了密码时必须填写代理用户名"
        if user and len(user.encode("utf-8")) > 255:
            return "SOCKS5 代理用户名不能超过 255 字节"
        if len(password.encode("utf-8")) > 255:
            return "SOCKS5 代理密码不能超过 255 字节"
    if any(ch in user for ch in "\r\n") or any(ch in password for ch in "\r\n"):
        return "代理用户名/密码不能包含换行符"
    return None


def proxy_signature(cfg: dict | None) -> tuple:
    """连接池分组键用的代理签名：任何影响出口与认证的字段变化都必须分池。

    未启用代理返回 (0,)；密码只保存 sha256 摘要，避免在进程级池键中多留明文。
    """
    p = proxy_config_from_dict(cfg)
    if not p["enabled"]:
        return (0,)
    pw_digest = (hashlib.sha256(p["password"].encode("utf-8")).hexdigest()
                 if p["password"] else "")
    return (1, p["type"], p["host"], p["port"], p["user"], pw_digest)


def _safe_close(sock) -> None:
    try:
        sock.close()
    except Exception:
        pass


def _recv_exact(sock, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except (socket.timeout, TimeoutError) as err:
            raise ProxyError("等待代理响应超时") from err
        except OSError as err:
            raise ProxyError(f"读取代理响应失败：{err}") from err
        if not chunk:
            raise ProxyError("代理提前关闭了连接")
        buf.extend(chunk)
    return bytes(buf)


def _recv_http_headers(sock, max_bytes: int = 65536) -> bytes:
    """逐字节读取 HTTP 响应头直到空行。

    不能一次 recv(4096)：代理可能在 200 响应头之后立即转发 MySQL 握手包，
    多读的字节会被丢弃且无法退回 socket。
    """
    buf = bytearray()
    while not buf.endswith(b"\r\n\r\n"):
        if len(buf) >= max_bytes:
            raise ProxyError("代理返回的 HTTP 响应头过大或格式无效")
        try:
            ch = sock.recv(1)
        except (socket.timeout, TimeoutError) as err:
            raise ProxyError("等待代理响应超时") from err
        except OSError as err:
            raise ProxyError(f"读取代理响应失败：{err}") from err
        if not ch:
            raise ProxyError("代理提前关闭了连接")
        buf.extend(ch)
    return bytes(buf)


def _authority(host: str, port: int) -> str:
    host = host.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if ":" in host:
        return f"[{host}]:{port}"
    return f"{host}:{port}"


def _http_connect(sock, target_host: str, target_port: int, p: dict) -> None:
    authority = _authority(target_host, target_port)
    lines = [
        f"CONNECT {authority} HTTP/1.1",
        f"Host: {authority}",
        "Proxy-Connection: keep-alive",
        "User-Agent: SqlReport",
    ]
    if p["user"] or p["password"]:
        token = base64.b64encode(
            f"{p['user']}:{p['password']}".encode("utf-8")).decode("ascii")
        lines.append(f"Proxy-Authorization: Basic {token}")
    request = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
    try:
        sock.sendall(request)
    except OSError as err:
        raise ProxyError(f"向 HTTP 代理发送 CONNECT 请求失败：{err}") from err
    header = _recv_http_headers(sock)
    first_line = header.split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
    parts = first_line.split(" ", 2)
    if len(parts) < 2 or not parts[0].upper().startswith("HTTP/"):
        raise ProxyError(f"代理返回了无法识别的 HTTP 响应：{first_line[:120]}")
    try:
        code = int(parts[1])
    except ValueError as err:
        raise ProxyError(f"代理返回了无法识别的 HTTP 状态码：{first_line[:120]}") from err
    if code == 200:
        return
    if code == 407:
        raise ProxyError("HTTP 代理认证失败（407）——请检查代理用户名和密码")
    if code == 403:
        raise ProxyError("HTTP 代理拒绝建立隧道（403）——请检查代理访问策略或目标白名单")
    if code in (502, 503, 504):
        raise ProxyError(
            f"HTTP 代理无法连接目标 {target_host}:{target_port}（{code}）")
    raise ProxyError(f"HTTP 代理拒绝建立隧道（{first_line[:120]}）")


_SOCKS5_REPLY_ERRORS = {
    1: "SOCKS5 代理内部错误（回复码 1）",
    2: "SOCKS5 代理规则不允许连接目标（回复码 2）",
    3: "SOCKS5 代理所在网络不可达（回复码 3）",
    4: "SOCKS5 代理无法连接目标主机（回复码 4）",
    5: "目标主机拒绝连接（回复码 5）",
    6: "SOCKS5 代理连接目标超时（回复码 6）",
    7: "SOCKS5 代理不支持 CONNECT 命令（回复码 7）",
    8: "SOCKS5 代理不支持目标地址类型（回复码 8）",
}


def _socks5_target_addr(target_host: str) -> bytes:
    host = target_host.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:
            raw = host.encode("idna")
        except UnicodeError:
            raw = host.encode("utf-8")
        if not raw or len(raw) > 255:
            raise ProxyError("目标主机名长度必须在 1-255 字节之间（SOCKS5）")
        return b"\x03" + bytes([len(raw)]) + raw
    if ip.version == 4:
        return b"\x01" + ip.packed
    return b"\x04" + ip.packed


def _socks5_handshake(sock, p: dict) -> None:
    """SOCKS5 方法协商 + 用户名/密码认证（不发送 CONNECT）。"""
    user_b = p["user"].encode("utf-8")
    pass_b = p["password"].encode("utf-8")
    # 有账号时同时提供「无认证 + 用户名密码」，由代理选择；代理要求认证时会选 0x02
    methods = [0x00, 0x02] if p["user"] else [0x00]
    try:
        sock.sendall(b"\x05" + bytes([len(methods)]) + bytes(methods))
    except OSError as err:
        raise ProxyError(f"向 SOCKS5 代理发送握手失败：{err}") from err
    ver, method = _recv_exact(sock, 2)
    if ver != 5:
        raise ProxyError("代理返回了无效的 SOCKS5 响应（版本不符）")
    if method == 0xFF:
        if p["user"]:
            raise ProxyError("SOCKS5 代理不接受当前认证方式")
        raise ProxyError("SOCKS5 代理要求用户名/密码认证，但未配置代理账号")
    if method == 0x02:
        if not p["user"]:
            raise ProxyError("SOCKS5 代理要求用户名/密码认证，但未配置代理账号")
        if not (1 <= len(user_b) <= 255):
            raise ProxyError("SOCKS5 代理用户名长度必须在 1-255 字节之间")
        if len(pass_b) > 255:
            raise ProxyError("SOCKS5 代理密码不能超过 255 字节")
        try:
            sock.sendall(b"\x01" + bytes([len(user_b)]) + user_b
                         + bytes([len(pass_b)]) + pass_b)
        except OSError as err:
            raise ProxyError(f"向 SOCKS5 代理发送认证信息失败：{err}") from err
        aver, astatus = _recv_exact(sock, 2)
        if aver != 1 or astatus != 0:
            raise ProxyError("SOCKS5 代理认证失败——请检查代理用户名和密码")
    elif method != 0x00:
        raise ProxyError(f"SOCKS5 代理选择了不支持的认证方式（0x{method:02x}）")


def _socks5_connect(sock, target_host: str, target_port: int, p: dict) -> None:
    _socks5_handshake(sock, p)
    addr = _socks5_target_addr(target_host)
    try:
        sock.sendall(b"\x05\x01\x00" + addr + struct.pack(">H", target_port))
    except OSError as err:
        raise ProxyError(f"向 SOCKS5 代理发送 CONNECT 请求失败：{err}") from err
    ver, rep, _rsv, atyp = _recv_exact(sock, 4)
    if ver != 5:
        raise ProxyError("代理返回了无效的 SOCKS5 响应（版本不符）")
    if rep != 0:
        detail = _SOCKS5_REPLY_ERRORS.get(rep, f"SOCKS5 代理连接目标失败（回复码 {rep}）")
        raise ProxyError(f"{detail}（目标 {target_host}:{target_port}）")
    if atyp == 0x01:
        _recv_exact(sock, 4)
    elif atyp == 0x04:
        _recv_exact(sock, 16)
    elif atyp == 0x03:
        length = _recv_exact(sock, 1)[0]
        _recv_exact(sock, length)
    else:
        raise ProxyError("SOCKS5 代理返回了无效的地址类型")
    _recv_exact(sock, 2)


def _open_proxy_tcp(p: dict, timeout: float):
    try:
        return socket.create_connection((p["host"], p["port"]), timeout=timeout)
    except (socket.timeout, TimeoutError) as err:
        raise ProxyError(f"连接代理 {p['host']}:{p['port']} 超时（{timeout:g} 秒）") from err
    except ConnectionRefusedError as err:
        raise ProxyError(f"连接代理 {p['host']}:{p['port']} 被拒绝（Connection refused）") from err
    except OSError as err:
        raise ProxyError(f"无法连接代理 {p['host']}:{p['port']}：{err}") from err


def open_proxy_tunnel(target_host: str, target_port: int,
                      proxy_cfg: dict | None,
                      timeout: float | None = DEFAULT_PROXY_TIMEOUT):
    """建立到 target_host:target_port 的代理隧道，返回已连接的 socket。

    失败抛 ProxyError（中文原因）；成功返回的 socket 已设置好 timeout。
    """
    p = proxy_config_from_dict(proxy_cfg)
    err = proxy_config_error(p)
    if err:
        raise ProxyError(err)
    target_host = str(target_host or "").strip()
    if not target_host or any(ch in target_host for ch in "\r\n"):
        raise ProxyError("目标主机地址无效")
    try:
        target_port = int(target_port)
    except (TypeError, ValueError) as exc:
        raise ProxyError("目标端口无效") from exc
    if target_port < 1 or target_port > 65535:
        raise ProxyError("目标端口必须是 1-65535 的整数")
    timeout = float(timeout) if timeout else float(DEFAULT_PROXY_TIMEOUT)
    sock = _open_proxy_tcp(p, timeout)
    try:
        sock.settimeout(timeout)
        if p["type"] == PROXY_TYPE_HTTP:
            _http_connect(sock, target_host, target_port, p)
        else:
            _socks5_connect(sock, target_host, target_port, p)
        return sock
    except ProxyError:
        _safe_close(sock)
        raise
    except (socket.timeout, TimeoutError) as err:
        _safe_close(sock)
        raise ProxyError(f"通过代理连接 {target_host}:{target_port} 超时") from err
    except OSError as err:
        _safe_close(sock)
        raise ProxyError(f"通过代理连接 {target_host}:{target_port} 失败：{err}") from err


def test_proxy(proxy_cfg: dict | None, target_host: str, target_port,
               timeout: float = 3) -> tuple[bool, str]:
    """检测代理可用性：完成代理握手并建立到目标 MySQL 主机的隧道。"""
    p = proxy_config_from_dict(proxy_cfg)
    err = proxy_config_error(p)
    if err:
        return False, f"错误: {err}"
    target_host = str(target_host or "").strip()
    if not target_host:
        return False, "错误: 需要填写 MySQL 主机地址才能检测代理到目标主机的连通性"
    try:
        target_port = int(target_port)
    except (TypeError, ValueError):
        return False, "错误: MySQL 端口必须是数字"
    try:
        sock = open_proxy_tunnel(target_host, target_port, p, timeout=timeout)
    except ProxyError as exc:
        return False, f"错误: 代理不可用——{exc}"
    _safe_close(sock)
    label = PROXY_TYPE_LABELS.get(p["type"], p["type"].upper())
    return True, (f"代理可用：已通过 {label} 代理 {p['host']}:{p['port']} "
                  f"建立到 {target_host}:{target_port} 的隧道")


def probe_proxy_service(proxy_cfg: dict | None, timeout: float = 3) -> tuple[bool, str]:
    """检测集中代理服务本身：TCP 可连；SOCKS5 额外完成认证握手（不发 CONNECT）。

    没有目标 MySQL 主机时使用；填写测试目标后应使用 test_proxy 做完整隧道检测。
    """
    p = proxy_config_from_dict(proxy_cfg)
    err = proxy_config_error(p)
    if err:
        return False, f"错误: {err}"
    timeout = float(timeout) or 3.0
    try:
        sock = _open_proxy_tcp(p, timeout)
    except ProxyError as exc:
        return False, f"错误: 代理不可用——{exc}"
    try:
        sock.settimeout(timeout)
        label = PROXY_TYPE_LABELS.get(p["type"], p["type"].upper())
        if p["type"] == PROXY_TYPE_SOCKS5:
            _socks5_handshake(sock, p)
            return True, (f"代理服务可用：已连接 SOCKS5 代理 {p['host']}:{p['port']} "
                          f"并完成握手/认证（未填写测试目标，未验证 CONNECT 隧道）")
        return True, (f"代理服务可连接：TCP 已连接 {label} 代理 "
                      f"{p['host']}:{p['port']}（未填写测试目标，未验证 CONNECT 认证与隧道）")
    except ProxyError as exc:
        return False, f"错误: 代理不可用——{exc}"
    except (socket.timeout, TimeoutError):
        return False, "错误: 代理不可用——等待代理响应超时"
    except OSError as exc:
        return False, f"错误: 代理不可用——{exc}"
    finally:
        _safe_close(sock)


def connect_with_proxy(mysql_config: dict, proxy_cfg: dict | None):
    """创建走代理的纯 Python mysql-connector 连接。

    mysql_config 使用与 `mysql.connector.connect()` 相同的参数；
    proxy_cfg 可传连接池字典（含 proxy_* 字段）或标准化代理配置的等价字典。
    """
    p = proxy_config_from_dict(proxy_cfg)
    err = proxy_config_error(p)
    if err:
        raise ProxyError(err)

    import mysql.connector  # noqa: F401  # 确保依赖可用（同时校验已安装）
    from mysql.connector.connection import MySQLConnection
    from mysql.connector.network import MySQLTCPSocket

    config = dict(mysql_config or {})
    for key in PROXY_FIELD_NAMES:
        config.pop(key, None)
    try:
        default_timeout = float(config.get("connection_timeout")
                                or config.get("connect_timeout")
                                or DEFAULT_PROXY_TIMEOUT)
    except (TypeError, ValueError):
        default_timeout = float(DEFAULT_PROXY_TIMEOUT)

    class _ProxyMySQLSocket(MySQLTCPSocket):
        def __init__(self, host, port, proxy, force_ipv6=False):
            super().__init__(host=host, port=port, force_ipv6=force_ipv6)
            self._proxy = proxy
            self._proxy_timeout = default_timeout

        def open_connection(self):
            timeout = self._connection_timeout or self._proxy_timeout
            self.sock = open_proxy_tunnel(
                self.server_host, self.server_port, self._proxy, timeout=timeout)

    class _ProxyMySQLConnection(MySQLConnection):
        def __init__(self, proxy, **kwargs):
            # 必须在父类构造前设置：MySQLConnection.__init__ 会立即 connect()
            self._proxy = proxy
            super().__init__(**kwargs)

        def _get_connection(self):
            if self._unix_socket and os.name == "posix":
                # 配置了 Unix socket 时沿用原有直连路径（代理只用于 TCP）
                return super()._get_connection()
            conn = _ProxyMySQLSocket(
                host=self.server_host,
                port=self.server_port,
                proxy=self._proxy,
                force_ipv6=self._force_ipv6,
            )
            conn.set_connection_timeout(self._connection_timeout)
            return conn

    return _ProxyMySQLConnection(p, **config)
