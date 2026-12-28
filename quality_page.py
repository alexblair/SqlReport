"""报表质量检测页面（/quality、运行详情、规则、设置、执行时检测）。"""

from __future__ import annotations

import json
import re
import urllib.parse

import config_db
import db
import quality_check
import quality_store
from render import (render_page_header, render_page_footer, build_flash_html,
                    _escape)


_STATUS_LABELS = {
    "ok": ("正常", "badge-ok"),
    "slow": ("慢", "badge-warn"),
    "error": ("失败", "badge-danger"),
    "timeout": ("超时", "badge-danger"),
    "skipped_write": ("跳过 · 含写入语句", "badge-neutral"),
    "pending": ("等待检测", "badge-neutral"),
    "running": ("检测中", "badge-info"),
    "completed": ("已完成", "badge-ok"),
    "interrupted": ("已中断", "badge-warn"),
}
_KIND_LABELS = {"read": "读", "session": "会话语句", "write": "写入动作"}
_TRIGGER_LABELS = {"manual": "手动", "schedule": "计划任务",
                   "runtime": "执行时"}
_SOURCE_LABELS = {"report_execute": "报表执行"}


def _badge(status: str, extra: str = "") -> str:
    label, cls = _STATUS_LABELS.get(status, (status or "未知", "badge-neutral"))
    if extra:
        label = f"{label} · {extra}"
    return f'<span class="badge {cls}">{_escape(label)}</span>'


def _flash_redirect(url: str, msg: str) -> tuple:
    sep = "&" if "?" in url else "?"
    return 302, f"{url}{sep}flash={urllib.parse.quote(msg)}", {}


def _status_filter_results(results, status_filter):
    if not status_filter:
        return results
    out = []
    for r in results or []:
        sts = {r.get("status")}
        for s in r.get("statements") or []:
            sts.add(s.get("status"))
        if status_filter in sts:
            out.append(r)
    return out


def _render_statements_table(statements: list) -> str:
    if not statements:
        return '<div class="muted">无语句明细</div>'
    rows = []
    for st in statements:
        kind = st.get("kind") or "read"
        kind_label = _KIND_LABELS.get(kind, kind)
        label = (f"子表 {int(st.get('result_index')) + 1}"
                 if st.get("result_index") is not None and kind == "read"
                 else kind_label)
        cols = "、".join(str(c) for c in (st.get("columns") or []))
        err = st.get("error_message") or ""
        if st.get("error_code"):
            err = f"{st.get('error_code')} {err}"
        rows.append(
            "<tr>"
            f"<td>{int(st.get('seq') or 0)}</td>"
            f"<td>{_escape(label)}</td>"
            f"<td><span class='badge badge-neutral'>{_escape(kind_label)}</span></td>"
            f"<td>{_badge(st.get('status') or 'ok')}</td>"
            f"<td>{_escape(str(st.get('exec_ms') if st.get('exec_ms') is not None else '—'))} ms</td>"
            f"<td>{_escape(cols or '—')}</td>"
            f"<td>{_escape(err or '—')}</td>"
            "</tr>")
    return (
        '<table><thead><tr><th>序号</th><th>子表/语句</th><th>类型</th>'
        '<th>状态</th><th>运算耗时</th><th>列</th><th>错误信息</th></tr></thead>'
        '<tbody>' + "".join(rows) + "</tbody></table>")


def _render_result_item(r: dict, open_default: bool = False) -> str:
    rid = r.get("report_id")
    name = _escape(r.get("report_name") or f"#{rid}")
    name_html = (f'<a href="/report?id={int(rid)}">{name}</a>'
                 if rid else name)
    eff = r.get("effective") or {}
    thr = (f"{eff.get('connect_slow_ms', '—')} / "
           f"{eff.get('exec_slow_ms', '—')} ms")
    status = r.get("status") or "error"
    stmts = r.get("statements") or []
    sub_count = r.get("subtable_count")
    if sub_count is None:
        sub_count = sum(1 for s in stmts
                        if s.get("result_index") is not None
                        and s.get("kind") == "read")
    conn_ms = r.get("connect_ms")
    conn_txt = f"{conn_ms} ms" if conn_ms is not None else "—"
    err = r.get("error_message") or ""
    if r.get("error_code"):
        err = f"{r.get('error_code')} {err}"
    write_note = ""
    if status == "skipped_write":
        write_note = "（含写入动作语句，整份不执行）"
    if r.get("transaction_rolled_back"):
        write_note += "（事务已回滚）"
    open_attr = " open" if open_default else ""
    summary = (
        f"<summary>{name_html} {_badge(status)}{_escape(write_note)} "
        f"<span class='muted'>连接 {conn_txt} · 子表 {int(sub_count)} · "
        f"阈值 {_escape(thr)}</span></summary>")
    detail = ""
    if status in ("pending", "running"):
        detail = ('<div class="muted">等待检测…</div>'
                  if status == "pending" else
                  '<div class="muted">正在检测该报表，请稍候…</div>')
    elif stmts:
        detail = _render_statements_table(stmts)
    elif err:
        detail = f'<div class="muted">{_escape(err)}</div>'
    return (f'<details class="quality-result" data-report-id="{_escape(str(rid))}"'
            f'{open_attr}>{summary}{detail}</details>')


def _render_run_detail_body(meta: dict, results: list) -> str:
    status = meta.get("status") or "running"
    total = int(meta.get("total_reports") or len(results) or 0)
    finished = sum(1 for r in results or []
                   if (r.get("status") or "pending") not in ("pending", "running"))
    stats = [
        ("报表总数", total),
        ("子表总数", meta.get("subtable_total", 0)),
        ("子表正常", meta.get("subtable_ok", 0)),
        ("子表慢", meta.get("subtable_slow", 0)),
        ("子表失败", meta.get("subtable_error", 0)),
        ("子表超时", meta.get("subtable_timeout", 0)),
        ("跳过·含写入语句", meta.get("skipped_write", 0)),
    ]
    stat_html = "".join(
        f'<div class="stat-tile"><div class="num">{int(v or 0)}</div>'
        f'<div class="lbl">{_escape(k)}</div></div>' for k, v in stats)
    skipped_names = meta.get("skipped_write_names") or []
    skipped_html = ""
    if skipped_names:
        skipped_html = (
            '<p class="muted">已自动排除含写入语句报表：'
            + _escape("、".join(str(x) for x in skipped_names)) + "</p>")
    items = "".join(_render_result_item(r) for r in results)
    if not items:
        items = '<div class="empty">暂无报表明细</div>'
    err_html = (f'<div class="flash flash-error">{_escape(meta.get("error"))}</div>'
                if meta.get("error") else "")
    status_banner = ""
    if status == "completed":
        status_banner = ('<div class="flash flash-success" id="quality-run-done-banner">'
                         '✓ 本次检测已完成</div>')
    elif status == "interrupted":
        status_banner = ('<div class="flash flash-warn" id="quality-run-status-banner">'
                         '本次检测已中断</div>')
    elif status == "running":
        pct = int(finished * 100 / total) if total else 0
        status_banner = (
            '<div class="flash flash-info" id="quality-run-status-banner">'
            f'检测中… 已完成 {finished} / {total}（{pct}%）'
            + (f' <progress value="{finished}" max="{total}"></progress>'
               if total else '')
            + '</div>')
    source_rid = meta.get("source_report_id")
    if not source_rid and not meta.get("rule_id") \
            and int(meta.get("total_reports") or 0) == 1 and results:
        source_rid = results[0].get("report_id")
    back_html = ""
    if source_rid:
        src_name = ""
        for r in results or []:
            if str(r.get("report_id")) == str(source_rid):
                src_name = r.get("report_name") or ""
                break
        label = "← 返回报表" + (f"：{src_name}" if src_name else "")
        back_html += (f'<a class="btn btn-outline" href="/report?id={int(source_rid)}">'
                      f'{_escape(label)}</a> ')
    back_html += '<a class="btn btn-outline" href="/quality">← 返回质量检测</a>'
    rerun_html = ""
    if source_rid:
        rerun_html = (
            '<form method="post" action="/quality/run" style="display:inline" '
            'onsubmit="var b=this.querySelector(\'button\');if(b){b.disabled=true;'
            'b.textContent=\'提交中…\';}return true;">'
            f'<input type="hidden" name="report_id" value="{int(source_rid)}">'
            '<button type="submit" class="btn btn-primary">重新检测</button></form> ')
    return (
        '<div class="card"><div class="page-head" style="margin-bottom:8px">'
        '<div><h1>运行详情 <span id="quality-run-status">'
        + _badge(status) + '</span></h1>'
        + (f'<div class="crumb"><a href="/report?id={int(source_rid)}">'
           f'{_escape(src_name or ("报表 #" + str(source_rid)))}</a> › 质量检测</div>'
           if source_rid else '')
        + f'<div class="sub">规则：{_escape(meta.get("rule_name") or "临时检测")} · '
        f'触发：{_escape(_TRIGGER_LABELS.get(meta.get("trigger_type") or "", meta.get("trigger_type") or ""))}'
        f' · 开始：{_escape(str(meta.get("started_at") or "—"))}'
        f' · 结束：{_escape(str(meta.get("finished_at") or "—"))}</div></div>'
        f'<div class="actions">{rerun_html}{back_html}</div>'
        '</div>'
        + err_html + status_banner
        + f'<div style="display:flex;gap:10px;flex-wrap:wrap">{stat_html}</div>'
        + skipped_html + '</div>'
        '<div class="card"><div class="card-head"><h2>报表明细（含子表/语句）</h2></div>'
        + items + '</div>')


def render_run_detail_page(conn, run_id: str) -> str | None:
    doc = quality_store.get_run(run_id)
    if doc is None:
        return None
    meta, results = doc["meta"], doc["results"]
    poll_js = ""
    if meta.get("status") == "running":
        poll_js = (
            "(function(){"
            "var root=document.getElementById('quality-run-detail');"
            "if(!root)return;"
            "var runId=root.getAttribute('data-run-id');"
            "var done=false;"
            "function snapOpen(){var s={};"
            "root.querySelectorAll('details.quality-result[data-report-id]').forEach(function(d){"
            "if(d.open)s[d.getAttribute('data-report-id')]=true;});return s;}"
            "function restoreOpen(s){"
            "root.querySelectorAll('details.quality-result[data-report-id]').forEach(function(d){"
            "if(s[d.getAttribute('data-report-id')])d.open=true;});}"
            "function poll(){"
            "if(done)return;"
            "fetch('/quality/run/status?id='+encodeURIComponent(runId))"
            ".then(function(r){return r.json();})"
            ".then(function(data){"
            "if(!data||!data.html)return;"
            "var open=snapOpen();"
            "root.innerHTML=data.html;"
            "restoreOpen(open);"
            "done=!data.meta||data.meta.status!=='running';"
            "root.setAttribute('data-status',done?'done':'running');"
            "if(!done)setTimeout(poll,1000);"
            "}).catch(function(){setTimeout(poll,2000);});"
            "}"
            "setTimeout(poll,600);"
            "})();")
    body = (render_page_header(title="SqlReport - 质量检测运行详情",
                               active_nav="quality")
            + f'<div id="quality-run-detail" data-run-id="{_escape(run_id)}" '
              f'data-status="{_escape(meta.get("status") or "")}">'
            + _render_run_detail_body(meta, results) + '</div>'
            + render_page_footer(extra_js=poll_js))
    return body


def _find_report_history(report_id: int, limit: int = 20) -> list[dict]:
    """返回包含指定报表的运行记录（最新在前），每项含 meta 与该报表 result。"""
    entries = []
    for meta in quality_store.list_runs(limit=200):
        run_id = meta.get("run_id")
        if not run_id:
            continue
        doc = quality_store.get_run(run_id)
        if not doc:
            continue
        hit = None
        for r in doc.get("results") or []:
            try:
                if int(r.get("report_id") or 0) == int(report_id):
                    hit = r
                    break
            except (TypeError, ValueError):
                continue
        if hit is not None:
            entries.append({"meta": doc["meta"], "result": hit})
            if len(entries) >= limit:
                break
    return entries


def _render_report_latest_card(entry: dict) -> str:
    meta = entry.get("meta") or {}
    r = entry.get("result") or {}
    status = r.get("status") or "error"
    eff = r.get("effective") or {}
    conn_ms = r.get("connect_ms")
    conn_txt = f"{conn_ms} ms" if conn_ms is not None else "—"
    stmts = r.get("statements") or []
    sub_count = r.get("subtable_count")
    if sub_count is None:
        sub_count = sum(1 for s in stmts
                        if s.get("result_index") is not None
                        and s.get("kind") == "read")
    err = r.get("error_message") or ""
    if r.get("error_code"):
        err = f"{r.get('error_code')} {err}"
    body = ""
    if status in ("pending", "running"):
        body = ('<div class="muted">等待检测…</div>'
                if status == "pending" else
                '<div class="muted">正在检测该报表，可前往运行详情查看实时进度。</div>')
    elif status == "skipped_write":
        body = '<div class="muted">该报表含写入动作语句，整份跳过不执行。</div>'
    elif stmts:
        body = f'<div class="table-wrap">{_render_statements_table(stmts)}</div>'
    elif err:
        body = f'<div class="flash flash-error">{_escape(err)}</div>'
    else:
        body = '<div class="muted">无语句明细</div>'
    run_id = str(meta.get("run_id") or "")
    trigger = _TRIGGER_LABELS.get(meta.get("trigger_type") or "",
                                  meta.get("trigger_type") or "")
    return (
        '<div class="card">'
        '<div class="card-head"><h2>最近一次检测结果</h2>'
        '<div class="actions">'
        f'<a class="btn btn-outline btn-sm" href="/quality/run?id='
        f'{_escape(urllib.parse.quote(run_id))}">查看完整运行详情</a>'
        '</div></div>'
        '<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:6px">'
        f'{_badge(status)}'
        f'<span class="muted">开始：{_escape(str(meta.get("started_at") or "—"))}'
        f' · 结束：{_escape(str(meta.get("finished_at") or "—"))}</span>'
        '</div>'
        f'<div class="sub">触发：{_escape(trigger or "—")} · '
        f'规则：{_escape(meta.get("rule_name") or "临时检测")} · '
        f'连接耗时：{_escape(conn_txt)} · 子表：{int(sub_count)} · '
        f'阈值：{eff.get("connect_slow_ms", "—")} / {eff.get("exec_slow_ms", "—")} ms</div>'
        + body + '</div>')


def _render_report_history_card(entries: list[dict]) -> str:
    rows = []
    for entry in entries:
        meta = entry.get("meta") or {}
        r = entry.get("result") or {}
        run_id = str(meta.get("run_id") or "")
        status = r.get("status") or "error"
        trigger = _TRIGGER_LABELS.get(meta.get("trigger_type") or "",
                                      meta.get("trigger_type") or "")
        conn_ms = r.get("connect_ms")
        rows.append(
            "<tr>"
            f"<td>{_escape(str(meta.get('started_at') or ''))}</td>"
            f"<td>{_escape(trigger or '—')}</td>"
            f"<td>{_escape(meta.get('rule_name') or '临时检测')}</td>"
            f"<td>{_badge(status)}</td>"
            f"<td>{_escape(str(conn_ms) + ' ms' if conn_ms is not None else '—')}</td>"
            f"<td><a class='btn btn-outline btn-sm' href='/quality/run?id="
            f"{_escape(urllib.parse.quote(run_id))}'>查看详情</a></td>"
            "</tr>")
    return (
        '<div class="card"><div class="card-head"><h2>历史检测记录</h2></div>'
        '<div class="table-wrap"><table><thead><tr>'
        '<th>时间</th><th>触发方式</th><th>规则</th><th>状态</th>'
        '<th>连接耗时</th><th>操作</th></tr></thead><tbody>'
        + "".join(rows) + '</tbody></table></div></div>')


def render_report_quality_page(conn, report_id: int,
                               cols_param: str = "") -> str | None:
    """单报表质量检测结果页（GET 只读，不触发检测）。

    报表页「质量检测」入口只进入此页查看最近结果；发起新检测必须显式点击
    「开始检测 / 重新检测」提交 POST /quality/run。
    """
    rpt = db.get_report(conn, report_id)
    if not rpt:
        return None
    name = rpt.get("name") or f"#{report_id}"
    write_report = quality_check.is_write_report(rpt.get("sql_query") or "")
    history = _find_report_history(report_id)
    trigger_btn = ""
    if write_report:
        trigger_btn = (
            '<button type="button" class="btn btn-primary" disabled '
            'title="含写入语句的报表不提供主动检测；将在报表实际执行时自动记录检测结果">'
            '开始检测</button>')
    else:
        label = "重新检测" if history else "开始检测"
        trigger_btn = (
            '<form method="post" action="/quality/run" style="display:inline" '
            'onsubmit="var b=this.querySelector(\'button\');if(b){b.disabled=true;'
            'b.textContent=\'提交中…\';}return true;">'
            f'<input type="hidden" name="report_id" value="{int(report_id)}">'
            f'<button type="submit" class="btn btn-primary">{label}</button></form>')
    cards = []
    if write_report:
        cards.append(
            '<div class="flash flash-info">该报表包含写入动作语句，不提供主动质量检测；'
            '将在实际执行报表时自动记录检测结果。</div>')
        events = quality_store.list_runtime(limit=20, report_id=report_id)
        if events:
            parts = []
            for idx, ev in enumerate(events):
                parts.append(_render_runtime_event_item(ev, open_default=(idx == 0)))
            cards.append(
                '<div class="card"><div class="card-head"><h2>执行时检测记录</h2></div>'
                + "".join(parts) + '</div>')
        else:
            cards.append(
                '<div class="card"><div class="card-head"><h2>执行时检测记录</h2></div>'
                '<div class="empty">暂无执行时检测记录（实际执行该报表后自动记录）</div>'
                '</div>')
    elif history:
        cards.append(_render_report_latest_card(history[0]))
        if len(history) > 1:
            cards.append(_render_report_history_card(history[1:]))
    else:
        cards.append(
            '<div class="card"><div class="card-head"><h2>最近一次检测结果</h2></div>'
            '<div class="empty" id="quality-report-empty">尚未检测过该报表。'
            '点击右上角「开始检测」发起第一次检测。</div></div>')
    back_url = f"/report?id={int(report_id)}"
    if cols_param:
        back_url += f"&{cols_param}"
    page = (
        render_page_header(title=f"SqlReport - 质量检测 - {name}",
                           active_nav="quality")
        + '<div class="page-head"><div>'
        + f'<div class="crumb"><a href="/report">报表中心</a> › '
        f'<a href="{_escape(back_url)}">{_escape(name)}</a> › 质量检测</div>'
        + f'<h1>质量检测：{_escape(name)}</h1>'
        + '<div class="sub">查看该报表最近一次检测结果；仅点击「开始检测/重新检测」才会发起新的检测。</div>'
        + '</div>'
        + f'<div class="actions"><a class="btn btn-outline" href="{_escape(back_url)}">'
        + '← 返回报表</a> ' + trigger_btn + '</div></div>'
        + "".join(cards)
        + render_page_footer())
    return page


def _render_runtime_event_item(ev: dict, open_default: bool = False) -> str:
    rid = ev.get("report_id")
    name = _escape(ev.get("report_name") or f"#{rid}")
    name_html = f'<a href="/report?id={int(rid)}">{name}</a>' if rid else name
    src = _SOURCE_LABELS.get(ev.get("source") or "", ev.get("source") or "")
    eff = ev.get("effective") or {}
    conn_ms = ev.get("connect_ms")
    stmts = ev.get("statements") or []
    rolled = "（事务已回滚）" if ev.get("transaction_rolled_back") else ""
    detail = _render_statements_table(stmts) if stmts else '<div class="muted">无语句明细</div>'
    open_attr = " open" if open_default else ""
    return (
        f'<details class="quality-result"{open_attr}>'
        f'<summary>{name_html} {_badge(ev.get("status") or "ok")}{_escape(rolled)} '
        f'<span class="muted">{_escape(str(ev.get("checked_at") or ""))} · '
        f'{_escape(src)} · 连接 {conn_ms if conn_ms is not None else "—"} ms · '
        f'阈值 {eff.get("connect_slow_ms", "—")} / {eff.get("exec_slow_ms", "—")} ms</span>'
        '</summary>' + detail + '</details>')


def _render_runs_tab(conn, flash: str) -> str:
    runs = quality_store.list_runs(limit=200)
    rules = db.get_quality_rules(conn)
    options = "".join(
        f'<option value="{int(r["id"])}">{_escape(r.get("name") or "")}</option>'
        for r in rules if int(r.get("enabled", 1) or 0))
    run_form = (
        '<div class="card"><div class="card-head"><h2>立即检测</h2></div>'
        '<form method="post" action="/quality/run" style="display:flex;gap:10px;flex-wrap:wrap;align-items:end">'
        '<label>检测规则<select name="rule_id">'
        + (options or '<option value="">（暂无规则，请到检测规则页新建）</option>')
        + '</select></label>'
        '<button type="submit" class="btn btn-primary"'
        + (' disabled' if not options else '')
        + '>按规则检测</button>'
        '<span class="muted">写入动作报表会自动排除，不会执行</span>'
        '</form></div>')
    rows = []
    for m in runs:
        rid = m.get("run_id")
        trigger = _TRIGGER_LABELS.get(m.get("trigger_type") or "", m.get("trigger_type") or "")
        running = (m.get("status") == "running")
        cb = (f'<input type="checkbox" class="qr-run-cb" name="run_ids" '
              f'value="{_escape(str(rid))}" onchange="qrUpdateCount()"'
              + (' disabled title="运行中不可删除"' if running else '')
              + '>')
        rows.append(
            "<tr>"
            f"<td>{cb}</td>"
            f"<td>{_escape(str(m.get('started_at') or ''))}</td>"
            f"<td>{_escape(trigger)}</td>"
            f"<td>{_escape(m.get('rule_name') or '临时检测')}</td>"
            f"<td>{int(m.get('total_reports') or 0)}</td>"
            f"<td>{int(m.get('subtable_total') or 0)}</td>"
            f"<td>{int(m.get('subtable_ok') or 0)}</td>"
            f"<td>{int(m.get('subtable_slow') or 0)}</td>"
            f"<td>{int(m.get('subtable_error') or 0)}</td>"
            f"<td>{int(m.get('subtable_timeout') or 0)}</td>"
            f"<td>{int(m.get('skipped_write') or 0)}</td>"
            f"<td>{_badge(m.get('status') or 'completed')}</td>"
            f"<td><a class='btn btn-outline btn-sm' href='/quality/run?id={_escape(str(rid))}'>查看详情</a></td>"
            "</tr>")
    table = (
        '<div class="card"><div class="card-head"><h2>运行记录</h2>'
        '<div class="actions">'
        '<label class="check-inline"><input type="checkbox" id="qr-check-all" '
        'onchange="qrToggleAll(this.checked)"> 全选</label>'
        '<button type="button" class="btn btn-outline btn-sm" onclick="qrSelectAll()">全选</button>'
        '<button type="button" class="btn btn-outline btn-sm" onclick="qrSelectNone()">全不选</button>'
        '<button type="submit" form="quality-runs-form" class="btn btn-danger btn-sm" '
        'onclick="return qrConfirmDelete()">删除</button>'
        '<span class="muted" id="qr-selected-count">已选 0 项</span>'
        '</div></div>'
        '<form method="post" action="/quality/runs/delete" id="quality-runs-form">'
        '<div class="table-wrap"><table><thead><tr>'
        '<th>选择</th><th>时间</th><th>触发方式</th><th>规则</th><th>报表数</th><th>子表数</th>'
        '<th>正常</th><th>慢</th><th>失败</th><th>超时</th><th>跳过写</th><th>状态</th><th>操作</th>'
        '</tr></thead><tbody>'
        + ("".join(rows) or
           '<tr><td colspan="13" class="empty-state">暂无运行记录</td></tr>')
        + '</tbody></table></div></form>'
        '<script>'
        'function qrBoxes(){return Array.from(document.querySelectorAll(".qr-run-cb"));}'
        'function qrUpdateCount(){var n=qrBoxes().filter(function(b){return b.checked;}).length;'
        'var el=document.getElementById("qr-selected-count");if(el)el.textContent="已选 "+n+" 项";'
        'var all=document.getElementById("qr-check-all");'
        'if(all){var en=qrBoxes().filter(function(b){return !b.disabled;});'
        'all.checked=en.length>0&&en.every(function(b){return b.checked;});}}'
        'function qrSelectAll(){qrBoxes().forEach(function(b){if(!b.disabled)b.checked=true;});qrUpdateCount();}'
        'function qrSelectNone(){qrBoxes().forEach(function(b){b.checked=false;});qrUpdateCount();}'
        'function qrToggleAll(v){qrBoxes().forEach(function(b){if(!b.disabled)b.checked=!!v;});qrUpdateCount();}'
        'function qrConfirmDelete(){var n=qrBoxes().filter(function(b){return b.checked;}).length;'
        'if(!n){if(window.showFlashWarn)showFlashWarn("请至少勾选一条运行记录");return false;}'
        'return confirm("确定删除选中的 "+n+" 条运行记录？删除后不可恢复");}'
        'qrUpdateCount();'
        '</script></div>')
    return flash + run_form + table


def _render_runtime_tab() -> str:
    events = quality_store.list_runtime(limit=100)
    parts = [_render_runtime_event_item(ev) for ev in events]
    if not parts:
        parts = ['<div class="empty">暂无执行时检测记录（写入动作报表在用户真实执行时自动记录）</div>']
    return (
        '<div class="card"><div class="card-head"><h2>执行时检测记录</h2></div>'
        '<p class="muted">包含写入语句的报表不参与批量/规则/计划任务，仅在用户触发真实执行时逐子表/语句记录；'
        '缓存命中、预览、系统定时执行不记录。</p>'
        + "".join(parts) + '</div>')


def _render_scope_suffix(rule: dict, conn) -> str:
    scope = rule.get("scope_type") or "all"
    if scope == "all":
        return "全部报表"
    if scope == "category":
        cat = db.get_category(conn, rule.get("category_id")) \
            if rule.get("category_id") else None
        return f"分类：{(cat or {}).get('name') or ('#' + str(rule.get('category_id')))}"
    ids = rule.get("report_ids") or []
    return f"指定报表（{len(ids)} 个）"


def _render_rules_tab(conn, flash: str) -> str:
    rules = db.get_quality_rules(conn)
    rows = []
    for r in rules:
        rid = int(r["id"])
        enabled = int(r.get("enabled", 1) or 0)
        rows.append(
            f"<tr><td>{_escape(r.get('name') or '')}</td>"
            f"<td>{_escape(_render_scope_suffix(r, conn))}</td>"
            f"<td><span class='badge badge-neutral'>自动排除</span></td>"
            f"<td>{'<span class=\"badge badge-ok\">启用</span>' if enabled else '<span class=\"badge badge-neutral\">停用</span>'}</td>"
            f"<td class='ops-cell'>"
            f"<form method='post' action='/quality/run' style='display:inline'>"
            f"<input type='hidden' name='rule_id' value='{rid}'>"
            f"<button type='submit' class='btn btn-primary btn-sm'>立即检测</button></form> "
            f"<a class='btn btn-outline btn-sm' href='/quality/rules/{rid}/edit'>编辑</a> "
            f"<a class='btn btn-outline btn-sm' href='/config/scheduler/new?quality_rule_id={rid}'>加入计划任务</a> "
            f"<form method='post' action='/quality/rules/{rid}/delete' style='display:inline' "
            f"onsubmit=\"return confirm('确定删除检测规则？关联计划任务将停止执行')\">"
            f"<button type='submit' class='btn btn-danger btn-sm'>删除</button></form>"
            f"</td></tr>")
    table = (
        '<div class="card"><div class="card-head"><h2>检测规则</h2>'
        '<div class="actions"><a class="btn btn-primary btn-sm" href="/quality/rules/new">+ 新建规则</a></div></div>'
        '<p class="muted">规则 = 检测范围（全部 / 分类 / 指定报表）；含写入语句的报表（即使只混在某个子表）整份自动排除。</p>'
        '<div class="table-wrap"><table><thead><tr><th>名称</th><th>范围</th><th>写入报表</th>'
        '<th>状态</th><th>操作</th></tr></thead><tbody>'
        + ("".join(rows) or '<tr><td colspan="5" class="empty-state">暂无检测规则</td></tr>')
        + '</tbody></table></div></div>')
    return flash + table


def _render_settings_tab(conn, flash: str) -> str:
    s = db.get_quality_settings(conn)
    fields = [
        ("connect_slow_ms", "连接慢阈值（ms）", s["connect_slow_ms"], 1, 86400000),
        ("exec_slow_ms", "运算慢阈值（ms）", s["exec_slow_ms"], 1, 86400000),
        ("probe_timeout_sec", "硬超时（秒）", s["probe_timeout_sec"], 1, 86400),
        ("max_concurrency", "检测并发数", s["max_concurrency"], 1, 16),
        ("retention_days", "结果默认保留（天，0=永久）", s["retention_days"], 0, 36500),
    ]
    inputs = "".join(
        f'<label>{_escape(label)}<input type="number" name="{key}" '
        f'value="{int(val)}" min="{lo}" max="{hi}" required></label>'
        for key, label, val, lo, hi in fields)
    retention_days = int(s["retention_days"])
    cleanup_btn_label = ("清理全部历史数据" if retention_days == 0
                         else f"清理 {retention_days} 天前数据")
    form = (
        '<div class="card"><div class="card-head"><h2>检测设置</h2></div>'
        '<p class="muted">全局默认值：代码提供兜底默认，这里可修改；连接池选择「使用全局默认值」时实时读取当前值，不复制快照。</p>'
        '<form method="post" action="/quality/settings" class="config-form">'
        f'<div class="grid-3 span-full">{inputs}</div>'
        '<div class="form-actions span-full"><button type="submit" class="btn btn-primary">保存默认值</button></div>'
        '</form></div>'
        '<div class="card"><div class="card-head"><h2>清理历史数据</h2></div>'
        '<p class="muted">检测结果以 JSON 文件存放于独立结果目录，不写入配置库、不使用 SQLite；支持自动清理与手动清理。</p>'
        '<form method="post" action="/quality/cleanup" style="display:flex;gap:10px;align-items:end;flex-wrap:wrap" '
        'onsubmit="return confirmQualityCleanup(this)">'
        f'<label>清理多少天前的数据<span class="field-hint">0 = 清理全部历史数据</span>'
        f'<input type="number" name="days" value="{retention_days}" min="0" required '
        f'oninput="syncQualityCleanupBtn(this.form)"></label>'
        f'<button type="submit" class="btn btn-danger">{_escape(cleanup_btn_label)}</button>'
        '</form>'
        '<script>'
        'function syncQualityCleanupBtn(form){'
        'var input=form.querySelector(\'input[name="days"]\');'
        'var btn=form.querySelector(\'button[type="submit"]\');'
        'if(!input||!btn)return;'
        'var days=parseInt(input.value||"0",10);'
        'if(days>0)btn.textContent="清理 "+days+" 天前数据";'
        'else if(days===0)btn.textContent="清理全部历史数据";'
        'else btn.textContent="清理 N 天前数据";}'
        'function confirmQualityCleanup(form){'
        'var days=parseInt((form.querySelector(\'input[name="days"]\')||{}).value||"0",10);'
        'if(days===0)return confirm("确定清理全部质量检测结果文件？清理后不可恢复");'
        'return confirm("确定清理 "+days+" 天前的质量检测结果文件？清理后不可恢复");}'
        'var qcForm=document.querySelector(\'form[action="/quality/cleanup"]\');'
        'if(qcForm)syncQualityCleanupBtn(qcForm);'
        '</script></div>')
    return flash + form


def render_quality_page(conn, tab: str = "runs", flash: str = None) -> str:
    flash_html = build_flash_html(flash) if flash else ""
    if tab not in ("runs", "rules", "settings", "runtime"):
        tab = "runs"
    tabs = [
        ("runs", "运行记录"), ("rules", "检测规则"),
        ("settings", "检测设置"), ("runtime", "执行时检测"),
    ]
    tab_html = '<div class="tabs">' + "".join(
        f'<a class="tab{" active" if key == tab else ""}" href="/quality?tab={key}">{_escape(label)}</a>'
        for key, label in tabs) + '</div>'
    if tab == "rules":
        body = _render_rules_tab(conn, flash_html)
    elif tab == "settings":
        body = _render_settings_tab(conn, flash_html)
    elif tab == "runtime":
        body = flash_html + _render_runtime_tab()
    else:
        body = _render_runs_tab(conn, flash_html)
    page = (
        render_page_header(title="SqlReport - 质量检测", active_nav="quality")
        + '<div class="page-head"><div><h1>质量检测</h1>'
        '<div class="sub">按报表与子表检测可用性、连接耗时与运算耗时；写入动作报表仅在实际执行时自动记录</div>'
        '</div><div class="actions">'
        '<a class="btn btn-outline" href="/config/pools">连接池阈值</a>'
        '</div></div>'
        + tab_html + body
        + render_page_footer())
    return page


def render_rule_form_page(conn, rule_id=None, flash: str = None) -> str:
    rule = db.get_quality_rule(conn, rule_id) if rule_id else None
    if rule_id and rule is None:
        rule_id = None
    rule = rule or {}
    name = _escape(rule.get("name") or "")
    scope = rule.get("scope_type") or "all"
    cat_id = rule.get("category_id")
    selected_ids = set(rule.get("report_ids") or [])
    enabled = int(rule.get("enabled", 1) or 0) if rule else 1
    cats = db.get_all_categories(conn)
    cat_opts = '<option value="">-- 请选择分类 --</option>' + "".join(
        f'<option value="{int(c["id"])}"'
        + (' selected' if cat_id is not None and int(cat_id) == int(c["id"]) else '')
        + f'>{_escape(c["name"])}</option>' for c in cats)
    reports = db.get_all_reports(conn)
    report_rows = []
    for r in reports:
        rid = int(r["id"])
        is_write = quality_check.is_write_report(r.get("sql_query") or "")
        checked = " checked" if rid in selected_ids and not is_write else ""
        disabled = " disabled" if is_write else ""
        tail = (' <span class="badge badge-neutral">含写入语句 · 自动排除</span>'
                if is_write else "")
        report_rows.append(
            f'<label class="check-inline"><input type="checkbox" name="report_ids" '
            f'value="{rid}"{checked}{disabled}> {_escape(r.get("name") or rid)}{tail}</label>')
    scope_opts = "".join(
        f'<option value="{key}"{" selected" if scope == key else ""}>{label}</option>'
        for key, label in (("all", "全部报表"), ("category", "按分类"),
                           ("reports", "指定报表")))
    title = "编辑检测规则" if rule_id else "新建检测规则"
    action = "/quality/rules/save"
    flash_html = build_flash_html(flash) if flash else ""
    body = (
        render_page_header(title=f"SqlReport - {title}", active_nav="quality")
        + f'<div class="page-head"><div><div class="crumb"><a href="/quality?tab=rules">质量检测</a> › {title}</div>'
        + f'<h1>{title}</h1></div></div>'
        + flash_html
        + '<div class="card"><form method="post" action="' + action + '" class="config-form">'
        + (f'<input type="hidden" name="rule_id" value="{int(rule_id)}">' if rule_id else '')
        + '<div class="grid-2 span-full">'
        + f'<label>规则名称<input type="text" name="name" value="{name}" required></label>'
        + f'<label>范围类型<select name="scope_type" id="q-scope" onchange="syncQualityScope()">{scope_opts}</select></label>'
        + '</div>'
        + '<div id="q-scope-cat" class="span-full" style="display:none"><label>分类<select name="category_id">'
        + cat_opts + '</select></label></div>'
        + '<div id="q-scope-reports" class="span-full" style="display:none"><label>选择报表（含写入语句的报表不可选）</label><div>'
        + "".join(report_rows) + '</div></div>'
        + '<div class="span-full"><label class="check-inline"><input type="checkbox" name="enabled" value="1"'
        + (' checked' if enabled else '') + '> 启用</label></div>'
        + '<div class="flash flash-warn span-full">保存后：批量/规则/计划任务均不会执行含写入语句的报表；写报表仅在用户实际执行报表时自动按子表/语句记录检测结果。</div>'
        + '<div class="form-actions span-full"><button type="submit" class="btn btn-primary">保存</button>'
        + '<a href="/quality?tab=rules" class="cancel">取消</a></div>'
        + '</form></div>'
        + render_page_footer(extra_js=(
            "function syncQualityScope(){"
            "var v=document.getElementById('q-scope').value;"
            "document.getElementById('q-scope-cat').style.display=(v==='category')?'':'none';"
            "document.getElementById('q-scope-reports').style.display=(v==='reports')?'':'none';}"
            "syncQualityScope();")))
    return body


def _parse_report_ids(form_body: str) -> list:
    qs = urllib.parse.parse_qs(form_body or "", keep_blank_values=True)
    out = []
    for x in qs.get("report_ids") or []:
        for y in str(x).split(","):
            y = y.strip()
            if y.isdigit() and int(y) not in out:
                out.append(int(y))
    return out


def handle_request(conn, method: str, path: str, query: str,
                   form_body: str = None, session_user=None) -> tuple:
    qs = urllib.parse.parse_qs(query or "", keep_blank_values=True)
    flash = qs.get("flash", [None])[0]
    if method == "GET":
        if path in ("/quality", "/quality/"):
            tab = qs.get("tab", ["runs"])[0]
            return 200, render_quality_page(conn, tab=tab, flash=flash), {}
        if path == "/quality/run/status":
            run_id = qs.get("id", [None])[0]
            doc = quality_store.get_run(run_id) if run_id else None
            if doc is None:
                return (404, json.dumps({"error": "运行记录不存在"},
                                        ensure_ascii=False),
                        {"Content-Type": "application/json; charset=utf-8",
                         "Cache-Control": "no-store"})
            payload = {
                "meta": doc["meta"],
                "html": _render_run_detail_body(doc["meta"], doc["results"]),
            }
            return (200, json.dumps(payload, ensure_ascii=False),
                    {"Content-Type": "application/json; charset=utf-8",
                     "Cache-Control": "no-store"})
        if path == "/quality/report":
            rid = (qs.get("id", [""])[0] or "").strip()
            if not rid.isdigit():
                return _flash_redirect("/quality", "错误: 缺少报表 ID")
            cols_raw = (qs.get("cols", [""])[0] or "").strip()
            cols_param = ("cols=" + urllib.parse.quote(cols_raw, safe="")
                          if cols_raw else "")
            page = render_report_quality_page(conn, int(rid),
                                              cols_param=cols_param)
            if page is None:
                return _flash_redirect("/quality", "错误: 报表不存在")
            return 200, page, {}
        if path == "/quality/run":
            run_id = qs.get("id", [None])[0]
            page = render_run_detail_page(conn, run_id) if run_id else None
            if page is None:
                return 302, "/quality?flash=错误: 运行记录不存在", {}
            return 200, page, {}
        if path == "/quality/rules/new":
            return 200, render_rule_form_page(conn, flash=flash), {}
        m = re.match(r"^/quality/rules/(\d+)/edit$", path)
        if m:
            return 200, render_rule_form_page(
                conn, rule_id=int(m.group(1)), flash=flash), {}
        return 302, "/quality", {}

    if method == "POST":
        qs_post = urllib.parse.parse_qs(form_body or "", keep_blank_values=True)
        if path == "/quality/run":
            try:
                rule_id = (qs_post.get("rule_id", [""])[0] or "").strip()
                report_id = (qs_post.get("report_id", [""])[0] or "").strip()
                report_ids = _parse_report_ids(form_body)
                if report_id.isdigit() and int(report_id) not in report_ids:
                    report_ids.append(int(report_id))
                if rule_id.isdigit():
                    run_id = quality_check.submit_run(
                        conn, rule_id=int(rule_id),
                        trigger_user=session_user)
                else:
                    if not report_ids:
                        return _flash_redirect("/quality", "错误: 请选择检测规则或报表")
                    included, skipped = quality_check.resolve_report_ids(
                        conn, report_ids)
                    if not included:
                        if skipped:
                            return _flash_redirect(
                                "/quality",
                                "错误: 所选报表均含写入动作语句，仅在实际执行时自动检测")
                        return _flash_redirect("/quality", "错误: 未找到可检测报表")
                    source_rid = (int(report_id) if report_id.isdigit()
                                  else (report_ids[0]
                                        if len(report_ids) == 1 else None))
                    run_id = quality_check.submit_run(
                        conn, report_ids=report_ids,
                        trigger_user=session_user,
                        source_report_id=source_rid)
                return 302, f"/quality/run?id={urllib.parse.quote(run_id)}", {}
            except Exception as e:
                return _flash_redirect("/quality", f"错误: {e}")
        if path == "/quality/settings":
            vals = {}
            for key in config_db.QUALITY_SETTINGS_DEFAULTS:
                vals[key] = qs_post.get(key, [""])[0]
            try:
                db.update_quality_settings(conn, vals, session_user=session_user)
                return _flash_redirect("/quality?tab=settings", "检测默认设置已保存")
            except Exception as e:
                return _flash_redirect("/quality?tab=settings", f"错误: {e}")
        if path == "/quality/cleanup":
            try:
                days = int(qs_post.get("days", ["0"])[0])
                if days < 0:
                    return _flash_redirect("/quality?tab=settings",
                                           "错误: 清理天数不能小于 0")
                stats = quality_store.cleanup_old(days)
                scope = "全部" if days == 0 else f"{days} 天前"
                msg = (f"已清理{scope}数据：运行记录目录 "
                       f"{stats.get('removed_runs', 0)} 个，执行时记录目录 "
                       f"{stats.get('removed_runtime', 0)} 个")
                return _flash_redirect("/quality?tab=settings", msg)
            except Exception as e:
                return _flash_redirect("/quality?tab=settings", f"错误: {e}")
        if path == "/quality/runs/delete":
            try:
                run_ids = qs_post.get("run_ids") or []
                if not run_ids:
                    return _flash_redirect("/quality", "错误: 请先勾选要删除的运行记录")
                stats = quality_store.delete_runs(run_ids)
                msg = f"已删除 {stats.get('removed', 0)} 条运行记录"
                if stats.get("skipped_running"):
                    msg += f"，跳过运行中 {stats['skipped_running']} 条"
                if stats.get("missing"):
                    msg += f"，{stats['missing']} 条不存在"
                return _flash_redirect("/quality", msg)
            except Exception as e:
                return _flash_redirect("/quality", f"错误: {e}")
        if path == "/quality/rules/save":
            try:
                rule_id_s = (qs_post.get("rule_id", [""])[0] or "").strip()
                rule_id = int(rule_id_s) if rule_id_s.isdigit() else None
                name = (qs_post.get("name", [""])[0] or "").strip()
                scope = (qs_post.get("scope_type", ["all"])[0] or "all")
                category_id = (qs_post.get("category_id", [""])[0] or "").strip() or None
                enabled = 1 if qs_post.get("enabled") else 0
                report_ids = _parse_report_ids(form_body)
                db.save_quality_rule(
                    conn, name=name, scope_type=scope,
                    category_id=category_id, report_ids=report_ids,
                    enabled=enabled, rule_id=rule_id, session_user=session_user)
                return _flash_redirect("/quality?tab=rules",
                                       f"检测规则「{name}」已保存")
            except Exception as e:
                back = "/quality/rules/new"
                if qs_post.get("rule_id", [""])[0].isdigit():
                    back = f"/quality/rules/{qs_post['rule_id'][0]}/edit"
                return _flash_redirect(back, f"错误: {e}")
        m = re.match(r"^/quality/rules/(\d+)/delete$", path)
        if m:
            ok = db.delete_quality_rule(conn, int(m.group(1)),
                                        session_user=session_user)
            return _flash_redirect(
                "/quality?tab=rules", "检测规则已删除" if ok else "错误: 规则不存在")
    return 302, "/quality", {}
