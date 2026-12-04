// 嵌套筛选「空状态点【应用嵌套筛选】」端到端验证（BUG 2026-12-04）
// 规则被清空 / 从未配置时，根分组为空：点应用不得弹「存在空分组」，
// 不得提交表单、不得改动现有规则；已有条件但子分组为空时仍必须拦下。
// 用法: CDP_PORT=9411 node scripts/ui-v2/e2e/nested-empty-apply-check.mjs
// 可选: BASE=http://127.0.0.1:8099 REPORT_ID=1
const BASE = process.env.BASE || 'http://127.0.0.1:8099';
const REPORT_ID = process.env.REPORT_ID || '1';
const port = process.env.CDP_PORT || 9452;

const list = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
const ws = new WebSocket(list.webSocketDebuggerUrl);
let id = 0; const pending = new Map(); const errors = [];
const send = (m, p = {}) => new Promise((res, rej) => {
  const i = ++id; pending.set(i, { res, rej });
  ws.send(JSON.stringify({ id: i, method: m, params: p }));
  setTimeout(() => { if (pending.has(i)) { pending.delete(i); rej(new Error('timeout ' + m)); } }, 40000);
});
ws.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) {
    const x = pending.get(m.id); pending.delete(m.id);
    m.error ? x.rej(new Error(m.error.message)) : x.res(m.result);
  } else if (m.method === 'Runtime.exceptionThrown') {
    errors.push((m.params.exceptionDetails.exception?.description || '').slice(0, 200));
  } else if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
    errors.push(m.params.args.map(a => a.value || a.description || '').join(' ').slice(0, 200));
  }
};
const ev = async expr => (await send('Runtime.evaluate', { returnByValue: true, expression: expr, awaitPromise: true })).result.value;
const sleep = ms => new Promise(r => setTimeout(r, ms));

// 监控弹窗 / 表单提交，避免真实跳转
const instrument = `window.__nfAlerts=[];window.alert=function(m){window.__nfAlerts.push(String(m));};
window.__nfSubmits=0;var __ff=document.getElementById('ff');
if(__ff)__ff.submit=function(){window.__nfSubmits++;};'ok'`;
const emptyState = `nfState={op:'and',conditions:[]};nfRender();`;

await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
await send('Page.enable'); await send('Runtime.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
await send('Page.navigate', { url: BASE + '/login' }); await sleep(700);
await ev(`document.querySelector('input[name=username]').value='admin';document.querySelector('input[name=password]').value='admin123';document.querySelector('form').submit();`);
await sleep(1500);
await send('Page.navigate', { url: `${BASE}/report?id=${REPORT_ID}` }); await sleep(1500);

const gotoRules = `typeof gotoTab==='function' && gotoTab('rules');'ok'`;
await ev(gotoRules); await sleep(400);
await ev(instrument);

const results = {};
results['初始'] = await ev(`({
  empty: !(nfState.conditions && nfState.conditions.length),
  msg: document.getElementById('nf-msg').textContent,
  href: location.href
})`);

// ① 空状态第一次点应用：无弹窗、无提交、规则不变
await ev(`applyNestedFilter();'ok'`); await sleep(150);
results['空状态应用'] = await ev(`({
  alerts: __nfAlerts.slice(), submits: __nfSubmits,
  msg: document.getElementById('nf-msg').textContent,
  href: location.href, state: nfState,
  hasNfParam: location.search.indexOf('nested_filter') >= 0
})`);

// ② 同一状态连点第二次：仍必须保持无操作
await ev(`applyNestedFilter();'ok'`); await sleep(100);
results['空状态再点'] = await ev(`({
  alerts: __nfAlerts.slice(), submits: __nfSubmits,
  msg: document.getElementById('nf-msg').textContent
})`);

// ③ 合法条件：原应用逻辑必须仍然生效（写入 hidden input 并提交）
await ev(`nfState={op:'and',conditions:[
  {col:NF_COLS[0],op:'contains',value:'x',value_type:'literal'}
]};nfRender();applyNestedFilter();'ok'`); await sleep(150);
results['合法应用'] = await ev(`({
  alerts: __nfAlerts.slice(), submits: __nfSubmits,
  val: (document.querySelector('#ff input[name="nested_filter"]') || {}).value || null
})`);

// ④ 组合：已有合法条件但子分组为空 → 仍须提示修正且不提交
await ev(`nfState={op:'and',conditions:[
  {col:NF_COLS[0],op:'contains',value:'x',value_type:'literal'},
  {op:'or',conditions:[]}
]};nfRender();applyNestedFilter();'ok'`); await sleep(100);
results['空子分组'] = await ev(`({alerts: __nfAlerts.slice(), submits: __nfSubmits})`);

// ⑤ 无刷新换页后：内联脚本重放，空状态行为保持一致
await ev(`navigateTo(location.pathname+location.search);'ok'`); await sleep(1600);
await ev(gotoRules); await sleep(300);
await ev(instrument + ';' + emptyState); await sleep(100);
await ev(`applyNestedFilter();'ok'`); await sleep(150);
results['换页后空状态'] = await ev(`({
  alerts: __nfAlerts.slice(), submits: __nfSubmits,
  msg: document.getElementById('nf-msg').textContent
})`);

// ⑥ 390px 移动端：同一状态同样不得弹窗/提交
await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
await sleep(200); await ev(gotoRules); await sleep(300);
await ev(instrument + ';' + emptyState); await sleep(100);
await ev(`applyNestedFilter();'ok'`); await sleep(150);
results['移动端空状态'] = await ev(`({
  alerts: __nfAlerts.slice(), submits: __nfSubmits,
  msg: document.getElementById('nf-msg').textContent
})`);

// ---- 断言 ----
const fails = [];
const ok = (cond, msg) => { if (!cond) fails.push(msg); };
ok(results['初始'].empty, `默认报表应无嵌套筛选（根分组为空），实际 ${JSON.stringify(results['初始'])}`);
ok(results['空状态应用'].alerts.length === 0,
  `空状态点应用不得弹窗，实际 ${JSON.stringify(results['空状态应用'].alerts)}`);
ok(results['空状态应用'].submits === 0, `空状态点应用不得提交，实际 ${results['空状态应用'].submits}`);
ok(results['空状态应用'].msg === '', `空状态不应显示校验错误，实际「${results['空状态应用'].msg}」`);
ok(results['空状态应用'].href === results['初始'].href && !results['空状态应用'].hasNfParam,
  '空状态点应用不得改变 URL 或写入 nested_filter');
ok(results['空状态再点'].alerts.length === 0 && results['空状态再点'].submits === 0,
  `连点仍应无操作，实际 ${JSON.stringify(results['空状态再点'])}`);
ok(results['合法应用'].submits === 1 && results['合法应用'].alerts.length === 0,
  `合法条件应正常提交一次，实际 ${JSON.stringify(results['合法应用'])}`);
ok(results['合法应用'].val && JSON.parse(results['合法应用'].val).conditions.length === 1,
  `合法条件应写入 hidden input，实际 ${results['合法应用'].val}`);
ok(results['空子分组'].alerts.length === 1
  && results['空子分组'].alerts[0].indexOf('存在空分组') >= 0
  && results['空子分组'].submits === 1,
  `有内容的空子分组仍须拦截，实际 ${JSON.stringify(results['空子分组'])}`);
ok(results['换页后空状态'].alerts.length === 0 && results['换页后空状态'].submits === 0
  && results['换页后空状态'].msg === '',
  `换页后空状态仍应无操作，实际 ${JSON.stringify(results['换页后空状态'])}`);
ok(results['移动端空状态'].alerts.length === 0 && results['移动端空状态'].submits === 0,
  `移动端空状态仍应无操作，实际 ${JSON.stringify(results['移动端空状态'])}`);
ok(errors.length === 0, `控制台异常：${errors.join(' | ')}`);

console.log(JSON.stringify({ results, errors, fails }, null, 1));
ws.close();
process.exit(fails.length ? 1 : 0);
