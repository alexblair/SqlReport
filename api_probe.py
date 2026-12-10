"""免登录 API 接口探针页。

服务端只负责注入「当前启用的接口列表」与页面骨架；实际探测在浏览器端串行
执行（浏览器无登录凭据，仅做 GET 只读请求）。状态判定、数据展开与响应式
布局见 _PROBE_JS / _PROBE_CSS，确认稿见
docs/compose/spec/2026-12-10-api-probe-confirm.html。
"""
import json

import config_db

# 单个接口响应最多展示的字符数（超出截断提示，避免大响应撑爆页面）
_MAX_DATA_CHARS = 512 * 1024
# 单次探测超时（毫秒）
_TIMEOUT_MS = 8000


def collect_endpoints(conn) -> list[dict]:
    """返回启用接口的探测清单：名称、地址、是否需鉴权。

    鉴权判定与 api_handler._endpoint_valid_keys 同口径：有启用的 Key 记录
    或旧 api_key 列非空即视为需鉴权；两者皆空为公开放行。禁用接口不进入清单。
    """
    key_counts = config_db.get_api_key_counts(conn)
    out = []
    for ep in config_db.get_all_api_endpoints(conn):
        if not int(ep.get("enabled", 1) or 0):
            continue
        auth_required = bool(key_counts.get(ep["id"])) or bool(
            str(ep.get("api_key") or "").strip())
        # 存储层已统一为 /api/ 前缀（config._normalize_api_url_path），
        # 这里只补历史数据的前导斜杠，不能再调 ensure_api_prefix（会变成 /api/api/...）。
        raw_path = str(ep.get("url_path") or "").strip()
        path = raw_path if raw_path.startswith("/") else ("/" + raw_path if raw_path else "")
        out.append({
            "name": str(ep.get("name") or ""),
            "path": path,
            "auth": auth_required,
        })
    return out


def _embed_json(items: list[dict]) -> str:
    """安全嵌入 <script type="application/json">：转义结束标签防止提前闭合。"""
    return json.dumps(items, ensure_ascii=False).replace("</", "<\\/")


_PROBE_CSS = r"""
:root{
  --bg-app:#f4f6f9; --bg-surface:#ffffff; --bg-subtle:#f7f8fa; --bg-sunken:#f1f3f7;
  --line:#dde0e4; --line-soft:#e8eaee; --line-strong:#c1c4cb;
  --ink-1:#11151d; --ink-2:#555b68; --ink-3:#6c717c; --ink-4:#9a9ea7;
  --accent:#5d61e0; --accent-soft:#f4f6ff; --accent-line:#d1d9ff;
  --ok-ink:#00643a; --ok-soft:#e6f9ed; --ok-line:#b8e8cd;
  --info-ink:#005fad; --info-soft:#eaf6ff; --info-line:#bfe1f8;
  --danger-ink:#a9131f; --danger-soft:#ffefed; --danger-line:#f8cdc9;
  --code-bg:#0f131b; --code-border:#292e37; --code-ink:#e2e6ef;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:var(--bg-app);color:var(--ink-1);
  font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}
button{font:inherit;cursor:pointer}
input{font:inherit}
.wrap{max-width:1180px;margin:0 auto;padding:24px 16px 60px}
h1{font-size:22px;margin:0 0 6px}
.sub{color:var(--ink-2);font-size:13px;margin-bottom:20px}
.ap-run{background:var(--accent);color:#fff;border:0;border-radius:6px;
  padding:9px 18px;font-weight:600;min-height:40px}
.ap-run:disabled{background:var(--ink-4);cursor:not-allowed}
.ap-card{background:var(--bg-surface);border:1px solid var(--line);border-radius:10px;
  padding:16px 18px;margin-bottom:16px}
.ap-card-title{font-weight:600;font-size:15px;margin:0 0 12px}
.ap-fieldset{border:0;margin:0;padding:0}
.ap-legend{font-weight:600;font-size:14px;margin-bottom:10px}
.ap-opt{display:inline-flex;align-items:center;gap:6px;margin:0 18px 8px 0;white-space:nowrap}
.ap-opt input{accent-color:var(--accent);width:16px;height:16px}
.ap-input{border:1px solid var(--line-strong);border-radius:6px;padding:9px 10px;
  font:inherit;color:var(--ink-1);background:var(--bg-surface);width:340px}
.ap-input:disabled{background:var(--bg-sunken);color:var(--ink-4)}
.ap-preview{margin-top:10px;background:var(--bg-subtle);border:1px solid var(--line-soft);
  border-radius:6px;padding:9px 12px;color:var(--ink-2);font-size:13px;word-break:break-all}
.ap-preview code{color:var(--ink-1);font-family:ui-monospace,Consolas,monospace}
.ap-err{color:var(--danger-ink);font-size:13px;margin-top:8px;min-height:18px}
.ap-runrow{display:flex;align-items:center;gap:12px;margin-top:12px;flex-wrap:wrap}
.ap-progress{color:var(--ink-2);font-size:13px}
.ap-stats{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:14px}
.ap-stat{background:var(--bg-surface);border:1px solid var(--line);border-radius:8px;
  padding:10px 16px;min-width:112px;flex:1 1 112px}
.ap-stat b{display:block;font-size:22px;line-height:1.2}
.ap-stat span{color:var(--ink-2);font-size:12px}
.ap-stat.ok b{color:var(--ok-ink)}
.ap-stat.bad b{color:var(--danger-ink)}
.ap-list{border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--bg-surface)}
.ap-head,.ap-row{display:grid;
  grid-template-columns:34px 150px minmax(180px,1fr) 62px 118px minmax(160px,1fr) 92px;
  gap:0;align-items:start}
.ap-head{background:var(--bg-subtle);color:var(--ink-2);font-weight:600;font-size:13px}
.ap-head>div{padding:10px 12px;border-bottom:1px solid var(--line)}
.ap-row{border-bottom:1px solid var(--line-soft);font-size:13px}
.ap-row:last-child{border-bottom:0}
.ap-row>.ap-cell{padding:10px 12px;min-width:0}
.ap-path{font-family:ui-monospace,Consolas,monospace;color:var(--ink-2);word-break:break-all}
.ap-detail{color:var(--ink-2);font-size:12px;word-break:break-word}
.ap-badge{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;
  font-weight:600;white-space:nowrap;border:1px solid transparent}
.b-wait{background:var(--bg-sunken);color:var(--ink-3);border-color:var(--line)}
.b-run{background:var(--accent-soft);color:var(--accent);border-color:var(--accent-line)}
.b-ok{background:var(--ok-soft);color:var(--ok-ink);border-color:var(--ok-line)}
.b-auth{background:var(--info-soft);color:var(--info-ink);border-color:var(--info-line)}
.b-bad{background:var(--danger-soft);color:var(--danger-ink);border-color:var(--danger-line)}
.ap-view{background:var(--bg-surface);color:var(--accent);border:1px solid var(--accent-line);
  font-size:12px;padding:5px 10px;min-height:32px;border-radius:6px;cursor:pointer;font-weight:600}
.ap-view:hover{background:var(--accent-soft)}
.ap-data{grid-column:1/-1;background:var(--bg-subtle);border-top:1px solid var(--line-soft);padding:12px}
.ap-data[hidden]{display:none}
.ap-data-head{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:8px}
.ap-data-head b{font-size:12px}
.ap-close{background:transparent;color:var(--ink-2);border:1px solid var(--line);
  font-size:12px;padding:3px 10px;min-height:30px;border-radius:6px;cursor:pointer}
.ap-pre{margin:0;background:var(--code-bg);color:var(--code-ink);border:1px solid var(--code-border);
  border-radius:6px;padding:12px;max-height:260px;overflow:auto;
  font:12px/1.5 ui-monospace,Consolas,monospace;white-space:pre-wrap;word-break:break-all}
.ap-empty{padding:24px;text-align:center;color:var(--ink-3)}
.ap-legend-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:10px}
.ap-legend-grid div{border:1px solid var(--line-soft);border-radius:6px;padding:8px 10px;font-size:12px}
.ap-note{color:var(--ink-3);font-size:12px;margin-top:12px}
.ap-muted{color:var(--ink-4)}
@media (max-width:1024px){
  .ap-head{display:none}
  .ap-row{grid-template-columns:1fr 1fr;gap:4px 10px;padding:12px;border-bottom:8px solid var(--bg-app)}
  .ap-row>.ap-cell{padding:3px 0}
  .ap-cell::before{content:attr(data-label);display:inline-block;min-width:62px;
    color:var(--ink-3);font-size:12px;vertical-align:top}
  .ap-c-no{grid-column:1/-1}
  .ap-c-no::before{content:'接口';}
  .ap-c-name,.ap-c-path{grid-column:1/-1}
  .ap-c-path::before{content:'地址';}
  .ap-c-st{grid-column:1}
  .ap-c-auth{grid-column:2}
  .ap-c-detail{grid-column:1/-1}
  .ap-c-act{grid-column:1/-1;margin-top:6px}
  .ap-view{width:100%;min-height:42px}
  .ap-input{width:100%}
  .ap-opt{margin-right:12px}
  .ap-stat{min-width:0}
  .ap-pre{max-height:220px}
}
"""

_PROBE_JS = r"""
(function(){
  'use strict';
  var DATA = JSON.parse(document.getElementById('probe-endpoints').textContent || '[]');
  var TIMEOUT = %d;
  var MAX_CHARS = %d;
  var $ = function(id){return document.getElementById(id);};
  function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
  function ready(fn){
    if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',fn);
    else fn();
  }
  function prefixValue(){
    var m=document.querySelector('input[name="probe-prefix"]:checked').value;
    if(m==='system')return location.origin;
    if(m==='synology')return 'https://alexblair.synology.me:999/';
    return $('probe-custom').value.trim();
  }
  function buildUrl(prefix,path){
    return prefix.replace(/\/+$/,'')+(path.charAt(0)==='/'?path:'/'+path);
  }
  function refreshPreview(){
    var p=prefixValue();
    var sample=DATA.length?DATA[0].path:'/api/fish/bidding/bidding_list_v2.json';
    $('probe-preview').textContent=p?buildUrl(p,sample):'（请填写自定义前缀）';
    $('probe-err').textContent='';
  }
  function cell(cls,label,html){
    return '<div class="ap-cell ap-'+cls+'" data-label="'+label+'">'+html+'</div>';
  }
  function renderRows(){
    if(!DATA.length){
      $('probe-rows').innerHTML='<div class="ap-empty">当前没有启用的 API 接口</div>';
      return;
    }
    var html='';
    DATA.forEach(function(ep,i){
      html+='<div class="ap-row" id="ap-row'+i+'">'
        +cell('c-no','序号',String(i+1))
        +cell('c-name','接口',esc(ep.name))
        +cell('c-path','地址','<span class="ap-path">'+esc(ep.path)+'</span>')
        +cell('c-auth','鉴权',ep.auth?'需鉴权':'公开')
        +cell('c-st','状态','<span class="ap-badge b-wait" id="ap-st'+i+'">待检测</span>')
        +cell('c-detail','详情','<span class="ap-detail" id="ap-dt'+i+'">—</span>')
        +cell('c-act','操作','<span id="ap-ac'+i+'"></span>')
        +'<div class="ap-data" id="ap-dp'+i+'" hidden>'
          +'<div class="ap-data-head"><b>接口响应数据（本次检测获取）</b>'
          +'<button type="button" class="ap-close" id="ap-cl'+i+'">收起</button></div>'
          +'<pre class="ap-pre" id="ap-pr'+i+'"></pre></div>'
        +'</div>';
    });
    $('probe-rows').innerHTML=html;
    DATA.forEach(function(ep,i){
      $('ap-cl'+i).addEventListener('click',function(){
        $('ap-dp'+i).hidden=true;
        $('ap-vw'+i).setAttribute('aria-expanded','false');
        $('ap-vw'+i).textContent='查看数据';
      });
    });
  }
  function truncate(text){
    if(text.length<=MAX_CHARS)return text;
    return text.slice(0,MAX_CHARS)+'\n…（数据过大，仅显示前 512KB）';
  }
  function bad(detail,ms,text){
    return {cls:'b-bad',label:'异常',detail:detail+(ms!=null?' · '+ms+'ms':''),text:text||''};
  }
  function probeOne(ep,prefix){
    var url=buildUrl(prefix,ep.path);
    url+=(url.indexOf('?')>=0?'&':'?')+'_probe='+Date.now();
    var ctrl=new AbortController();
    var timer=setTimeout(function(){ctrl.abort();},TIMEOUT);
    var t0=performance.now();
    function elapsed(){return Math.round(performance.now()-t0);}
    return fetch(url,{method:'GET',mode:'cors',credentials:'omit',cache:'no-store',
        headers:{'Accept':'application/json, text/csv, */*'},signal:ctrl.signal})
      .then(function(resp){
        return resp.text().then(function(text){
          var ms=elapsed();
          var ct=(resp.headers.get('content-type')||'').toLowerCase();
          var status=resp.status;
          if(status===401||status===403){
            if(ep.auth)return {cls:'b-auth',label:'正常·仅连通',
              detail:'HTTP '+status+' · 接口存活，需 API Key；浏览器无凭据，仅测连通 · '+ms+'ms',text:''};
            return bad('HTTP '+status+' · 公开接口却要求鉴权',ms,text);
          }
          if(status===404)return bad('HTTP 404 · 接口不存在或未启用',ms,text);
          if(status>=500)return bad('HTTP '+status+' · 服务端错误',ms,text);
          if(status<200||status>=300)return bad('HTTP '+status+' · 非预期状态码',ms,text);
          if(!text.trim())return bad('HTTP 200 · 响应为空',ms,text);
          if(/text\/html/.test(ct)||/<html|<!doctype/i.test(text.slice(0,500)))
            return bad('HTTP 200 · 返回 HTML（可能是登录页），未拿到数据',ms,text);
          var parsed=null;
          try{parsed=JSON.parse(text);}catch(e){}
          if(parsed&&parsed.ok===false)
            return bad('HTTP 200 · 响应标记为失败：'+(parsed.error||''),ms,text);
          var rows=null;
          if(Array.isArray(parsed))rows=parsed.length;
          else if(parsed&&Array.isArray(parsed.data))rows=parsed.data.length;
          return {cls:'b-ok',label:'正常',
            detail:'HTTP 200 · '+(rows===null?'有效响应':'有效数据 '+rows+' 行')+' · '+ms+'ms',
            text:truncate(text)};
        });
      })
      .catch(function(e){
        var msg=(e&&e.name==='AbortError')
          ?'请求超时（'+TIMEOUT/1000+' 秒）'
          :'无法连接 · 网络不通或跨域策略拦截（'+((e&&e.message)||'Failed to fetch')+'）';
        return bad(msg,elapsed(),'');
      })
      .finally(function(){clearTimeout(timer);});
  }
  function addViewButton(i,ep){
    if(ep.auth)return;
    $('ap-ac'+i).innerHTML='<button type="button" class="ap-view" id="ap-vw'+i+'" aria-expanded="false">查看数据</button>';
    $('ap-vw'+i).addEventListener('click',function(){
      var panel=$('ap-dp'+i);
      var wasOpen=!panel.hidden;
      panel.hidden=wasOpen;
      this.setAttribute('aria-expanded',String(!wasOpen));
      this.textContent=wasOpen?'查看数据':'收起数据';
      if(!wasOpen)$('ap-pr'+i).textContent=ep.resp||'（本次响应为空）';
    });
  }
  function runAll(){
    var prefix=prefixValue();
    if(!prefix){$('probe-err').textContent='请填写自定义前缀';return;}
    try{var u=new URL(prefix);if(!/^https?:$/.test(u.protocol))throw new Error('bad protocol');}
    catch(e){$('probe-err').textContent='前缀无效：需为 http:// 或 https:// 开头的完整地址';return;}
    $('probe-err').textContent='';
    $('probe-run').disabled=true;
    var ok=0,badN=0;
    $('probe-ok').textContent='0';$('probe-bad').textContent='0';
    (async function(){
      for(var i=0;i<DATA.length;i++){
        $('ap-st'+i).className='ap-badge b-run';
        $('ap-st'+i).textContent='检测中…';
        $('probe-progress').textContent='检测中 '+(i+1)+'/'+DATA.length;
        var r=await probeOne(DATA[i],prefix);
        $('ap-st'+i).className='ap-badge '+r.cls;
        $('ap-st'+i).textContent=r.label;
        $('ap-dt'+i).textContent=r.detail;
        if(r.cls==='b-ok'||r.cls==='b-auth'){
          ok++;
          if(r.cls==='b-ok'){DATA[i].resp=r.text;addViewButton(i,DATA[i]);}
        }else badN++;
        $('probe-ok').textContent=ok;$('probe-bad').textContent=badN;
      }
      $('probe-progress').textContent='检测完成';
      $('probe-run').disabled=false;
    })();
  }
  ready(function(){
    document.querySelectorAll('input[name="probe-prefix"]').forEach(function(r){
      r.addEventListener('change',function(){
        $('probe-custom').disabled=(document.querySelector(
          'input[name="probe-prefix"]:checked').value!=='custom');
        refreshPreview();
      });
    });
    $('probe-custom').addEventListener('input',refreshPreview);
    $('probe-run').addEventListener('click',runAll);
    $('probe-total').textContent=DATA.length;
    renderRows();refreshPreview();
  });
})();
""" % (_TIMEOUT_MS, _MAX_DATA_CHARS)


def build_page(conn) -> str:
    """构建完整探针页 HTML。

    完全独立：不调用 render_page_header/footer，不引入公共 CSS/JS、侧栏、
    会话 Cookie 或任何需登录的后台数据；可直接部署在任意静态/反向代理路径。
    """
    endpoints = collect_endpoints(conn)
    embedded = _embed_json(endpoints)
    return (
        '<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<title>API 接口可用性探针</title>\n'
        f'<style>{_PROBE_CSS}</style>\n'
        '</head>\n<body>\n<div class="wrap">\n'
        '<h1>API 接口可用性探针</h1>'
        '<div class="sub">免登录 · 依次检测每个启用的接口 · 只读探测，不写入任何数据</div>'
        '<div class="ap-card"><div class="ap-card-title">请求前缀</div>'
        '<fieldset class="ap-fieldset">'
        '<legend class="ap-legend ap-muted" style="font-weight:normal">'
        '完整地址 = 前缀 + 接口地址（如 /api/fish/bidding/bidding_list_v2.json）</legend>'
        '<label class="ap-opt"><input type="radio" name="probe-prefix" value="system" checked>使用系统地址</label>'
        '<label class="ap-opt"><input type="radio" name="probe-prefix" value="synology">'
        '使用 https://alexblair.synology.me:999/</label>'
        '<label class="ap-opt"><input type="radio" name="probe-prefix" value="custom">自定义</label>'
        '<input type="text" class="ap-input" id="probe-custom" '
        'placeholder="请输入前缀，如 https://example.com:999/" disabled>'
        '</fieldset>'
        '<div class="ap-preview">示例完整地址：<code id="probe-preview">—</code></div>'
        '<div class="ap-err" id="probe-err"></div>'
        '<div class="ap-runrow"><button class="ap-run" id="probe-run">开始检测</button>'
        '<span class="ap-progress" id="probe-progress"></span></div>'
        '</div>'
        '<div class="ap-stats">'
        '<div class="ap-stat"><b id="probe-total">0</b><span>启用接口数</span></div>'
        '<div class="ap-stat ok"><b id="probe-ok">0</b><span>正常（含仅连通）</span></div>'
        '<div class="ap-stat bad"><b id="probe-bad">0</b><span>异常</span></div>'
        '</div>'
        '<div class="ap-list"><div class="ap-head">'
        '<div>#</div><div>接口名称</div><div>接口地址</div><div>鉴权</div>'
        '<div>状态</div><div>详情</div><div>操作</div></div>'
        '<div id="probe-rows"></div></div>'
        '<div class="ap-card" style="margin-top:16px">'
        '<div class="ap-card-title">状态与颜色约定</div>'
        '<div class="ap-legend-grid">'
        '<div><span class="ap-badge b-ok">正常</span> 绿色：HTTP 200 且拿到有效数据；'
        '<strong>公开接口</strong>额外出现「查看数据」按钮</div>'
        '<div><span class="ap-badge b-auth">正常·仅连通</span> 蓝色：401/403，接口存活，'
        '浏览器无鉴权凭据，仅测连通（不显示查看数据）</div>'
        '<div><span class="ap-badge b-bad">异常</span> 红色：连不上/超时/跨域被拦/404/5xx/'
        '空响应或登录页等，详情写明原因</div>'
        '<div><span class="ap-badge b-wait">待检测</span> 灰色；'
        '<span class="ap-badge b-run">检测中</span> 紫色；串行逐行更新</div>'
        '</div>'
        '<div class="ap-note">手机 / pad：≤1024px 由表格切为卡片（同一 DOM、同样的按钮与状态，'
        '只变排列与热区大小）；「查看数据」点击展开/收起本次检测实际收到的响应，'
        '不二次请求，超过 512KB 截断提示。</div>'
        '</div>'
        f'<script type="application/json" id="probe-endpoints">{embedded}</script>\n'
        f'<script>{_PROBE_JS}</script>\n'
        '</div>\n</body>\n</html>'
    )
