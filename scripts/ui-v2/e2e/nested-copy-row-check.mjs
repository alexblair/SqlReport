// 嵌套条件【复制一行】端到端验证：根层 / 嵌套分组 / 深拷贝 / 换页重放 / 移动端
// 用法: CDP_PORT=9411 node scripts/ui-v2/e2e/nested-copy-row-check.mjs
const BASE = process.env.BASE || 'http://127.0.0.1:8099';
const REPORT_ID = process.env.REPORT_ID || '4';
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

await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
await send('Page.enable'); await send('Runtime.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
await send('Page.navigate', { url: BASE + '/login' }); await sleep(700);
await ev(`document.querySelector('input[name=username]').value='admin';document.querySelector('input[name=password]').value='admin123';document.querySelector('form').submit();`);
await sleep(1500);
await send('Page.navigate', { url: `${BASE}/report?id=${REPORT_ID}` }); await sleep(1500);

const gotoRules = `typeof gotoTab==='function' && gotoTab('rules');'ok'`;
await ev(gotoRules); await sleep(400);

// 固定一份含根层规则 + 嵌套 OR 分组的条件树
const setup = `nfState={op:'and',conditions:[
  {col:NF_COLS[0],op:'contains',value:'根层规则',value_type:'literal'},
  {op:'or',conditions:[
    {col:NF_COLS[0],op:'contains',value:'嵌套一',value_type:'literal'},
    {col:NF_COLS[0],op:'contains',value:'嵌套二',value_type:'literal'}
  ]}
]};nfRender();'ok'`;
await ev(setup);

await ev(`window.__nf={
  leaves:(sel)=>{const el=document.querySelector(sel);return el?[...el.children].filter(c=>c.classList.contains('nf-leaf')):[];},
  json:()=>JSON.parse(document.getElementById('nf-json').value),
  btn:(path)=>document.querySelector('#nf-tree [data-path="'+path+'"] .nf-copy')
};'ok'`);

const results = {};
results['初始'] = await ev(`({
  root:__nf.leaves('#nf-tree > .nf-group > .nf-children').length,
  or:__nf.leaves('#nf-tree .nf-group[data-path="1"] > .nf-children').length,
  buttons:document.querySelectorAll('#nf-tree .nf-copy').length
})`);

// ① 根层复制：追加到根层末尾
await ev(`__nf.btn('0').click();'ok'`); await sleep(150);
results['根层复制后'] = await ev(`({
  root:__nf.leaves('#nf-tree > .nf-group > .nf-children').length,
  or:__nf.leaves('#nf-tree .nf-group[data-path="1"] > .nf-children').length,
  json:__nf.json()
})`);
results['根层复制高亮'] = await ev(`document.querySelector('#nf-tree [data-path="2"]').classList.contains('nf-copied')`);

// ② 深拷贝：改副本值，原行不受影响
await ev(`(()=>{const inp=document.querySelector('#nf-tree [data-path="2"] input.nf-val');
  inp.value='改过的根层规则';nfSetVal(inp);return 'ok';})()`);
results['深拷贝取值'] = await ev(`(()=>{const j=__nf.json();return {原值:j.conditions[0].value,副本值:j.conditions[2].value};})()`);

// ③ 嵌套 OR 组内复制：只追加到该分组末尾
await ev(`__nf.btn('1.0').click();'ok'`); await sleep(150);
results['嵌套复制后'] = await ev(`({
  root:__nf.leaves('#nf-tree > .nf-group > .nf-children').length,
  or:__nf.leaves('#nf-tree .nf-group[data-path="1"] > .nf-children').length,
  orLast:__nf.json().conditions[1].conditions.at(-1).value
})`);

// ④ 同一行连点两次
await ev(`__nf.btn('1.2').click();__nf.btn('1.2').click();'ok'`); await sleep(150);
results['连点两次后OR条数'] = await ev(`__nf.leaves('#nf-tree .nf-group[data-path="1"] > .nf-children').length`);

// ⑤ 无刷新换页后：内联脚本重放，复制按钮仍可用
await ev(`navigateTo(location.pathname+location.search);'ok'`); await sleep(1600);
await ev(gotoRules); await sleep(300);
await ev(setup);
results['换页后'] = await ev(`({
  fn:[typeof nfCopyNode,typeof nfRender].join(','),
  buttons:document.querySelectorAll('#nf-tree .nf-copy').length
})`);
await ev(`__nf.btn('0').click();'ok'`); await sleep(150);
results['换页后复制'] = await ev(`__nf.leaves('#nf-tree > .nf-group > .nf-children').length`);

// ⑥ 390px 移动端：按钮可见可点
await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
await sleep(200); await ev(gotoRules); await sleep(300);
results['移动端按钮'] = await ev(`(()=>{const b=document.querySelector('#nf-tree .nf-copy');if(!b)return '无按钮';
  const r=b.getBoundingClientRect();return {w:Math.round(r.width),h:Math.round(r.height),display:getComputedStyle(b).display};})()`);
await ev(`__nf.btn('0').click();'ok'`); await sleep(150);
results['移动端复制后'] = await ev(`__nf.leaves('#nf-tree > .nf-group > .nf-children').length`);

// ---- 断言 ----
const fails = [];
const ok = (cond, msg) => { if (!cond) fails.push(msg); };
ok(results['初始'].buttons === 3, `初始应有 3 个复制按钮，实际 ${results['初始'].buttons}`);
ok(results['根层复制后'].root === 2 && results['根层复制后'].or === 2,
  `根层复制后应 root=2/or=2，实际 ${results['根层复制后'].root}/${results['根层复制后'].or}`);
ok(results['根层复制后'].json.conditions.length === 3
  && results['根层复制后'].json.conditions[2].value === '根层规则',
  '根层复制应把相同规则追加到根层末尾');
ok(results['根层复制高亮'] === true, '新行应带 nf-copied 短暂高亮');
ok(results['深拷贝取值'].原值 === '根层规则' && results['深拷贝取值'].副本值 === '改过的根层规则',
  '改副本值不得影响原行（深拷贝）');
ok(results['嵌套复制后'].root === 2 && results['嵌套复制后'].or === 3
  && results['嵌套复制后'].orLast === '嵌套一',
  '嵌套分组复制应只追加到该分组末尾');
ok(results['连点两次后OR条数'] === 5, `连点两次后 OR 应有 5 条，实际 ${results['连点两次后OR条数']}`);
ok(results['换页后'].fn === 'function,function', `换页后 nfCopyNode/nfRender 应重放，实际 ${results['换页后'].fn}`);
ok(results['换页后'].buttons === 3, `换页后应重新渲染 3 个复制按钮，实际 ${results['换页后'].buttons}`);
ok(results['换页后复制'] === 2, `换页后复制应生效，实际 root=${results['换页后复制']}`);
ok(results['移动端按钮'].w > 0 && results['移动端按钮'].display !== 'none',
  `移动端按钮应可见，实际 ${JSON.stringify(results['移动端按钮'])}`);
ok(results['移动端复制后'] === 3, `移动端复制应生效，实际 root=${results['移动端复制后']}`);
ok(errors.length === 0, `控制台异常：${errors.join(' | ')}`);

console.log(JSON.stringify({ results, errors, fails }, null, 1));
ws.close();
process.exit(fails.length ? 1 : 0);
