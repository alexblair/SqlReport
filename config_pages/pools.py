"""config.py 拆分：连接池配置实体：列表/表单页、增删改复制与连通性测试。

连接池只管理「是否启用代理」+「绑定哪个集中代理（proxy_id）」；代理参数在
/config/proxies 集中维护。删除代理时 config_db.delete_proxy 会自动解除绑定。
"""
import config  # noqa: F401  # 共享助手/常量仍在 config.py，调用期解析
import json
import logging
import urllib.parse
import db
import mysql_proxy
from render import build_pool_form_html, build_pool_section_html, render_page_header, render_page_footer, build_flash_html


def _render_pool_form(pool: dict = None, copy_mode: bool = False, is_edit: bool = None,
                      prefill_copy_suffix: bool = True, proxies: list = None,
                      quality_cfg: dict = None) -> str:
    """渲染连接池编辑/新增/复制表单"""
    return build_pool_form_html(pool, copy_mode, is_edit=is_edit,
                                prefill_copy_suffix=prefill_copy_suffix,
                                proxies=proxies,
                                quality_cfg=quality_cfg)


def _pool_quality_cfg(conn, pool: dict | None) -> dict:
    defaults = db.get_quality_settings(conn)
    if pool and "quality_use_default" in pool:
        try:
            use_default = int(pool.get("quality_use_default") or 0) == 1
        except (TypeError, ValueError):
            use_default = True
        custom = {}
        for key, src in (("connect_slow_ms", "quality_connect_slow_ms"),
                         ("exec_slow_ms", "quality_exec_slow_ms"),
                         ("probe_timeout_sec", "quality_probe_timeout_sec")):
            raw = pool.get(src)
            try:
                custom[key] = int(raw) if raw not in (None, "") else None
            except (TypeError, ValueError):
                custom[key] = None
        eff = dict(defaults)
        if not use_default:
            for k in custom:
                if custom.get(k):
                    eff[k] = custom[k]
        return {"use_default": use_default, "custom": custom,
                "defaults": defaults, "effective": eff}
    if pool and pool.get("id"):
        try:
            return db.get_pool_quality_config(conn, pool["id"])
        except Exception:
            pass
    return {"use_default": True, "custom": {},
            "defaults": defaults, "effective": defaults}


def _parse_pool_quality(data: dict) -> dict:
    use_default = str(data.get("quality_use_default", "1")).strip() != "0"
    if use_default:
        return {"use_default": True, "connect_slow_ms": None,
                "exec_slow_ms": None, "probe_timeout_sec": None}
    vals = {}
    for key, field, label in (
            ("connect_slow_ms", "quality_connect_slow_ms", "连接慢阈值"),
            ("exec_slow_ms", "quality_exec_slow_ms", "运算慢阈值"),
            ("probe_timeout_sec", "quality_probe_timeout_sec", "硬超时")):
        try:
            v = int(str(data.get(field) or "").strip())
        except (TypeError, ValueError):
            raise ValueError(f"使用自定义阈值时必须填写{label}")
        if v < 1:
            raise ValueError(f"{label}必须大于 0")
        vals[key] = v
    return {"use_default": False, **vals}


def _render_pool_section(conn) -> str:
    """渲染连接池配置列表（含复制、排序；db.get_all_pools 已合并绑定代理信息）"""
    pools = db.get_all_pools(conn)
    pool_reports: dict[int, list[dict]] = {}
    for rpt in db.get_all_reports(conn):
        pid = rpt.get("pool_id")
        if pid is not None:
            pool_reports.setdefault(int(pid), []).append(
                {"id": rpt["id"], "name": rpt.get("name") or f"#{rpt['id']}"})
    return build_pool_section_html(pools,
                                   report_counts=db.count_reports_by_pool(conn),
                                   pool_reports=pool_reports)


def render_pools_page(conn, flash: str = None) -> str:
    """连接池独立列表页（T7.5：自概览拆出；破坏半径披露沿用 build_pool_section）。"""
    flash_html = build_flash_html(flash) if flash else ""
    badges = config._nav_badges(conn)
    body = render_page_header(title="SqlReport - 连接池",
                              active_nav="config-pools",
                              extra_css=config._CONFIG_EXTRA_CSS,
                              nav_badges=badges)
    body += (
        '<div class="page-head"><div><h1>连接池</h1>'
        '<div class="sub">MySQL 连接配置 · 报表运行的数据源</div></div>'
        '<div class="actions">'
        '<a class="btn btn-primary" href="/config/pools/add">+ 新增连接池</a>'
        '<a class="btn btn-outline" href="/config/proxies">代理配置</a></div></div>'
        + flash_html + _render_pool_section(conn))
    body += render_page_footer()
    return body


def render_pool_form_page(conn, pool_id: int = None, flash: str = None, copy_mode: bool = False,
                          pool: dict = None) -> str:
    """渲染新增/编辑/复制连接池表单页

    pool: 表单回显数据（保存失败时覆盖 DB 读取，保留用户原输入）
    """
    echo_pool = pool is not None
    if pool is None:
        pool = db.get_pool(conn, pool_id) if pool_id else None
    if pool_id and not pool:
        return config.render_overview(conn, flash="错误: 连接池不存在")
    is_edit = pool_id is not None and not copy_mode
    flash_html = build_flash_html(flash) if flash else ""
    try:
        proxies = db.get_all_proxies(conn)
    except Exception:
        proxies = []
    return (render_page_header(title="SqlReport - 配置", active_nav="config-pools", extra_css=config._CONFIG_EXTRA_CSS)
            + flash_html + _render_pool_form(pool, copy_mode, is_edit=is_edit,
                                             prefill_copy_suffix=not echo_pool,
                                             proxies=proxies,
                                             quality_cfg=_pool_quality_cfg(conn, pool))
            + render_page_footer())


def _pool_from_form(data: dict, pool_id: int = None) -> dict:
    """从表单数据构造临时连接池 dict（保存失败时表单回显用户原输入）。"""
    return {
        "id": pool_id,
        "name": data.get("name", ""),
        "host": data.get("host", ""),
        "port": data.get("port", "3306"),
        "user": data.get("user", ""),
        "password": "",
        "database": data.get("database", ""),
        "proxy_enabled": 1 if mysql_proxy.is_proxy_enabled(data) else 0,
        "proxy_id": data.get("proxy_id", ""),
        "quality_use_default": 1 if str(data.get("quality_use_default", "1")).strip() != "0" else 0,
        "quality_connect_slow_ms": data.get("quality_connect_slow_ms", ""),
        "quality_exec_slow_ms": data.get("quality_exec_slow_ms", ""),
        "quality_probe_timeout_sec": data.get("quality_probe_timeout_sec", ""),
    }


def _load_existing_pool(conn, data: dict) -> tuple[int | None, dict | None]:
    try:
        pool_id = int(data.get("pool_id") or 0) or None
    except (TypeError, ValueError):
        pool_id = None
    existing = db.get_pool(conn, pool_id) if pool_id else None
    return pool_id, existing


def _pool_test_respond(data: dict, flash_msg: str, ok: bool,
                       pool_id: int | None = None) -> tuple[int, str, dict]:
    """连接/代理测试的响应：AJAX 返回 JSON，否则 302 回跳表单页。"""
    if (data.get("test_ajax") or "").strip() == "1":
        return (200, json.dumps({"ok": ok, "flash": flash_msg}, ensure_ascii=False),
                {"Content-Type": "application/json; charset=utf-8"})
    back_url = f"/config/pools/{pool_id}/edit" if pool_id else "/config/pools/add"
    return 302, f"{back_url}?flash={urllib.parse.quote(flash_msg)}", {}


def _resolve_pool_proxy(conn, data: dict
                        ) -> tuple[dict | None, dict | None, str | None]:
    """解析连接池表单的集中代理选择，返回 (selection, proxy_row, error)。"""
    enabled = 1 if mysql_proxy.is_proxy_enabled(data) else 0
    raw_id = data.get("proxy_id")
    try:
        proxy_id = int(str(raw_id).strip()) if raw_id not in (None, "") else 0
    except (TypeError, ValueError):
        return None, None, "错误: 代理选择无效"
    proxy = db.get_proxy(conn, proxy_id) if proxy_id else None
    if proxy_id and not proxy:
        return None, None, "错误: 所选代理不存在，请重新选择"
    if enabled and not proxy:
        return None, None, "错误: 启用代理时必须选择一个可用代理"
    if proxy is not None:
        pcfg = mysql_proxy.proxy_config_from_row(proxy)
        err = mysql_proxy.proxy_config_error(pcfg)
        if err:
            return None, proxy, f"错误: 所选代理配置无效——{err}"
    selection = {"proxy_enabled": enabled, "proxy_id": proxy_id if proxy else 0}
    return selection, proxy, None


def _pool_test_error_hint(e: Exception) -> tuple[str, str]:
    """测试连接失败的人话提示（复用 report.humanize_db_error 的映射）。"""
    try:
        from report import humanize_db_error
        return humanize_db_error(e)
    except Exception:
        return str(e), str(e)


def handle_pool_test(conn, form_body: str, session_user=None) -> tuple[int, str]:
    """处理「测试连接」表单提交（不落库；勾选代理时走所选集中代理）。"""
    data = config._parse_form_data(form_body)
    host = (data.get("host") or "").strip()
    port_raw = (data.get("port") or "").strip()
    user = (data.get("user") or "").strip()
    database = (data.get("database") or "").strip()
    password = data.get("password") or ""
    pool_id, existing_pool = _load_existing_pool(conn, data)
    selection, proxy_row, proxy_err = _resolve_pool_proxy(conn, data)
    if proxy_err:
        return _pool_test_respond(data, proxy_err, False, pool_id)

    if not password and existing_pool:
        password = existing_pool.get("password") or ""
    if not host or not user:
        return _pool_test_respond(data, "错误: 主机地址和用户名不能为空", False, pool_id)
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        return _pool_test_respond(data, "错误: 端口必须是数字", False, pool_id)
    if port < 1 or port > 65535:
        return _pool_test_respond(data, "错误: 端口必须是 1-65535 的整数", False, pool_id)

    try:
        import mysql.connector
    except ImportError:
        return _pool_test_respond(
            data, "错误: 未安装 MySQL 驱动（mysql-connector-python），无法测试连接", False, pool_id)

    mysql_cfg = {
        "host": host, "port": port, "user": user, "password": password,
        "database": database, "connection_timeout": 3,
    }
    try:
        if selection["proxy_enabled"]:
            proxy_cfg = mysql_proxy.proxy_config_from_row(proxy_row)
            test_conn = mysql_proxy.connect_with_proxy(mysql_cfg, proxy_cfg)
        else:
            test_conn = mysql.connector.connect(
                host=host, port=port, user=user, password=password,
                database=database, connection_timeout=3)
        try:
            test_conn.close()
        except Exception:
            pass
        if selection["proxy_enabled"]:
            label = mysql_proxy.PROXY_TYPE_LABELS.get(
                proxy_row.get("proxy_type") or "", "HTTP")
            msg = (f"连接成功：已通过 {label} 代理「{proxy_row.get('name') or ''}」"
                   f"（{proxy_row.get('proxy_host')}:{proxy_row.get('proxy_port')}）"
                   f"连接数据库，账号密码正确")
        else:
            msg = "连接成功：数据库可达，账号密码正确"
        return _pool_test_respond(data, msg, True, pool_id)
    except Exception as e:
        logging.warning("测试连接失败 (%s:%s/%s, proxy=%s): %s",
                        host, port, database, selection["proxy_enabled"], e)
        friendly, _ = _pool_test_error_hint(e)
        return _pool_test_respond(data, f"错误: 连接失败——{friendly}", False, pool_id)


def handle_pool_test_latency(conn, form_body: str, session_user=None) -> tuple[int, str]:
    """检测连接最短耗时（只建立连接、不执行任何查询，不落库）。

    连续建立 3 次全新连接并立即关闭，返回最短/平均耗时，供用户调整
    连接慢阈值参考。AJAX 返回 JSON，否则 302 回跳表单页。
    """
    import time as _time
    data = config._parse_form_data(form_body)
    host = (data.get("host") or "").strip()
    port_raw = (data.get("port") or "").strip()
    user = (data.get("user") or "").strip()
    database = (data.get("database") or "").strip()
    password = data.get("password") or ""
    pool_id, existing_pool = _load_existing_pool(conn, data)
    selection, proxy_row, proxy_err = _resolve_pool_proxy(conn, data)
    if proxy_err:
        return _pool_test_respond(data, proxy_err, False, pool_id)

    if not password and existing_pool:
        password = existing_pool.get("password") or ""
    if not host or not user:
        return _pool_test_respond(data, "错误: 主机地址和用户名不能为空", False, pool_id)
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        return _pool_test_respond(data, "错误: 端口必须是数字", False, pool_id)
    if port < 1 or port > 65535:
        return _pool_test_respond(data, "错误: 端口必须是 1-65535 的整数", False, pool_id)

    mysql_cfg = {
        "host": host, "port": port, "user": user, "password": password,
        "database": database, "connection_timeout": 3,
    }
    samples = []
    try:
        if not selection["proxy_enabled"]:
            import mysql.connector  # noqa: F401
        proxy_cfg = (mysql_proxy.proxy_config_from_row(proxy_row)
                     if selection["proxy_enabled"] else None)
        for _ in range(3):
            t0 = _time.perf_counter()
            if selection["proxy_enabled"]:
                test_conn = mysql_proxy.connect_with_proxy(mysql_cfg, proxy_cfg)
            else:
                import mysql.connector
                test_conn = mysql.connector.connect(**mysql_cfg)
            elapsed_ms = (_time.perf_counter() - t0) * 1000
            try:
                test_conn.close()
            except Exception:
                pass
            samples.append(round(elapsed_ms, 1))
    except ImportError:
        return _pool_test_respond(
            data, "错误: 未安装 MySQL 驱动（mysql-connector-python），无法检测连接耗时",
            False, pool_id)
    except Exception as e:
        logging.warning("连接耗时检测失败 (%s:%s/%s, proxy=%s): %s",
                        host, port, database, selection["proxy_enabled"], e)
        friendly, _ = _pool_test_error_hint(e)
        return _pool_test_respond(data, f"错误: 连接失败——{friendly}", False, pool_id)

    min_ms = min(samples)
    avg_ms = round(sum(samples) / len(samples), 1)
    sample_txt = " / ".join(f"{x:.1f}" for x in samples)
    msg = (f"连接耗时检测成功：最短 {min_ms:.1f} ms（3 次：{sample_txt} ms；"
           f"仅建立连接、不执行查询）")
    if (data.get("test_ajax") or "").strip() == "1":
        return (200, json.dumps({
            "ok": True, "flash": msg, "min_ms": min_ms,
            "avg_ms": avg_ms, "samples": samples,
        }, ensure_ascii=False),
            {"Content-Type": "application/json; charset=utf-8"})
    back_url = f"/config/pools/{pool_id}/edit" if pool_id else "/config/pools/add"
    return 302, f"{back_url}?flash={urllib.parse.quote(msg)}", {}


def handle_pool_test_proxy(conn, form_body: str, session_user=None) -> tuple[int, str]:
    """用所选集中代理检测到当前表单 MySQL 主机的隧道（不落库）。"""
    data = config._parse_form_data(form_body)
    pool_id, _existing = _load_existing_pool(conn, data)
    selection, proxy_row, proxy_err = _resolve_pool_proxy(conn, data)
    if proxy_err:
        return _pool_test_respond(data, proxy_err, False, pool_id)
    if not proxy_row:
        return _pool_test_respond(
            data, "错误: 请先选择一个可用代理", False, pool_id)

    host = (data.get("host") or "").strip()
    port_raw = (data.get("port") or "").strip()
    if not host:
        return _pool_test_respond(
            data, "错误: 需要填写 MySQL 主机地址才能检测代理到目标主机的连通性", False, pool_id)
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        return _pool_test_respond(data, "错误: MySQL 端口必须是数字", False, pool_id)
    if port < 1 or port > 65535:
        return _pool_test_respond(data, "错误: MySQL 端口必须是 1-65535 的整数", False, pool_id)

    proxy_cfg = mysql_proxy.proxy_config_from_row(proxy_row)
    ok, msg = mysql_proxy.test_proxy(proxy_cfg, host, port, timeout=3)
    if not ok:
        logging.warning("代理检测失败 (%s #%s -> %s:%s): %s",
                        proxy_row.get("name"), proxy_row.get("id"),
                        host, port, msg)
    return _pool_test_respond(data, msg, ok, pool_id)


def handle_pool_add(conn, form_body: str, session_user=None) -> tuple[int, str]:
    data = config._parse_form_data(form_body)
    selection, _proxy, proxy_err = _resolve_pool_proxy(conn, data)
    if proxy_err:
        return 200, render_pool_form_page(conn, flash=proxy_err,
                                          pool=_pool_from_form(data))
    try:
        qcfg = _parse_pool_quality(data)
        pid = db.add_pool(conn, data["name"], data["host"], int(data["port"]),
                          data["user"], data["password"], data["database"],
                          session_user=session_user, **selection)
        db.update_pool_quality_config(conn, pid, **qcfg)
        return config._save_or_render(
            data, render_pool_form_page, (conn, pid), {},
            success_flash=f"连接池 {data['name']} 已创建 (id={pid})",
            redirect_url="/config/pools", anchor=f"pool-{pid}")
    except Exception as e:
        return 200, render_pool_form_page(conn, flash=f"错误: {e}",
                                          pool=_pool_from_form(data))


def handle_pool_edit(conn, pool_id: int, form_body: str, session_user=None) -> tuple[int, str]:
    data = config._parse_form_data(form_body)
    pool = db.get_pool(conn, pool_id)
    if not pool:
        return 302, "/config?flash=错误: 连接池不存在"
    password = data.get("password") or pool["password"]
    selection, _proxy, proxy_err = _resolve_pool_proxy(conn, data)
    if proxy_err:
        return 200, render_pool_form_page(conn, pool_id, flash=proxy_err,
                                          pool=_pool_from_form(data, pool_id))
    try:
        qcfg = _parse_pool_quality(data)
        ok = db.update_pool(conn, pool_id, data["name"], data["host"],
                            int(data["port"]), data["user"], password, data["database"],
                            session_user=session_user, **selection)
        if ok:
            db.update_pool_quality_config(conn, pool_id, **qcfg)
            return config._save_or_render(
                data, render_pool_form_page, (conn, pool_id), {},
                success_flash=f"连接池 {data['name']} 已更新",
                redirect_url="/config/pools", anchor=f"pool-{pool_id}")
        return 302, "/config?flash=错误: 更新失败"
    except Exception as e:
        return 200, render_pool_form_page(conn, pool_id, flash=f"错误: {e}",
                                          pool=_pool_from_form(data, pool_id))


def handle_pool_copy(conn, pool_id: int, form_body: str, session_user=None) -> tuple[int, str]:
    data = config._parse_form_data(form_body)
    src = db.get_pool(conn, pool_id)
    if not src:
        return 200, render_pool_form_page(conn, pool_id, flash="错误: 连接池不存在",
                                          copy_mode=True,
                                          pool=_pool_from_form(data, pool_id))
    selection, _proxy, proxy_err = _resolve_pool_proxy(conn, data)
    if proxy_err:
        return 200, render_pool_form_page(conn, pool_id, flash=proxy_err,
                                          copy_mode=True,
                                          pool=_pool_from_form(data, pool_id))
    try:
        qcfg = _parse_pool_quality(data)
        pid = db.add_pool(conn, data["name"], data["host"], int(data["port"]),
                          data["user"], data["password"], data["database"],
                          session_user=session_user, **selection)
        db.update_pool_quality_config(conn, pid, **qcfg)
        return 302, f"/config/pools?flash=连接池 {data['name']} 已创建（复制自 id={pool_id}）"
    except Exception as e:
        return 200, render_pool_form_page(conn, pool_id, flash=f"错误: {e}", copy_mode=True,
                                          pool=_pool_from_form(data, pool_id))


def handle_pool_delete(conn, pool_id: int, session_user=None) -> tuple[int, str]:
    pool = db.get_pool(conn, pool_id)
    if not pool:
        return 302, "/config?flash=错误: 连接池不存在"
    ref_count = db.count_reports_by_pool(conn).get(pool_id, 0)
    db.delete_pool(conn, pool_id, session_user=session_user)
    if ref_count > 0:
        return 302, (f"/config/pools?flash=连接池 {pool['name']} 已删除"
                     f"（已断开 {ref_count} 个报表的连接，报表保留但无法执行）")
    return 302, f"/config/pools?flash=连接池 {pool['name']} 已删除"
