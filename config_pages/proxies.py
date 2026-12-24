"""config.py 拆分：集中代理配置实体：列表/表单页、增删改复制与代理可用性检测。

代理参数集中维护在 proxies 表；连接池只保存 proxy_enabled + proxy_id。
删除代理会先将绑定它的连接池自动解除绑定（proxy_id=NULL, proxy_enabled=0）。
"""
import config  # noqa: F401  # 共享助手/常量仍在 config.py，调用期解析
import json
import logging
import urllib.parse
import db
import mysql_proxy
from render import (
    build_proxy_form_html,
    build_proxy_section_html,
    render_page_header,
    render_page_footer,
    build_flash_html,
)


def _render_proxy_form(proxy: dict = None, copy_mode: bool = False, is_edit: bool = None,
                       prefill_copy_suffix: bool = True) -> str:
    return build_proxy_form_html(proxy, copy_mode, is_edit=is_edit,
                                 prefill_copy_suffix=prefill_copy_suffix)


def _render_proxy_section(conn) -> str:
    proxies = db.get_all_proxies(conn)
    proxy_pools: dict[int, list[dict]] = {}
    for pool in db.get_all_pools(conn):
        pid = pool.get("proxy_id")
        if pid is not None:
            proxy_pools.setdefault(int(pid), []).append(
                {"id": pool["id"], "name": pool.get("name") or f"#{pool['id']}"})
    return build_proxy_section_html(
        proxies,
        pool_counts=db.count_pools_by_proxy(conn),
        proxy_pools=proxy_pools,
    )


def render_proxies_page(conn, flash: str = None) -> str:
    """集中代理配置独立列表页。"""
    flash_html = build_flash_html(flash) if flash else ""
    badges = config._nav_badges(conn)
    body = render_page_header(title="SqlReport - 代理配置",
                              active_nav="config-proxies",
                              extra_css=config._CONFIG_EXTRA_CSS,
                              nav_badges=badges)
    body += (
        '<div class="page-head"><div><h1>代理配置</h1>'
        '<div class="sub">集中维护 HTTP / SOCKS5 代理 · 连接池按需绑定其中一个可用代理</div></div>'
        '<div class="actions">'
        '<a class="btn btn-primary" href="/config/proxies/add">+ 新增代理</a></div></div>'
        + flash_html + _render_proxy_section(conn))
    body += render_page_footer()
    return body


def render_proxy_form_page(conn, proxy_id: int = None, flash: str = None,
                           copy_mode: bool = False, proxy: dict = None) -> str:
    echo_proxy = proxy is not None
    if proxy is None:
        proxy = db.get_proxy(conn, proxy_id) if proxy_id else None
    if proxy_id and not proxy:
        return config.render_overview(conn, flash="错误: 代理配置不存在")
    is_edit = proxy_id is not None and not copy_mode
    flash_html = build_flash_html(flash) if flash else ""
    return (render_page_header(title="SqlReport - 代理配置",
                               active_nav="config-proxies",
                               extra_css=config._CONFIG_EXTRA_CSS)
            + flash_html + _render_proxy_form(proxy, copy_mode, is_edit=is_edit,
                                              prefill_copy_suffix=not echo_proxy)
            + render_page_footer())


def _proxy_from_form(data: dict, proxy_id: int = None) -> dict:
    proxy = {
        "id": proxy_id,
        "name": data.get("name", ""),
        "proxy_type": mysql_proxy.normalize_proxy_type(data.get("proxy_type")),
        "proxy_host": data.get("proxy_host", ""),
        "proxy_port": data.get("proxy_port", ""),
        "proxy_user": data.get("proxy_user", ""),
        "proxy_password": "",
    }
    return proxy


def _parse_proxy_form(data: dict, existing_proxy: dict | None = None
                      ) -> tuple[dict | None, str | None]:
    name = (data.get("name") or "").strip()
    if not name:
        return None, "错误: 代理名称不能为空"
    raw_type = (data.get("proxy_type") or "http").strip().lower()
    if raw_type in ("socks", "socks5h"):
        raw_type = "socks5"
    if raw_type not in mysql_proxy.PROXY_TYPES:
        return None, f"错误: 不支持的代理类型：{raw_type}（仅支持 HTTP / SOCKS5）"
    host = (data.get("proxy_host") or "").strip()
    port_raw = (data.get("proxy_port") or "").strip()
    if not port_raw:
        return None, "错误: 代理端口不能为空"
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        return None, "错误: 代理端口必须是数字"
    if port < 1 or port > 65535:
        return None, "错误: 代理端口必须是 1-65535 的整数"
    username = (data.get("proxy_user") or "").strip()
    password = data.get("proxy_password") or ""
    if not password and existing_proxy is not None:
        password = existing_proxy.get("proxy_password") or ""
    normalized = mysql_proxy.proxy_config_from_dict({
        "proxy_enabled": 1,
        "proxy_type": raw_type,
        "proxy_host": host,
        "proxy_port": port,
        "proxy_user": username,
        "proxy_password": password,
    })
    err = mysql_proxy.proxy_config_error(normalized)
    if err:
        return None, f"错误: {err}"
    return {
        "name": name,
        "proxy_type": normalized["type"],
        "proxy_host": normalized["host"],
        "proxy_port": normalized["port"],
        "proxy_user": normalized["user"],
        "proxy_password": normalized["password"],
    }, None


def _proxy_test_respond(data: dict, flash_msg: str, ok: bool,
                        proxy_id: int | None = None) -> tuple[int, str, dict]:
    if (data.get("test_ajax") or "").strip() == "1":
        return (200, json.dumps({"ok": ok, "flash": flash_msg}, ensure_ascii=False),
                {"Content-Type": "application/json; charset=utf-8"})
    back_url = f"/config/proxies/{proxy_id}/edit" if proxy_id else "/config/proxies/add"
    return 302, f"{back_url}?flash={urllib.parse.quote(flash_msg)}", {}


def handle_proxy_test(conn, form_body: str, session_user=None) -> tuple[int, str, dict]:
    """测试集中代理配置可用性（不落库，支持 AJAX JSON / 302 回跳）。"""
    data = config._parse_form_data(form_body)
    try:
        proxy_id = int(data.get("proxy_id") or 0) or None
    except (TypeError, ValueError):
        proxy_id = None
    existing = db.get_proxy(conn, proxy_id) if proxy_id else None
    test_data = dict(data)
    if not (test_data.get("name") or "").strip():
        test_data["name"] = "测试代理"
    cfg, err = _parse_proxy_form(test_data, existing_proxy=existing)
    if err:
        return _proxy_test_respond(data, err, False, proxy_id)

    target_host = (data.get("test_host") or "").strip()
    target_port_raw = (data.get("test_port") or "").strip()
    if target_host or target_port_raw:
        if not target_host:
            return _proxy_test_respond(
                data, "错误: 已填写测试目标端口时必须填写测试目标主机", False, proxy_id)
        try:
            target_port = int(target_port_raw)
        except (TypeError, ValueError):
            return _proxy_test_respond(
                data, "错误: 测试目标端口必须是数字", False, proxy_id)
        if target_port < 1 or target_port > 65535:
            return _proxy_test_respond(
                data, "错误: 测试目标端口必须是 1-65535 的整数", False, proxy_id)
        ok, msg = mysql_proxy.test_proxy(
            cfg, target_host, target_port, timeout=3)
    else:
        ok, msg = mysql_proxy.probe_proxy_service(cfg, timeout=3)
    if not ok:
        logging.warning("集中代理检测失败 (%s:%s): %s",
                        cfg["proxy_host"], cfg["proxy_port"], msg)
    return _proxy_test_respond(data, msg, ok, proxy_id)


def handle_proxy_add(conn, form_body: str, session_user=None) -> tuple[int, str]:
    data = config._parse_form_data(form_body)
    cfg, err = _parse_proxy_form(data)
    if err:
        return 200, render_proxy_form_page(conn, flash=err, proxy=_proxy_from_form(data))
    try:
        pid = db.add_proxy(
            conn, cfg["name"], cfg["proxy_type"], cfg["proxy_host"],
            cfg["proxy_port"], cfg["proxy_user"], cfg["proxy_password"],
            session_user=session_user)
        return config._save_or_render(
            data, render_proxy_form_page, (conn, pid), {},
            success_flash=f"代理 {cfg['name']} 已创建 (id={pid})",
            redirect_url="/config/proxies", anchor=f"proxy-{pid}")
    except Exception as e:
        return 200, render_proxy_form_page(conn, flash=f"错误: {e}",
                                           proxy=_proxy_from_form(data))


def handle_proxy_edit(conn, proxy_id: int, form_body: str, session_user=None) -> tuple[int, str]:
    data = config._parse_form_data(form_body)
    existing = db.get_proxy(conn, proxy_id)
    if not existing:
        return 302, "/config/proxies?flash=错误: 代理配置不存在"
    cfg, err = _parse_proxy_form(data, existing_proxy=existing)
    if err:
        return 200, render_proxy_form_page(
            conn, proxy_id, flash=err, proxy=_proxy_from_form(data, proxy_id))
    try:
        ok = db.update_proxy(
            conn, proxy_id, cfg["name"], cfg["proxy_type"], cfg["proxy_host"],
            cfg["proxy_port"], cfg["proxy_user"], cfg["proxy_password"],
            session_user=session_user)
        if ok:
            return config._save_or_render(
                data, render_proxy_form_page, (conn, proxy_id), {},
                success_flash=f"代理 {cfg['name']} 已更新",
                redirect_url="/config/proxies", anchor=f"proxy-{proxy_id}")
        return 302, "/config/proxies?flash=错误: 更新失败"
    except Exception as e:
        return 200, render_proxy_form_page(
            conn, proxy_id, flash=f"错误: {e}",
            proxy=_proxy_from_form(data, proxy_id))


def handle_proxy_copy(conn, proxy_id: int, form_body: str, session_user=None) -> tuple[int, str]:
    data = config._parse_form_data(form_body)
    src = db.get_proxy(conn, proxy_id)
    if not src:
        return 200, render_proxy_form_page(
            conn, proxy_id, flash="错误: 代理配置不存在",
            copy_mode=True, proxy=_proxy_from_form(data, proxy_id))
    cfg, err = _parse_proxy_form(data, existing_proxy=src)
    if err:
        return 200, render_proxy_form_page(
            conn, proxy_id, flash=err, copy_mode=True,
            proxy=_proxy_from_form(data, proxy_id))
    try:
        pid = db.add_proxy(
            conn, cfg["name"], cfg["proxy_type"], cfg["proxy_host"],
            cfg["proxy_port"], cfg["proxy_user"], cfg["proxy_password"],
            session_user=session_user)
        return 302, (f"/config/proxies?flash=代理 {cfg['name']} 已创建"
                     f"（复制自 id={proxy_id}）#proxy-{pid}")
    except Exception as e:
        return 200, render_proxy_form_page(
            conn, proxy_id, flash=f"错误: {e}", copy_mode=True,
            proxy=_proxy_from_form(data, proxy_id))


def handle_proxy_delete(conn, proxy_id: int, session_user=None) -> tuple[int, str]:
    proxy = db.get_proxy(conn, proxy_id)
    if not proxy:
        return 302, "/config/proxies?flash=错误: 代理配置不存在"
    ref_count = db.count_pools_by_proxy(conn).get(proxy_id, 0)
    db.delete_proxy(conn, proxy_id, session_user=session_user)
    if ref_count > 0:
        return 302, (f"/config/proxies?flash=代理 {proxy['name']} 已删除"
                     f"（已自动解除 {ref_count} 个连接池的代理绑定，连接池改为不使用代理）")
    return 302, f"/config/proxies?flash=代理 {proxy['name']} 已删除"
