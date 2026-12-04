// 嵌套筛选「值怎么写」三层帮助 · 生产页 E2E（报告页 规则页签）
// 覆盖：入口显隐（字段/为空不渲染）、PC 浮层/侧栏、平板 60vh、移动 85vh、
// 内容按 op/vtype 过滤、实时解析预览、data-fill 填入、Esc/遮罩/✕ 关闭与焦点归还。
// 用法: BASE=http://127.0.0.1:8099 CDP_PORT=9411 node scripts/ui-v2/e2e/nested-help-check.mjs
// 前置: 测试环境已启动（./test_env.sh start）+ headless Chrome 开着 CDP 端口
const BASE = process.env.BASE || 'http://127.0.0.1:8107';
const PORT = process.env.CDP_PORT || 9467;
const REPORT_ID = process.env.REPORT_ID || '4';
const OUT = process.env.OUT || 'run-logs/ui-v2';
import fs from 'fs';
import path from 'path';
fs.mkdirSync(OUT, { recursive: true });
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function main() {
  let list;
  for (let i = 0; i < 60; i++) {
    try { list = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json(); break; }
    catch (e) { await sleep(250); }
  }
  if (!list) throw new Error('CDP 未就绪');
  const ws = new WebSocket(list.webSocketDebuggerUrl);
  let id = 0; const pending = new Map(); const errors = [];
  const send = (m, p = {}) => new Promise((res, rej) => {
    const i = ++id; pending.set(i, { res, rej });
    ws.send(JSON.stringify({ id: i, method: m, params: p }));
    setTimeout(() => { if (pending.has(i)) { pending.delete(i); rej(new Error('timeout ' + m)); } }, 20000);
  });
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { const x = pending.get(m.id); pending.delete(m.id); m.error ? x.rej(new Error(m.error.message)) : x.res(m.result); }
    else if (m.method === 'Runtime.exceptionThrown') errors.push((m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text || '').slice(0, 300));
    else if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map(a => a.value || a.description || '').join(' ').slice(0, 300));
  };
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  await send('Page.enable'); await send('Runtime.enable');
  const ev = async expr => {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const results = [];
  const check = (n, ok, x) => results.push({ name: n, ok: !!ok, extra: x === undefined ? '' : x });
  const shot = async name => {
    const r = await send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(path.join(OUT, `${name}.png`), Buffer.from(r.data, 'base64'));
  };

  async function loginAndOpenRules(width, height, mobile) {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: !!mobile });
    await send('Emulation.setTouchEmulationEnabled', { enabled: !!mobile, maxTouchPoints: mobile ? 5 : 1 });
    await send('Page.navigate', { url: BASE + '/login' }); await sleep(700);
    await ev(`document.querySelector('input[name=username]').value='admin';document.querySelector('input[name=password]').value='admin123';document.querySelector('form').submit();`);
    await sleep(1200);
    await send('Page.navigate', { url: `${BASE}/report?id=${REPORT_ID}` }); await sleep(1400);
    await ev(`typeof gotoTab==='function' && gotoTab('rules');'ok'`); await sleep(400);
  }

  /* ---------------- PC ---------------- */
  await loginAndOpenRules(1440, 900, false);
  // 默认报表可能没有嵌套条件，先造一组再断言入口
  await ev(`nfState={op:'and',conditions:[{col:NF_COLS[0],op:'contains',value:'',value_type:'literal'}]};nfRender();'ok'`);
  await sleep(150);

  let base = JSON.parse(await ev(`JSON.stringify({
    leaves: document.querySelectorAll('#nf-tree .nf-leaf').length,
    helps: document.querySelectorAll('#nf-tree .nf-help-btn').length,
    root: !!document.getElementById('nf-help-root'),
    pop: !!document.getElementById('nf-help-pop'),
    panel: !!document.getElementById('nf-help-panel')
  })`));
  check('PC：帮助容器渲染且入口只在可填值的行', base.root && base.pop && base.panel && base.helps > 0, JSON.stringify(base));

  // 造一组覆盖各分支的条件
  await ev(`nfState={op:'and',conditions:[
    {col:NF_COLS[0],op:'contains',value:'',value_type:'literal'},
    {col:NF_COLS[0],op:'gte',value:"date_sub(now(),30,'day')",value_type:'literal'},
    {col:NF_COLS[0],op:'gt',value:'B*2',value_type:'expr'},
    {col:NF_COLS[0],op:'contains',value:'',value_type:'field'},
    {col:NF_COLS[0],op:'isempty',value:'',value_type:'literal'}
  ]};nfRender();'ok'`);
  await sleep(200);

  let counts = JSON.parse(await ev(`JSON.stringify({
    helps: document.querySelectorAll('#nf-tree .nf-help-btn').length,
    fieldHelp: document.querySelectorAll('#nf-tree .nf-leaf[data-path="3"] .nf-help-btn').length,
    emptyHelp: document.querySelectorAll('#nf-tree .nf-leaf[data-path="4"] .nf-help-btn').length
  })`));
  check('PC：字段/为空行不渲染入口', counts.helps === 3 && counts.fieldHelp === 0 && counts.emptyHelp === 0, JSON.stringify(counts));

  // 打开第 1 行帮助
  await ev(`document.querySelector('#nf-tree .nf-leaf[data-path="0"] .nf-help-btn').click();'ok'`);
  await sleep(250);
  let l1 = JSON.parse(await ev(`JSON.stringify({
    on: document.getElementById('nf-help-pop').classList.contains('on'),
    title: document.getElementById('nf-help-pop-title').textContent,
    secs: document.querySelectorAll('#nf-help-pop-body .nf-help-sec').length,
    openSecs: document.querySelectorAll('#nf-help-pop-body .nf-help-sec[open]').length,
    chips: document.querySelectorAll('#nf-help-pop-body .nf-help-chip').length,
    prev: document.getElementById('nf-help-pop-prev').textContent,
    expanded: document.querySelector('#nf-tree .nf-leaf[data-path="0"] .nf-help-btn').getAttribute('aria-expanded'),
    h: document.getElementById('nf-help-pop').getBoundingClientRect().height,
    vh: innerHeight
  })`));
  check('PC L1：浮层打开、标题跟随操作符', l1.on && l1.title === '包含 · 文本怎么写', JSON.stringify(l1));
  check('PC L1：只保留当前条件相关分区（2）且首项展开', l1.secs === 2 && l1.openSecs === 1, `secs=${l1.secs} open=${l1.openSecs}`);
  check('PC L1：高度受控、不超视口', l1.h <= Math.min(l1.vh * 0.6, 420) + 2, `h=${l1.h} vh=${l1.vh}`);
  check('PC L1：aria-expanded 同步', l1.expanded === 'true', l1.expanded);

  // 入口必须嵌在输入框内；浮层不得盖住触发按钮
  let geo = JSON.parse(await ev(`(function(){
    var b=document.querySelector('#nf-tree .nf-leaf[data-path="1"] .nf-help-btn');
    var i=document.querySelector('#nf-tree .nf-leaf[data-path="1"] .nf-val');
    var pr=document.getElementById('nf-help-pop').getBoundingClientRect();
    var br=b.getBoundingClientRect(), ir=i.getBoundingClientRect();
    return JSON.stringify({btnInInput: br.right<=ir.right+1 && br.left>=ir.left,
      noCover: pr.bottom<=br.top+1 || pr.top>=br.bottom-1,
      pr:[Math.round(pr.top),Math.round(pr.bottom)], br:[Math.round(br.top),Math.round(br.bottom)]});
  })()`));
  check('PC：ƒx 嵌在输入框内', geo.btnInInput, JSON.stringify(geo));
  check('PC L1：浮层不遮挡触发按钮', geo.noCover, JSON.stringify(geo));

  // 点 chip 填入
  await ev(`document.querySelector('#nf-help-pop-body .nf-help-chip').click();'ok'`);
  await sleep(150);
  let fill = JSON.parse(await ev(`JSON.stringify({
    v: document.querySelector('#nf-tree .nf-leaf[data-path="0"] .nf-val').value,
    json: JSON.parse(document.getElementById('nf-json').value).conditions[0].value,
    stillOpen: document.getElementById('nf-help-pop').classList.contains('on'),
    prev: document.getElementById('nf-help-pop-prev').textContent
  })`));
  check('PC：chip 一键填入并同步 JSON，浮层不关', fill.v === '张*' && fill.json === '张*' && fill.stillOpen, JSON.stringify(fill));

  // 日期预览
  await ev(`var i=document.querySelector('#nf-tree .nf-leaf[data-path="1"] .nf-val');i.value='';i.dispatchEvent(new Event('input',{bubbles:true}));
            document.querySelector('#nf-tree .nf-leaf[data-path="1"] .nf-help-btn').click();'ok'`);
  await sleep(200);
  let dateTitle = await ev(`document.getElementById('nf-help-pop-title').textContent`);
  await ev(`(function(){var c=document.querySelectorAll('#nf-help-pop-body .nf-help-chip');c[1].click();})();'ok'`);
  await sleep(150);
  let datePrev = await ev(`document.getElementById('nf-help-pop-prev').textContent`);
  check('PC：日期操作符标题正确', dateTitle.indexOf('大于等于') === 0, dateTitle);
  check('PC：日期表达式给出具体解析结果', /→\s*\d{4}-\d{2}-\d{2}/.test(datePrev), datePrev);

  // 在浮层打开的状态下继续编辑锚点输入框：浮层不关、预览实时更新
  await ev(`(function(){
    var i=document.querySelector('#nf-tree .nf-leaf[data-path="1"] .nf-val');
    i.click(); i.focus();
    i.value='now()';
    i.dispatchEvent(new Event('input',{bubbles:true}));
  })();'ok'`);
  await sleep(150);
  let live = JSON.parse(await ev(`JSON.stringify({
    open: document.getElementById('nf-help-pop').classList.contains('on'),
    prev: document.getElementById('nf-help-pop-prev').textContent
  })`));
  check('PC L1：编辑锚点输入框时浮层不关且预览实时更新', live.open && /→\s*\d{4}-\d{2}-\d{2}/.test(live.prev), JSON.stringify(live));

  await shot('nested-help-1-pc-popover');

  // 完整语法（PC 侧栏）
  await ev(`document.querySelector('#nf-help-pop .nf-help-link').click();'ok'`);
  await sleep(300);
  let panel = JSON.parse(await ev(`JSON.stringify({
    on: document.getElementById('nf-help-panel').classList.contains('on'),
    secs: document.querySelectorAll('#nf-help-panel-body .nf-help-sec').length,
    search: !!document.getElementById('nf-help-panel-search'),
    popClosed: !document.getElementById('nf-help-pop').classList.contains('on')
  })`));
  check('PC L2：右侧抽屉全量分区 + 搜索，且关闭 L1', panel.on && panel.secs === 8 && panel.search && panel.popClosed, JSON.stringify(panel));

  await ev(`var s=document.getElementById('nf-help-panel-search');s.value='字段';s.dispatchEvent(new Event('input',{bubbles:true}));'ok'`);
  let vis = await ev(`Array.prototype.filter.call(document.querySelectorAll('#nf-help-panel-body .nf-help-sec'),function(x){return x.style.display!=='none'}).length`);
  check('PC L2：搜索能过滤分区', vis === 2, '可见=' + vis);

  await ev(`document.querySelector('#nf-help-panel-body .nf-help-ins').click();'ok'`);
  await sleep(150);
  let panelFill = await ev(`document.querySelector('#nf-tree .nf-leaf[data-path="1"] .nf-val').value`);
  check('PC L2：「填入」写回发起帮助的输入框', panelFill.length > 0, panelFill);

  // 值类型切字段 → 入口消失（先关抽屉）
  await ev(`nfHelpManualClose(false);'ok'`);
  await sleep(100);
  await ev(`var s=document.querySelector('#nf-tree .nf-leaf[data-path="0"] .nf-vtype');s.value='field';s.dispatchEvent(new Event('change'));'ok'`);
  await sleep(200);
  let afterField = await ev(`document.querySelectorAll('#nf-tree .nf-leaf[data-path="0"] .nf-help-btn').length`);
  check('PC：切成字段后入口消失', afterField === 0, afterField);

  await ev(`nfState={op:'and',conditions:[
    {col:NF_COLS[0],op:'contains',value:'',value_type:'literal'},
    {col:NF_COLS[0],op:'gte',value:"date_sub(now(),30,'day')",value_type:'literal'}
  ]};nfRender();gotoTab('rules');'ok'`);
  await sleep(200);

  /* ---------------- 移动 ---------------- */
  await loginAndOpenRules(390, 844, true);
  await ev(`nfState={op:'and',conditions:[
    {col:NF_COLS[0],op:'contains',value:'',value_type:'literal'},
    {col:NF_COLS[0],op:'gte',value:"date_sub(now(),30,'day')",value_type:'literal'}
  ]};nfRender();'ok'`);
  await sleep(200);
  let m0 = JSON.parse(await ev(`JSON.stringify({w:innerWidth, coarse:matchMedia('(pointer:coarse)').matches, helps:document.querySelectorAll('#nf-tree .nf-help-btn').length})`));
  check('移动：触屏媒体查询生效', m0.coarse === true, JSON.stringify(m0));

  await ev(`document.querySelector('#nf-tree .nf-help-btn').click();'ok'`);
  await sleep(250);
  let m1 = JSON.parse(await ev(`JSON.stringify({
    sheet: document.getElementById('nf-help-sheet').classList.contains('on'),
    bd: document.getElementById('nf-help-backdrop').classList.contains('on'),
    size: document.getElementById('nf-help-sheet').getAttribute('data-size'),
    cur: document.getElementById('nf-help-current').textContent,
    btnW: document.querySelector('#nf-tree .nf-help-btn').getBoundingClientRect().width,
    top: document.getElementById('nf-help-sheet').getBoundingClientRect().top,
    vh: innerHeight
  })`));
  check('移动 L1：底部抽屉 + 遮罩 + 当前值回显', m1.sheet && m1.bd && m1.cur.indexOf('当前值') >= 0, JSON.stringify(m1));
  check('移动：入口触控热区 ≥40px', m1.btnW >= 40, 'w=' + m1.btnW);
  check('移动 L1：抽屉贴底且 85vh 以内', m1.top >= 0 && m1.top > m1.vh * 0.1, `top=${m1.top} vh=${m1.vh}`);

  await ev(`document.querySelector('#nf-help-sheet-body .nf-help-chip').click();'ok'`);
  await sleep(200);
  let mFill = JSON.parse(await ev(`JSON.stringify({
    v: document.querySelector('#nf-tree .nf-leaf[data-path="0"] .nf-val').value,
    cur: document.getElementById('nf-help-current').textContent
  })`));
  check('移动：chip 填入后顶部当前值同步', mFill.v.length > 0 && mFill.cur.indexOf(mFill.v) >= 0, JSON.stringify(mFill));

  await shot('nested-help-2-mobile-sheet');

  await ev(`document.querySelector('#nf-help-sheet-more').click();'ok'`);
  await sleep(300);
  let m2 = JSON.parse(await ev(`JSON.stringify({
    sheet: document.getElementById('nf-help-sheet').classList.contains('on'),
    size: document.getElementById('nf-help-sheet').getAttribute('data-size'),
    secs: document.querySelectorAll('#nf-help-sheet-body .nf-help-sec').length,
    search: !!document.querySelector('#nf-help-sheet-body .nf-help-search input'),
    moreHidden: document.getElementById('nf-help-sheet-more').hidden
  })`));
  check('移动 L2：全高抽屉 + 搜索，页脚不再显示“查看完整语法”', m2.sheet && m2.size === 'lg' && m2.secs === 8 && m2.search && m2.moreHidden, JSON.stringify(m2));

  await shot('nested-help-3-mobile-manual');

  await ev(`var i=document.querySelector('#nf-help-sheet-body .nf-help-search input');i.value='字段';i.dispatchEvent(new Event('input',{bubbles:true}));'ok'`);
  let mVis = await ev(`Array.prototype.filter.call(document.querySelectorAll('#nf-help-sheet-body .nf-help-sec'),function(x){return x.style.display!=='none'}).length`);
  check('移动 L2：搜索过滤', mVis === 2, '可见=' + mVis);

  await ev(`document.querySelector('#nf-help-sheet .nf-help-x').click();'ok'`);
  await sleep(200);
  let mClosed = await ev(`document.getElementById('nf-help-sheet').classList.contains('on') || document.getElementById('nf-help-backdrop').classList.contains('on')`);
  check('移动 L2：点 ✕ 能关闭', mClosed === false, 'open=' + mClosed);

  // L1 遮罩关闭
  await ev(`document.querySelector('#nf-tree .nf-help-btn').click();'ok'`);
  await sleep(150);
  await ev(`document.getElementById('nf-help-backdrop').click();'ok'`);
  await sleep(150);
  let mClosed2 = await ev(`document.getElementById('nf-help-sheet').classList.contains('on')`);
  check('移动 L1：点遮罩能关闭', mClosed2 === false, 'open=' + mClosed2);

  // Esc 关闭 + 焦点归还
  await ev(`document.querySelector('#nf-tree .nf-help-btn').click();'ok'`);
  await sleep(150);
  await ev(`document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));'ok'`);
  await sleep(150);
  let esc = JSON.parse(await ev(`JSON.stringify({
    open: document.getElementById('nf-help-sheet').classList.contains('on'),
    focus: document.activeElement && document.activeElement.className.indexOf('nf-help-btn') >= 0
  })`));
  check('移动：Esc 关闭且焦点回到入口', !esc.open && esc.focus, JSON.stringify(esc));

  /* ---------------- 平板 ---------------- */
  await loginAndOpenRules(820, 1180, true);
  await ev(`nfState={op:'and',conditions:[{col:NF_COLS[0],op:'contains',value:'',value_type:'literal'}]};nfRender();'ok'`);
  await sleep(200);
  await ev(`document.querySelector('#nf-tree .nf-help-btn').click();'ok'`);
  await sleep(250);
  let t1 = JSON.parse(await ev(`JSON.stringify({
    coarse: matchMedia('(pointer:coarse)').matches,
    sheet: document.getElementById('nf-help-sheet').classList.contains('on'),
    size: document.getElementById('nf-help-sheet').getAttribute('data-size'),
    h: document.getElementById('nf-help-sheet').getBoundingClientRect().height,
    vh: innerHeight,
    w: document.getElementById('nf-help-sheet').getBoundingClientRect().width,
    vw: document.documentElement.clientWidth
  })`));
  check('平板 L1：60vh 抽屉且宽度充满视口', t1.coarse && t1.sheet && t1.size === 'md' && t1.h <= t1.vh * 0.62 && t1.w >= t1.vw - 1, JSON.stringify(t1));

  await shot('nested-help-4-tablet-sheet');

  await ev(`document.getElementById('nf-help-sheet-more').click();'ok'`);
  await sleep(250);
  let t2 = await ev(`document.getElementById('nf-help-sheet').getAttribute('data-size')`);
  check('平板 L2：升为全高抽屉', t2 === 'lg', t2);

  check('运行时无 JS 异常', errors.length === 0, errors.join(' | ').slice(0, 500));
  console.log(JSON.stringify(results, null, 1));
  const bad = results.filter(r => !r.ok);
  console.log(bad.length ? `FAIL ${bad.length}/${results.length}` : `PASS ${results.length}/${results.length}`);
  process.exit(bad.length ? 1 : 0);
}
main().catch(e => { console.error('ERR', e); process.exit(2); });
