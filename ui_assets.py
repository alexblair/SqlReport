"""UI 静态资源常量（B9-1 从 render.py 外移，纯搬移，字节不变）。

render.py 从这里导入并以下划线别名再导出（`_BASE_CSS = BASE_CSS`），保证
`render._X` 以及既有的 `from render import _MD_CSS` 等导入路径继续可用。

注意：这些字符串参与 `render.content_hash8` 生成 vendor 目录名（self@{hash8}），
任何空格/换行变化都会改变静态资源 URL，因此禁止重排或重新格式化内容。

`COMMON_CSS` 保留 render.py 原有的自引用拼接语义（原 L283 字面量 + 原 L1537
`_COMMON_CSS = _BASE_CSS + _COMMON_CSS`），拼接后才是最终值。
"""

BASE_CSS = """
/* ============================================================================
   SqlReport UI v2 · 石墨·鸢尾（Graphite & Iris）
   全站单一视觉来源：令牌 → 基座 → 组件 → 页面 → 兼容层。
   设计基线：4px 间距栅格 / 一套字阶 / 一套圆角 / 一套阴影 / 单一强调色。
   禁止在页面级另写样式或散写 hex（除本文件令牌区）。
   ========================================================================= */

/* ---------------------------------------------------------------- 1. 令牌 */
:root{
  /* 中性（冷石墨） */
  --n0:#ffffff;
  --bg-app:#f4f6f9;        /* 页面底 */
  --bg-surface:#ffffff;    /* 卡片/表格面 */
  --bg-subtle:#f7f8fa;     /* 表头/内嵌 */
  --bg-sunken:#f1f3f7;     /* 下沉块（快筛行/代码内嵌） */
  --bg-hover:#f5f7fa;
  --bg-active:#eceff4;
  --line:#dde0e4;          /* 常规分隔线 */
  --line-soft:#e8eaee;     /* 弱分隔线 */
  --line-strong:#c1c4cb;   /* 输入框描边 */
  --ink-1:#11151d;         /* 主文字 17.9:1 */
  --ink-2:#555b68;         /* 次文字 6.7:1 */
  --ink-3:#6c717c;         /* 辅助  4.8:1 */
  --ink-4:#9a9ea7;         /* 占位/禁用 */

  /* 主色（鸢尾） */
  --accent:#5d61e0;
  --accent-hover:#4e4ecc;
  --accent-press:#3e3caa;
  --accent-ink:#3e3caa;    /* 浅底上的主色文字 8.5:1 */
  --accent-soft:#f4f6ff;
  --accent-soft-2:#e7ebff;
  --accent-line:#d1d9ff;

  /* 语义 */
  --ok:#048b56;      --ok-ink:#00643a;      --ok-soft:#e6f9ed;      --ok-line:#b8e8cd;
  --warn:#d78c00;    --warn-ink:#9a5700;    --warn-soft:#fff4e0;    --warn-line:#f5ddb0;
  --danger:#d02b31;  --danger-ink:#a9131f;  --danger-soft:#ffefed;  --danger-line:#f8cdc9;
  --info:#0d7dd4;    --info-ink:#005fad;    --info-soft:#eaf6ff;    --info-line:#bfe1f8;

  /* 代码面（深色）：底色与文字色成对声明，禁止分开写（曾因此出现 1.02:1 隐形文字） */
  --code-bg:#0f131b;      /* 代码面底 */
  --code-bg-2:#191d26;    /* 代码面次级（工具条） */
  --code-border:#292e37;
  --code-ink:#e2e6ef;     /* 正文 14.9:1 */
  --code-dim:#9fa5b0;     /* 次级 7.5:1 */
  --code-op:#c8ccd6;      /* 运算符/标点 11.6:1 */
  --code-kw:#a9a5ff;      /* 关键字 8.4:1 */
  --code-fn:#7ac8f5;      /* 函数 10.1:1 */
  --code-str:#88d9a5;     /* 字符串 11.1:1 */
  --code-num:#eebe7c;     /* 数字 10.9:1 */
  --code-comment:#9298a5; /* 注释 6.4:1 */

  /* 侧栏 */
  --sidebar-bg:#10121a;
  --sidebar-bg-2:#1b1e26;
  --sidebar-w:248px;
  --sidebar-rail:60px;
  --sidebar-ink:#b4b7c2;
  --sidebar-ink-dim:#83868f;
  --sidebar-ink-active:#ffffff;
  --sidebar-hover:rgba(255,255,255,.055);
  --sidebar-active:rgba(255,255,255,.09);
  --sidebar-line:rgba(255,255,255,.075);

  /* 字阶（px/行高）——中文优先，正文 14/1.6 */
  --font-sans:"Inter","SF Pro Text",-apple-system,BlinkMacSystemFont,"Segoe UI Variable Text","Segoe UI",
              "PingFang SC","HarmonyOS Sans SC","MiSans","Source Han Sans SC","Noto Sans CJK SC","Microsoft YaHei",
              system-ui,sans-serif;
  --font-mono:"JetBrains Mono","SFMono-Regular",ui-monospace,Menlo,Consolas,"Liberation Mono",monospace;
  --fs-11:11px;  --lh-11:16px;
  --fs-12:12px;  --lh-12:18px;
  --fs-13:13px;  --lh-13:20px;
  --fs-14:14px;  --lh-14:22px;
  --fs-16:16px;  --lh-16:24px;
  --fs-18:18px;  --lh-18:26px;
  --fs-22:22px;  --lh-22:30px;
  --fs-28:28px;  --lh-28:36px;

  /* 间距（4px 栅格） */
  --sp-1:4px; --sp-2:8px; --sp-3:12px; --sp-4:16px; --sp-5:20px; --sp-6:24px; --sp-8:32px; --sp-10:40px;

  /* 圆角 / 阴影 / 动效 */
  --r-xs:4px; --r-sm:6px; --r-md:10px; --r-lg:14px; --r-full:999px;
  --sh-1:0 1px 2px rgba(17,21,29,.05);
  --sh-2:0 2px 4px rgba(17,21,29,.04), 0 8px 20px -6px rgba(17,21,29,.12);
  --sh-3:0 4px 8px rgba(17,21,29,.05), 0 24px 56px -16px rgba(17,21,29,.26);
  --t-fast:120ms; --t-med:180ms;
  --ease:cubic-bezier(.2,.8,.2,1);
}

/* ------------------------------------------------------------ 2. 基座 */
*,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
html{-webkit-text-size-adjust:100%}
body{
  font-family:var(--font-sans);font-size:var(--fs-14);line-height:var(--lh-14);
  color:var(--ink-1);background:var(--bg-app);min-height:100vh;
  -webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;
  font-feature-settings:"cv11" 1,"ss01" 1;
}
a{color:var(--accent-ink);text-decoration:none}
a:hover{text-decoration:none;color:var(--accent-hover)}
h1,h2,h3,h4{font-weight:600;line-height:1.3;color:var(--ink-1)}
h1{font-size:var(--fs-22);line-height:var(--lh-22);letter-spacing:-.01em}
h2{font-size:var(--fs-14);letter-spacing:0}
h3{font-size:var(--fs-13)}
code,kbd,samp,pre,.mono{font-family:var(--font-mono);font-variant-ligatures:none}
/* 兜底：未声明尺寸的内联 SVG 一律按 16px 图标处理。
   生产里不少图标只写了 viewBox（旧 CSS 靠上下文 class 兜底），缺此规则会渲染成 300×150 巨图。 */
svg:not([width]){width:16px;height:16px;flex:0 0 auto}
::selection{background:var(--accent-soft-2);color:var(--accent-press)}
:focus-visible{outline:2px solid var(--accent);outline-offset:1px;border-radius:var(--r-xs)}
::placeholder{color:var(--ink-4);opacity:1}
*{scrollbar-width:thin;scrollbar-color:#c6cbd4 transparent}
*::-webkit-scrollbar{width:10px;height:10px}
*::-webkit-scrollbar-thumb{background:#ced3db;border:3px solid transparent;background-clip:content-box;border-radius:99px}
*::-webkit-scrollbar-thumb:hover{background:#aeb5c0;border:3px solid transparent;background-clip:content-box}
*::-webkit-scrollbar-track{background:transparent}
.muted{color:var(--ink-3)}
.sub,.meta{color:var(--ink-3);font-size:var(--fs-12);line-height:var(--lh-12)}
.grow{flex:1 1 auto}

/* ---------------------------------------------------------- 15. 登录页 */
body:has(.login-box){
  display:grid;grid-template-columns:minmax(0,1.02fr) minmax(0,1fr);min-height:100vh;
  background:var(--bg-surface);align-items:stretch;justify-items:stretch;
}
body:has(.login-box)::before{
  content:"";grid-column:1;align-self:stretch;min-height:100vh;
  background:
    radial-gradient(120% 90% at 12% 8%, rgba(122,126,240,.34), transparent 55%),
    radial-gradient(90% 70% at 90% 96%, rgba(63,63,176,.42), transparent 60%),
    linear-gradient(160deg,#14161f 0%,#0e1017 60%,#0b0d13 100%);
}
.login-box{
  grid-column:2;display:flex;flex-direction:column;justify-content:center;align-items:stretch;
  width:100%;max-width:400px;margin:0 auto;padding:var(--sp-10) var(--sp-6);
}
.login-box h1{
  display:flex;align-items:center;gap:10px;font-size:var(--fs-28);line-height:var(--lh-28);
  font-weight:600;letter-spacing:-.02em;margin-bottom:6px;
}
.login-box h1 .logo{
  width:32px;height:32px;border-radius:9px;display:grid;place-items:center;flex:0 0 32px;
  font-size:12px;font-weight:700;color:#fff;
  background:linear-gradient(150deg,#7b7ff0,#5050d8 55%,#3f3fb0);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.28),0 2px 6px rgba(62,60,170,.35);
}
.login-subtitle{font-size:var(--fs-14);color:var(--ink-3);margin-bottom:var(--sp-8)}
.login-box form{display:flex;flex-direction:column;gap:6px}
.login-box form label{font-size:var(--fs-12);font-weight:500;color:var(--ink-2);margin-top:var(--sp-2)}
.login-box form input{height:38px;font-size:var(--fs-14)}
.login-box form button[type=submit]{
  height:38px;margin-top:var(--sp-4);border:0;border-radius:var(--r-sm);cursor:pointer;
  background:var(--accent);color:#fff;font-size:var(--fs-14);font-weight:600;letter-spacing:.01em;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.16),0 1px 2px rgba(62,60,170,.28);
  transition:background var(--t-fast) var(--ease);
}
.login-box form button[type=submit]:hover{background:var(--accent-hover)}
.login-footer{margin-top:var(--sp-6);font-size:var(--fs-12);color:var(--ink-4)}
@media (max-width:860px){
  body:has(.login-box){grid-template-columns:1fr}
  body:has(.login-box)::before{display:none}
  .login-box{grid-column:1;max-width:400px}
}

/* —— 会话过期 / 表单内联错误 / 横幅 —— */
.notice{
  padding:10px 14px;margin-bottom:var(--sp-3);border-radius:var(--r-sm);
  background:var(--warn-soft);border:1px solid var(--warn-line);color:var(--warn-ink);font-size:var(--fs-13);
}
.error{
  padding:10px 14px;margin-bottom:var(--sp-3);border-radius:var(--r-sm);
  background:var(--danger-soft);border:1px solid var(--danger-line);color:var(--danger-ink);font-size:var(--fs-13);
}
.banner{
  display:flex;gap:var(--sp-3);align-items:flex-start;padding:12px 14px;margin-bottom:var(--sp-3);
  border-radius:var(--r-sm);font-size:var(--fs-13);line-height:1.6;
  background:var(--info-soft);border:1px solid var(--info-line);color:var(--info-ink);
}
.banner-info{background:var(--info-soft);border-color:var(--info-line);color:var(--info-ink)}
.banner strong{font-weight:600}
.banner a{color:inherit;text-decoration:underline;text-underline-offset:2px}
.flash-close{margin-left:auto;cursor:pointer;opacity:.55;font-size:var(--fs-14);line-height:1;padding:0 2px}
.flash-close:hover{opacity:1}

/* —— 错误页（原 server.py 内联样式） —— */
.err-box{
  min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;
  gap:var(--sp-2);text-align:center;padding:var(--sp-6);
}
.err-code{font-size:60px;line-height:1;font-weight:600;letter-spacing:-.03em;color:var(--accent-ink)}
.err-title{font-size:var(--fs-16);color:var(--ink-2)}
.err-back{
  display:inline-flex;align-items:center;height:34px;padding:0 16px;margin-top:var(--sp-3);
  background:var(--accent);color:#fff;border-radius:var(--r-sm);font-size:var(--fs-13);font-weight:500;
}
.err-back:hover{background:var(--accent-hover);color:#fff}
"""

COMMON_CSS = """
/* ------------------------------------------------------------ 3. 页壳 */
.app{display:flex;min-height:100vh}
.sidebar{
  width:var(--sidebar-w);flex:0 0 var(--sidebar-w);background:var(--sidebar-bg);
  color:var(--sidebar-ink);position:fixed;inset:0 auto 0 0;display:flex;flex-direction:column;
  z-index:40;border-right:1px solid rgba(0,0,0,.4);
}
.main{margin-left:var(--sidebar-w);flex:1;min-width:0;display:flex;flex-direction:column}
.container{width:100%;max-width:1560px;margin:0 auto;padding:0 28px var(--sp-10)}

/* 侧栏品牌 */
.sidebar .brand{
  display:flex;align-items:center;gap:10px;padding:18px 18px 16px;color:#fff;
  font-weight:600;font-size:var(--fs-14);letter-spacing:-.005em;text-decoration:none;
  border-bottom:1px solid var(--sidebar-line);margin-bottom:10px;
}
.sidebar .brand:hover{text-decoration:none;color:#fff}
.sidebar .brand .logo{
  width:26px;height:26px;border-radius:7px;display:grid;place-items:center;flex:0 0 26px;
  font-size:11px;font-weight:700;letter-spacing:.02em;color:#fff;
  background:linear-gradient(150deg,#7b7ff0,#5050d8 55%,#3f3fb0);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.28), 0 1px 2px rgba(0,0,0,.4);
}
.sidebar .brand .name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

/* 分组与导航 */
.nav-group{
  padding:14px 20px 6px;font-size:10px;line-height:14px;color:var(--sidebar-ink-dim);
  font-weight:600;letter-spacing:.1em;text-transform:uppercase;
}
.nav-item{
  display:flex;align-items:center;gap:10px;margin:1px 10px;padding:7px 10px;
  border-radius:var(--r-sm);color:var(--sidebar-ink);font-size:var(--fs-13);line-height:18px;
  text-decoration:none;border:0;background:transparent;width:calc(100% - 20px);text-align:left;
  position:relative;cursor:pointer;transition:background var(--t-fast) var(--ease),color var(--t-fast) var(--ease);
}
.nav-item:hover{background:var(--sidebar-hover);color:#fff;text-decoration:none}
.nav-item.nav-active{background:var(--sidebar-active);color:var(--sidebar-ink-active);font-weight:600}
.nav-item.nav-active::before{
  content:"";position:absolute;left:-10px;top:6px;bottom:6px;width:2px;border-radius:0 2px 2px 0;background:#8b8ff5;
}
.nav-item svg{width:16px;height:16px;flex:0 0 16px;opacity:.85;stroke-width:1.6}
.nav-item:hover svg,.nav-item.nav-active svg{opacity:1}
.nav-item a{color:inherit;text-decoration:none}
.nav-badge{
  margin-left:auto;font-size:10px;line-height:16px;min-width:18px;text-align:center;
  background:rgba(255,255,255,.08);color:var(--sidebar-ink);padding:0 6px;border-radius:var(--r-full);
  font-weight:600;font-variant-numeric:tabular-nums;
}
.nav-item.nav-active .nav-badge{background:rgba(255,255,255,.16);color:#fff}
.sidebar .spacer{flex:0 0 1.5em;min-height:24px}
.account{
  border-top:1px solid var(--sidebar-line);padding:12px 14px;display:flex;align-items:center;
  gap:9px;font-size:var(--fs-12);margin-top:auto;
}
.account .avatar{
  width:26px;height:26px;border-radius:var(--r-full);background:var(--sidebar-bg-2);display:grid;
  place-items:center;color:#dfe1e8;font-size:11px;font-weight:600;flex:0 0 26px;
  box-shadow:inset 0 0 0 1px rgba(255,255,255,.06);
}
.account .who{color:#dfe1e8;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.account .out{margin-left:auto;color:var(--sidebar-ink-dim);font-size:var(--fs-12);text-decoration:none;padding:4px 6px;border-radius:var(--r-xs)}
.account .out:hover{color:#fff;background:var(--sidebar-hover)}
.account .out-icon{display:none}

/* 折叠手柄（三态协议不变） */
.sb-handle{
  position:absolute;top:0;bottom:0;right:0;width:12px;padding:0;border:0;background:transparent;
  cursor:pointer;z-index:5;font:inherit;transition:background var(--t-fast) linear;
}
.sb-handle:hover{background:rgba(255,255,255,.07)}
.sb-handle:focus-visible{outline:none;box-shadow:inset 0 0 0 2px var(--accent)}
.sb-arrow{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);display:grid;place-items:center;pointer-events:none;transition:top .08s linear}
.sb-arrow svg{width:11px;height:18px;color:var(--sidebar-ink-dim);transition:transform var(--t-med) var(--ease);transform:rotate(180deg)}
.sb-handle:hover .sb-arrow svg{color:#fff}
html.sb-rail .sb-arrow svg{transform:none}

/* 三态：默认 / sb-wide = 248px；sb-rail = 60px 图标条 */
html.sb-rail .sidebar{width:var(--sidebar-rail);flex-basis:var(--sidebar-rail)}
html.sb-rail .main{margin-left:var(--sidebar-rail)}
html.sb-rail .sidebar .brand{justify-content:center;padding:18px 8px 16px;margin-bottom:10px}
html.sb-rail .sidebar .brand .name,
html.sb-rail .sidebar .nav-group,
html.sb-rail .sidebar .nav-item span,
html.sb-rail .sidebar .nav-badge,
html.sb-rail .sidebar .who,
html.sb-rail .sidebar .account .out{display:none}
html.sb-rail .sidebar .nav-item{justify-content:center;margin:2px 8px;padding:8px}
html.sb-rail .sidebar .nav-item.nav-active::before{left:-8px}
html.sb-rail .account{flex-direction:column;justify-content:center;align-items:center;gap:6px;padding:10px 8px}
html.sb-rail .account .avatar{width:26px;height:26px;font-size:10px}
html.sb-rail .account .out-icon{
  display:grid;place-items:center;width:26px;height:26px;border-radius:var(--r-xs);
  color:var(--sidebar-ink-dim);text-decoration:none;flex:0 0 26px;
}
html.sb-rail .account .out-icon:hover{background:var(--sidebar-hover);color:#fff}
html.sb-rail .account .out-icon svg{width:15px;height:15px}

@media (max-width:1024px){
  html:not(.sb-wide) .sidebar{width:var(--sidebar-rail);flex-basis:var(--sidebar-rail)}
  html:not(.sb-wide) .main{margin-left:var(--sidebar-rail)}
  html:not(.sb-wide) .sidebar .brand{justify-content:center;padding:18px 8px 16px}
  html:not(.sb-wide) .sidebar .brand .name,
  html:not(.sb-wide) .sidebar .nav-group,
  html:not(.sb-wide) .sidebar .nav-item span,
  html:not(.sb-wide) .sidebar .nav-badge,
  html:not(.sb-wide) .sidebar .who,
  html:not(.sb-wide) .sidebar .account .out{display:none}
  html:not(.sb-wide) .sidebar .nav-item{justify-content:center;margin:2px 8px;padding:8px}
  html:not(.sb-wide) .account{flex-direction:column;justify-content:center;align-items:center;gap:6px;padding:10px 8px}
  html:not(.sb-wide) .account .avatar{width:26px;height:26px;font-size:10px}
  html:not(.sb-wide) .account .out-icon{display:grid;place-items:center;width:26px;height:26px;border-radius:var(--r-xs);color:var(--sidebar-ink-dim);flex:0 0 26px}
  html:not(.sb-wide) .account .out-icon svg{width:15px;height:15px}
  html:not(.sb-wide) .sb-arrow svg{transform:none}
  html.sb-wide .sidebar{width:var(--sidebar-w);flex-basis:var(--sidebar-w);box-shadow:var(--sh-3);z-index:60}
  html.sb-wide .main{margin-left:var(--sidebar-rail)}
}
@media (pointer:coarse){.sb-handle{width:26px}}

/* ------------------------------------------------- 4. 页头（粘性） */
.page-head{
  position:sticky;top:0;z-index:30;display:flex;align-items:flex-end;gap:var(--sp-4);
  flex-wrap:wrap;padding:18px 0 14px;margin:0 0 var(--sp-5);
  background:color-mix(in srgb,var(--bg-app) 88%,transparent);
  -webkit-backdrop-filter:saturate(1.6) blur(10px);backdrop-filter:saturate(1.6) blur(10px);
  border-bottom:1px solid var(--line);
}
.page-head > div:first-child{min-width:0;flex:1 1 auto}
.page-head h1{display:flex;align-items:center;gap:var(--sp-3);font-size:var(--fs-22);line-height:var(--lh-22);font-weight:600;letter-spacing:-.015em;flex-wrap:wrap}
.page-head .sub{margin-top:5px;font-size:var(--fs-12);color:var(--ink-3);display:flex;align-items:center;gap:var(--sp-2);flex-wrap:wrap}
.page-head .actions{display:flex;align-items:center;gap:var(--sp-2);flex-wrap:wrap}
.crumb{font-size:var(--fs-12);color:var(--ink-3);margin-bottom:6px;display:flex;align-items:center;gap:6px}
.crumb a{color:var(--ink-3)}
.crumb a:hover{color:var(--accent-ink)}
.summary-line{display:flex;align-items:center;gap:var(--sp-2);font-size:var(--fs-12);color:var(--ink-3)}

/* ------------------------------------------------- 5. 卡片 / 区块 */
.card{
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);
  margin-bottom:var(--sp-4);overflow:hidden;
}
.card > .card-head{
  display:flex;align-items:center;gap:var(--sp-2);padding:12px var(--sp-4);
  border-bottom:1px solid var(--line-soft);background:var(--bg-surface);
}
.card > .card-head h2,.card-head h2{font-size:var(--fs-14);font-weight:600;letter-spacing:-.005em}
.card .card-head .actions{margin-left:auto;display:flex;align-items:center;gap:var(--sp-2)}
.card > :not(.card-head){padding:var(--sp-4)}
.card > .card-head ~ *{padding:var(--sp-4)}
.card > table,.card > .table-wrap,.card > form > .table-wrap{padding:0}
.card > .table-wrap{border:0;border-radius:0;margin:0}
.card > form{padding:var(--sp-4)}
.card > .formbar{margin:0;border-radius:0;border-left:0;border-right:0;border-bottom:0;box-shadow:none}
.card-head .form-section,.form-section{font-size:var(--fs-13);font-weight:600;color:var(--ink-1);display:flex;align-items:center;gap:var(--sp-2)}
.section{margin-bottom:var(--sp-4)}
.section-title{
  display:flex;align-items:center;gap:var(--sp-2);flex-wrap:wrap;
  font-size:var(--fs-14);font-weight:600;color:var(--ink-1);padding:12px var(--sp-4);
  border-bottom:1px solid var(--line-soft);
}
.section-title .actions{margin-left:auto;display:flex;align-items:center;gap:var(--sp-2)}
.section-title .ico svg{display:block;width:15px;height:15px}
.tree .cat > svg{width:15px;height:15px;flex:0 0 15px;color:var(--ink-4)}
.tree .cat.active > svg{color:var(--accent)}
.tree .cat > svg[data-chevron]{transition:transform var(--t-fast) var(--ease)}
.tree .cat.open > svg[data-chevron]{transform:rotate(90deg)}
.grid-2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--sp-4);align-items:stretch}
.grid-3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:var(--sp-3)}
.grid-stat{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--sp-3)}
.split{display:grid;grid-template-columns:var(--split-left,264px) minmax(0,1fr);gap:var(--sp-4);align-items:start}
.split.split-resizable{grid-template-columns:var(--split-left,300px) 10px minmax(0,1fr);gap:var(--sp-3);align-items:stretch}
.span-full{grid-column:1 / -1}
aside.card{position:sticky;top:78px}
/* 报表配置左栏：可拖拽手柄（方案 A，精确指针显示） */
.split-resizer{
  position:relative;align-self:stretch;min-height:420px;cursor:col-resize;touch-action:none;
  border-radius:var(--r-xs);outline:none;
}
.split-resizer::before{
  content:"";position:absolute;top:0;bottom:0;left:50%;width:2px;transform:translateX(-50%);
  background:var(--line);border-radius:2px;transition:background var(--t-fast) var(--ease);
}
.split-resizer:hover::before,.split-resizer:focus-visible::before,.is-resizing .split-resizer::before{background:var(--accent)}
.is-resizing,.is-resizing *{cursor:col-resize!important;user-select:none!important}
.cat-sheet-open{display:none}
/* 报表配置（PC 精确指针）：右栏独立滚动——页头与左树固定，仅右栏内容滚动。
   分栏高度由 initSplitResizer 按视口计算（--split-h 之外用内联 height），
   页面本身不产生纵向滚动，避免定位时整页跳动。 */
#reports-split{grid-template-rows:minmax(0,1fr)}
#reports-split .split-resizer{min-height:0}
#reports-split .split-main{
  min-height:0;overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin;padding-right:2px;
}
#reports-split #cat-tree-panel{
  position:static;align-self:start;max-height:100%;overflow-y:auto;
  overscroll-behavior:contain;margin-bottom:0;scrollbar-width:thin;
}
@media (max-width:1024px),(pointer:coarse){
  #reports-split .split-main{overflow:visible;padding-right:0}
  #reports-split #cat-tree-panel{max-height:none;overflow:visible}
}

/* 统计磁贴 */
.stat-tile{
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);
  padding:var(--sp-4);display:flex;flex-direction:column;gap:2px;min-width:0;
}
.stat-tile .num{font-size:var(--fs-28);line-height:var(--lh-28);font-weight:600;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.stat-tile .lbl{font-size:var(--fs-12);color:var(--ink-3)}
.stat-tile a{font-size:var(--fs-12);margin-top:auto;padding-top:6px;display:inline-flex;align-items:center;gap:4px}

/* ------------------------------------------------------------ 6. 按钮 */
.btn{
  display:inline-flex;align-items:center;justify-content:center;gap:6px;
  height:30px;padding:0 11px;border-radius:var(--r-sm);border:1px solid transparent;
  background:transparent;color:var(--ink-1);font:inherit;font-size:var(--fs-13);font-weight:500;
  line-height:1;cursor:pointer;white-space:nowrap;text-decoration:none;
  transition:background var(--t-fast) var(--ease),border-color var(--t-fast) var(--ease),
             color var(--t-fast) var(--ease),box-shadow var(--t-fast) var(--ease);
}
.btn:hover{text-decoration:none}
.btn:active{transform:translateY(.5px)}
.btn svg{width:15px;height:15px;flex:0 0 15px;opacity:.9}
.btn-primary{
  background:var(--accent);border-color:var(--accent);color:#fff;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.16),0 1px 2px rgba(62,60,170,.24);
}
.btn-primary:hover{background:var(--accent-hover);border-color:var(--accent-hover);color:#fff}
.btn-primary:active{background:var(--accent-press);border-color:var(--accent-press)}
.btn-secondary,.btn-outline{
  background:var(--bg-surface);border-color:var(--line-strong);color:var(--ink-1);
}
.btn-secondary:hover,.btn-outline:hover{background:var(--bg-hover);border-color:#a9aeb8;color:var(--ink-1)}
.btn-ghost{background:transparent;color:var(--ink-2)}
.btn-ghost:hover{background:var(--bg-active);color:var(--ink-1)}
.btn-danger{background:var(--bg-surface);border-color:var(--danger-line);color:var(--danger-ink);box-shadow:var(--sh-1)}
.btn-danger:hover{background:var(--danger-soft);border-color:#eda9a3;color:var(--danger-ink)}
.btn-danger-solid{background:var(--danger);border-color:var(--danger);color:#fff}
.btn-danger-solid:hover{background:#b81f26;border-color:#b81f26;color:#fff}
.btn-success{background:var(--ok);border-color:var(--ok);color:#fff}
.btn-info{background:var(--info);border-color:var(--info);color:#fff}
.btn-sm{height:26px;padding:0 9px;font-size:var(--fs-12);gap:5px}
.btn-sm svg{width:13px;height:13px;flex-basis:13px}
.btn-icon{width:30px;padding:0;justify-content:center}
.btn-icon.btn-sm{width:26px}
.btn:disabled,.btn[disabled],.btn-mini-disabled{opacity:.45;cursor:not-allowed;box-shadow:none}
.btn:disabled:hover,.btn[disabled]:hover{background:var(--bg-surface)}
/* 行内迷你按钮（表格操作列）：无边框低噪音，hover 才浮出底色 */
.btn-mini,.btn-mini-solid,.btn-mini-primary{
  display:inline-flex;align-items:center;justify-content:center;gap:4px;height:24px;padding:0 7px;
  border-radius:var(--r-xs);border:1px solid transparent;background:transparent;
  color:var(--ink-2);font-size:var(--fs-12);font-weight:500;line-height:1;cursor:pointer;
  text-decoration:none;transition:all var(--t-fast) var(--ease);
}
.btn-mini:hover{background:var(--bg-active);color:var(--ink-1)}
.btn-mini-solid{background:var(--accent);border-color:var(--accent);color:#fff}
.btn-mini-solid:hover{background:var(--accent-hover);border-color:var(--accent-hover);color:#fff}
.btn-mini-primary{background:var(--accent-soft);border-color:var(--accent-line);color:var(--accent-ink)}
.btn-mini-primary:hover{background:var(--accent-soft-2);color:var(--accent-press)}
.btn-refresh{background:var(--bg-surface);border:1px solid var(--line-strong);color:var(--ink-2);height:26px;padding:0 9px;border-radius:var(--r-sm);font-size:var(--fs-12);cursor:pointer}
.btn-refresh:hover{background:var(--bg-hover);color:var(--ink-1)}

/* ------------------------------------------------------------ 7. 表单 */
input[type=text],input[type=password],input[type=number],input[type=search],input[type=email],input[type=url],
input[type=date],input[type=datetime-local],input[type=time],input[type=month],input[type=tel],
input:not([type]),select,textarea{
  font:inherit;font-size:var(--fs-13);color:var(--ink-1);background:var(--bg-surface);
  border:1px solid var(--line-strong);border-radius:var(--r-sm);height:32px;padding:0 10px;width:100%;
  transition:border-color var(--t-fast) var(--ease),box-shadow var(--t-fast) var(--ease),background var(--t-fast) var(--ease);
}
input:hover:not(:disabled),select:hover:not(:disabled),textarea:hover:not(:disabled){border-color:#a9aeb8}
input:focus,select:focus,textarea:focus{
  outline:none;border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft-2);background:var(--bg-surface);
}
/* 深色代码面控件（.code-textarea 等以 --code-bg 为底的输入域）不参与上面的
   「聚焦翻白」——它们是深底浅字，通用 :focus 规则的 background 会把底翻成白色
   而文字仍是 --code-ink，实际对比度 14.88:1 → 1.25:1，内容完全不可辨认
   （用户实测：报表编辑页「规则 → 当前规则」点击后一片空白）。
   此处以「元素选择器 + 类名」提特异性并单独回写深色底，
   保留主色边框 + 焦点圈，聚焦反馈不丢。 */
textarea.code-textarea:focus{
  background:var(--code-bg);color:var(--code-ink);
}
input:disabled,select:disabled,textarea:disabled{background:var(--bg-subtle);color:var(--ink-4);cursor:not-allowed}
select{
  appearance:none;-webkit-appearance:none;padding-right:26px;cursor:pointer;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12'%3E%3Cpath d='M3 4.5L6 7.5L9 4.5' stroke='%236c717c' stroke-width='1.4' fill='none' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E");
  background-repeat:no-repeat;background-position:right 8px center;
}
select[multiple]{height:auto;padding:4px;background-image:none}
textarea{height:auto;min-height:88px;padding:8px 10px;line-height:var(--lh-13);resize:vertical}
input[type=checkbox],input[type=radio]{
  appearance:none;-webkit-appearance:none;width:15px;height:15px;flex:0 0 15px;border:1px solid var(--line-strong);
  border-radius:var(--r-xs);background:var(--bg-surface);cursor:pointer;position:relative;padding:0;
  transition:all var(--t-fast) var(--ease);
}
input[type=checkbox]:hover,input[type=radio]:hover{border-color:var(--accent)}
input[type=checkbox]:checked,input[type=radio]:checked{background:var(--accent);border-color:var(--accent)}
input[type=checkbox]:checked::after{
  content:"";position:absolute;left:4px;top:1px;width:5px;height:9px;
  border:solid #fff;border-width:0 1.8px 1.8px 0;transform:rotate(42deg);
}
input[type=radio]{border-radius:var(--r-full)}
input[type=radio]:checked::after{content:"";position:absolute;inset:4px;border-radius:var(--r-full);background:#fff}
input[type=checkbox]:focus-visible,input[type=radio]:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
label{font-size:var(--fs-13);color:var(--ink-2)}
.config-form > .field-row,form.config-form > *{margin-bottom:0}
.config-form{display:flex;flex-direction:column;gap:var(--sp-4)}
.config-form label{display:block;font-size:var(--fs-12);font-weight:500;color:var(--ink-2);margin-bottom:5px}
.config-form .field-hint,.field-hint{font-size:var(--fs-12);color:var(--ink-3);margin-top:5px;line-height:var(--lh-12)}
.check-group{display:flex;flex-wrap:wrap;gap:var(--sp-3)}
.check-inline,.check{display:inline-flex;align-items:center;gap:6px;font-size:var(--fs-13);color:var(--ink-1);cursor:pointer}
.check-inline input,.check input{margin:0}
.drag-handle{color:var(--ink-4);font-size:var(--fs-14);cursor:grab;flex-shrink:0;line-height:1}
.drag-handle:hover{color:var(--ink-2)}
/* 字段设置 v2：表头就地编辑 + 未显示字段底部多列网格（2026-12-24） */
/* 字段设置 v3：独立工作区（编辑态整屏切换，不与底层表格叠层；2026-12-24） */
.field-workspace{
  display:none;position:fixed;inset:0;z-index:88;background:var(--bg-app);
  flex-direction:column;min-height:0;overflow:hidden;
}
.field-workspace.on{display:flex}
.field-ws-head{
  flex:0 0 auto;display:flex;align-items:center;gap:10px;padding:12px 18px;
  background:var(--bg-surface);border-bottom:1px solid var(--line);
}
.field-ws-head h3{margin:0;font-size:var(--fs-16);font-weight:600;color:var(--ink-1)}
.field-ws-sub{flex:1;min-width:0;font-size:var(--fs-12);color:var(--ink-3)}
.field-ws-tools{
  flex:0 0 auto;display:flex;align-items:center;gap:8px;flex-wrap:wrap;
  padding:9px 18px;background:var(--bg-surface);border-bottom:1px solid var(--line);
}
.field-ws-search{
  display:flex;align-items:center;gap:6px;border:1px solid var(--line-strong);
  border-radius:var(--r-sm);padding:0 8px;height:32px;background:var(--bg-surface);
  min-width:240px;flex:0 1 320px;
}
.field-ws-search:focus-within{border-color:var(--accent);box-shadow:0 0 0 2px var(--accent-soft-2)}
.field-ws-search input{border:0;outline:0;background:transparent;font:inherit;font-size:var(--fs-13);flex:1;min-width:0}
.field-ws-clear{
  border:0;background:transparent;color:var(--ink-4);cursor:pointer;
  font-size:var(--fs-14);line-height:1;padding:0 2px;display:none;
}
.field-ws-clear:hover{color:var(--ink-1)}
.field-ws-search.has-val .field-ws-clear{display:block}
.field-ws-stat{flex:1;min-width:120px;font-size:var(--fs-12);color:var(--ink-3)}
.field-ws-scroll{
  flex:1;min-height:0;overflow-y:auto;padding:14px 18px 18px;
  display:flex;flex-direction:column;gap:14px;
}
.field-ws-zone{
  display:flex;flex-direction:column;flex:0 0 auto;min-height:92px;
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);
}
.field-ws-zone-head{
  display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:9px 12px;
  border-bottom:1px solid var(--line);background:var(--bg-subtle);border-radius:var(--r-md) var(--r-md) 0 0;
}
.field-ws-zone-head h4{
  margin:0;font-size:var(--fs-13);font-weight:600;color:var(--ink-2);
  display:flex;align-items:center;gap:6px;
}
.field-ws-count{
  display:inline-block;min-width:20px;text-align:center;padding:0 6px;border-radius:var(--r-full);
  background:var(--accent-soft);color:var(--accent-ink);font-size:var(--fs-11);font-weight:600;
}
.field-ws-hint{flex:1;min-width:140px;text-align:right;font-size:var(--fs-11);color:var(--ink-4)}
.field-ws-wall{
  display:flex;flex-wrap:wrap;align-content:flex-start;gap:7px;padding:10px 12px;min-height:64px;
  position:relative;
}
.field-ws-wall.field-ws-drop-show{background:var(--accent-soft);box-shadow:inset 0 0 0 2px var(--accent-line);border-radius:0 0 var(--r-md) var(--r-md)}
.field-ws-wall.field-ws-drop-hide{background:var(--danger-soft);box-shadow:inset 0 0 0 2px var(--danger-line);border-radius:0 0 var(--r-md) var(--r-md)}
.field-ws-chip{
  display:flex;align-items:center;gap:5px;min-height:32px;max-width:100%;min-width:0;padding:3px 5px;
  border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg-surface);
  font-size:var(--fs-12);user-select:none;position:relative;
  transition:border-color var(--t-fast) var(--ease),background var(--t-fast) var(--ease),opacity var(--t-fast) var(--ease);
}
.field-ws-chip:hover{border-color:var(--accent-line);background:var(--bg-hover)}
.field-ws-chip.shown-chip{flex:0 1 250px;min-width:220px;max-width:300px;align-items:flex-start;padding:5px 6px}
.field-ws-chip .handle{flex:0 0 auto;color:var(--ink-4);font-size:var(--fs-11);line-height:1;cursor:grab;padding-top:3px}
.field-ws-chip .idx{
  flex:0 0 auto;min-width:20px;height:18px;display:inline-grid;place-items:center;padding:0 4px;
  border-radius:var(--r-full);background:var(--accent-soft);color:var(--accent-ink);
  font-size:10px;font-weight:600;margin-top:1px;
}
.field-ws-chip .meta{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px}
.field-ws-chip .name{
  min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  color:var(--ink-1);padding:0 2px;line-height:1.35;
}
.field-ws-chip .sample{
  min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  color:var(--ink-3);font-size:var(--fs-11);line-height:1.35;padding:0 2px;
}
.field-ws-chip.hidden-chip{cursor:pointer}
.field-ws-chip.hidden-chip .name{max-width:150px;color:var(--ink-2)}
.field-ws-chip .plus{
  flex:0 0 auto;width:20px;height:20px;display:inline-grid;place-items:center;
  border:1px solid var(--accent-line);border-radius:var(--r-xs);background:var(--accent-soft);
  color:var(--accent-ink);font-size:var(--fs-11);font-weight:600;
}
.field-ws-chip .ops{display:flex;align-items:center;gap:1px;flex:0 0 auto}
.ws-btn{
  width:21px;height:21px;display:inline-grid;place-items:center;padding:0;cursor:pointer;
  border:1px solid transparent;border-radius:var(--r-xs);background:transparent;
  color:var(--ink-3);font-size:9px;line-height:1;
}
.ws-btn:hover{background:var(--bg-sunken);color:var(--ink-1);border-color:var(--line)}
.ws-btn:disabled{opacity:.25;cursor:not-allowed}
.ws-btn.ws-btn-danger:hover{background:var(--danger-soft);color:var(--danger-ink);border-color:var(--danger-line)}
.field-ws-chip.field-ws-hit{border-color:var(--accent);background:var(--accent-soft);box-shadow:0 0 0 2px var(--accent-line)}
.field-ws-chip.field-ws-dragging{opacity:.4}
.field-ws-chip.field-ws-drop-before::before,.field-ws-chip.field-ws-drop-after::after{
  content:"";position:absolute;top:3px;bottom:3px;width:3px;background:var(--accent);border-radius:2px;
}
.field-ws-chip.field-ws-drop-before::before{left:-5px}
.field-ws-chip.field-ws-drop-after::after{right:-5px}
.field-ws-empty{width:100%;padding:14px 8px;text-align:center;font-size:var(--fs-12);color:var(--ink-4)}
.field-ws-foot{
  flex:0 0 auto;display:flex;align-items:center;gap:10px;padding:10px 18px;
  background:var(--bg-surface);border-top:1px solid var(--line);box-shadow:0 -1px 0 var(--line-soft);
}
.field-ws-foot .summary{flex:1;min-width:0;font-size:var(--fs-12);color:var(--ink-3)}
.field-ws-foot .dirty{
  display:none;font-size:var(--fs-11);color:var(--warn-ink);background:var(--warn-soft);
  border:1px solid var(--warn-line);border-radius:var(--r-full);padding:1px 8px;
}
.field-ws-foot .dirty.on{display:inline-block}
.field-ws-foot .acts{display:flex;align-items:center;gap:6px;flex:0 0 auto}
@media (pointer:coarse){
  .ws-btn{width:28px;height:28px;font-size:11px}
  .field-ws-chip{min-height:36px}
}
/* 保存栏 */
.formbar{
  display:flex;align-items:center;gap:var(--sp-3);padding:12px var(--sp-4);background:var(--bg-surface);
  border:1px solid var(--line);border-radius:var(--r-md);position:sticky;bottom:12px;z-index:20;
  box-shadow:0 -1px 0 var(--line-soft),var(--sh-2);
}
.formbar .cancel{color:var(--ink-3);font-size:var(--fs-13);display:inline-flex;align-items:center;gap:5px}
.formbar .cancel:hover{color:var(--ink-1)}
.formbar .right{margin-left:auto;display:flex;align-items:center;gap:var(--sp-2)}
.form-actions{display:flex;align-items:center;gap:var(--sp-2);padding-top:var(--sp-2)}
.form-actions .right,.form-actions .grow{margin-left:auto}

/* ------------------------------------------------------------ 8. 表格 */
.table-wrap{
  width:100%;overflow-x:auto;overflow-y:auto;max-height:calc(100vh - 220px);  /* 表内滚动 + 粘性表头（通用兜底）；报表数据工作区由 .report-data-workspace 覆盖 */
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);margin-bottom:var(--sp-4);
}
.card .table-wrap,.card > .table-wrap{border:0;border-radius:0;margin-bottom:0}
table{width:100%;border-collapse:separate;border-spacing:0;font-size:var(--fs-13)}
table th{
  position:sticky;top:0;z-index:10;text-align:left;font-weight:600;font-size:var(--fs-12);
  line-height:18px;letter-spacing:0;text-transform:none;color:var(--ink-2);
  background:color-mix(in srgb,var(--bg-subtle) 92%,transparent);
  -webkit-backdrop-filter:blur(6px);backdrop-filter:blur(6px);
  height:38px;vertical-align:middle;padding:0 12px;
  border-bottom:1px solid var(--line);white-space:nowrap;
}
table td{padding:9px 12px;border-bottom:1px solid var(--line-soft);color:var(--ink-1);vertical-align:middle}
table tbody tr:last-child td{border-bottom:0}
table tbody tr{transition:background var(--t-fast) var(--ease)}
table tbody tr:hover{background:var(--bg-hover)}
table tbody tr:has(input[type=checkbox]:checked){background:var(--accent-soft)}
table tr[id^=report-].anchor-hit,table tr.anchor-hit{background:var(--accent-soft);box-shadow:inset 3px 0 0 var(--accent)}
td.num,th.num,.num-cell{text-align:right;font-variant-numeric:tabular-nums}
td.ops-cell{text-align:right;white-space:nowrap}
td.ops-cell .btn-mini{margin-left:4px}
td.ops-cell .btn-mini:first-child{margin-left:0}
.name-cell strong{font-weight:600}
.name-cell a{font-weight:500}
.memo-cell{color:var(--ink-3);max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.memo-cell:hover{color:var(--ink-2)}
.sql-cell,.rc-sql{font-family:var(--font-mono);font-size:var(--fs-12);color:var(--ink-2);max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cfg-group{background:var(--bg-subtle);box-shadow:inset 1px 0 0 var(--line);font-weight:600;color:var(--ink-2);text-align:center}
td.cfg-group{text-align:center;font-variant-numeric:tabular-nums;color:var(--ink-2)}
.qf-row td{background:var(--bg-subtle);padding:5px 8px;border-bottom:1px solid var(--line-soft)}
.qf-row .filter-input,.qf-row select,.qf-row input{
  height:26px;font-size:var(--fs-12);padding:0 7px;border-color:var(--line-soft);background:var(--bg-surface);
}
.qf-row input:hover,.qf-row select:hover{border-color:var(--line-strong)}
.qf-row input:focus,.qf-row select:focus{border-color:var(--accent);box-shadow:0 0 0 2px var(--accent-soft-2)}
.qf-row .filter-input{min-width:72px}
.sort-links{display:inline-flex;align-items:center;gap:0}
.sort-link{color:var(--ink-1);font-weight:600;text-decoration:none;display:inline-flex;align-items:center;gap:2px}
.sort-link:hover{color:var(--accent-ink)}
.sort-arrow{color:var(--accent);font-size:9px;line-height:1;text-decoration:none}
.sort-num{
  display:inline-grid;place-items:center;min-width:15px;height:15px;padding:0 3px;margin-left:4px;
  background:var(--accent);color:#fff;border-radius:var(--r-full);font-size:10px;font-weight:600;
}
th[data-sort],th .th-sort{cursor:pointer}
.table-empty,.empty{
  padding:var(--sp-10) var(--sp-4);text-align:center;color:var(--ink-3);font-size:var(--fs-13);
  background:var(--bg-surface);
}
.empty .empty-title{font-size:var(--fs-14);font-weight:600;color:var(--ink-1);margin-bottom:4px}

/* 列宽体系：生产原本靠内联 style="width:.."，清理内联样式后列宽失控
   （名称列曾被压成「一」字一行）。改为 colgroup + table-layout:fixed 显式声明。 */
.table-fixed{table-layout:fixed}
.table-fixed > thead > tr > th,.table-fixed > tbody > tr > td{
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
}
.table-fixed col.c-check{width:36px}
.table-fixed col.c-name{width:216px}
.table-fixed col.c-sql{width:180px}
.table-fixed col.c-cfg{width:76px}
.table-fixed col.c-pool{width:112px}
.table-fixed col.c-memo{width:160px}
.table-fixed col.c-path{width:176px}
.table-fixed col.c-api{width:96px}
.table-fixed col.c-ops{width:116px}
/* 无 colgroup 兜底：名称列保底宽度，宁可横向滚动也不竖排 */
th:first-child + th{min-width:156px}
.name-cell{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.name-cell strong{font-weight:600}
.name-cell a{font-weight:500}
/* ------------------------------------------------- 9. 工具行/筛选/分页 */
.toolbar{
  display:flex;align-items:center;gap:var(--sp-2);flex-wrap:wrap;
  padding:10px 0;border-bottom:1px solid var(--line-soft);margin-bottom:0;
}
.toolbar > form{display:inline-flex;align-items:center;gap:var(--sp-2);font-size:var(--fs-12);color:var(--ink-2)}
.toolbar select{width:auto;height:28px;font-size:var(--fs-12);padding:0 24px 0 8px}
/* 工具行按钮降噪：静止无底无框，hover 才浮出 */
.toolbar .btn-secondary,.toolbar .btn-outline,.toolbar .btn-ghost{
  background:transparent;border-color:transparent;color:var(--ink-2);
}
.toolbar .btn-secondary:hover,.toolbar .btn-outline:hover{
  background:var(--bg-active);border-color:var(--line);color:var(--ink-1);
}
.toolbar label{display:inline-flex;align-items:center;gap:6px;font-size:var(--fs-12);color:var(--ink-3)}
.filterbar,.audit-filters{
  display:flex;align-items:flex-end;gap:var(--sp-3);flex-wrap:wrap;
  padding:12px var(--sp-4);background:var(--bg-surface);border:1px solid var(--line);
  border-radius:var(--r-md);margin-bottom:var(--sp-4);
}
.filterbar form{display:flex;align-items:flex-end;gap:var(--sp-3);flex-wrap:wrap;width:100%}
.filterbar label{display:flex;flex-direction:column;gap:5px;font-size:var(--fs-12);font-weight:500;color:var(--ink-2)}
.filterbar input,.filterbar select{height:30px;min-width:130px;width:auto}
.filterbar input[type=text]{min-width:200px}
.filter-row{display:flex;gap:4px;align-items:center}
.filter-input{min-width:80px}
.filter-btns{display:inline-flex;gap:var(--sp-2);margin-left:auto}
.filter-help{position:relative;display:inline-block}
.filter-help-btn,.nf-help-btn{
  width:24px;height:24px;border-radius:var(--r-full);border:1px solid var(--line-strong);
  background:var(--bg-surface);color:var(--ink-3);font-size:var(--fs-12);font-weight:600;line-height:1;
  cursor:pointer;display:inline-flex;align-items:center;justify-content:center;padding:0;
}
.filter-help-btn:hover,.nf-help-btn:hover{background:var(--bg-hover);color:var(--ink-1);border-color:var(--line-strong)}

/* ------------------------------------- 8.1 嵌套筛选「值怎么写」帮助（三层）
   L1：PC 浮层 / 触屏底部抽屉（内容按 ops/vtypes 过滤）
   L2：PC 右侧 .side-panel / 触屏全高抽屉（搜索 + 全量）
   入口：值输入框内 ƒx；触屏升到 40px 独立按钮 */
.nf-valwrap{position:relative;display:flex;flex:1;min-width:150px}
.nf-leaf .nf-valwrap .nf-val{flex:1;min-width:0;max-width:none;width:100%;padding-right:32px}
.nf-valwrap .nf-help-btn{
  width:24px;height:24px;padding:0;position:absolute;right:3px;top:50%;transform:translateY(-50%);
  display:inline-flex;align-items:center;justify-content:center;
  border:1px solid var(--line-strong);border-radius:var(--r-full);background:var(--bg-surface);
  color:var(--ink-3);font-size:var(--fs-12);font-weight:700;line-height:1;cursor:pointer;
}
.nf-valwrap .nf-help-btn:hover,.nf-valwrap .nf-help-btn:focus-visible{
  background:var(--bg-hover);color:var(--ink-1);border-color:var(--ink-4);
}
.nf-help-pop{
  display:none;position:fixed;z-index:86;width:320px;max-height:min(60vh,420px);
  flex-direction:column;background:var(--bg-surface);border:1px solid var(--line);
  border-radius:var(--r-md);box-shadow:var(--sh-3);overflow:hidden;
  font-size:var(--fs-12);line-height:var(--lh-12);color:var(--ink-2);text-align:left;
}
.nf-help-pop.on,.nf-help-pop.open{display:flex}
.nf-help-head{display:flex;align-items:center;gap:var(--sp-2);padding:8px 12px;border-bottom:1px solid var(--line-soft)}
.nf-help-head b{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:var(--fs-12);color:var(--ink-1)}
.nf-help-x{width:24px;height:24px;padding:0;flex:0 0 24px;border:0;border-radius:var(--r-sm);background:transparent;color:var(--ink-3);font-size:14px;line-height:1;cursor:pointer}
.nf-help-x:hover{background:var(--bg-hover);color:var(--ink-1)}
.nf-help-body{overflow:auto;padding:10px 12px 4px;overscroll-behavior:contain}
.nf-help-foot{display:flex;align-items:center;justify-content:space-between;gap:var(--sp-2);padding:8px 12px;border-top:1px solid var(--line)}
.nf-help-hint{font-size:var(--fs-12);color:var(--ink-4)}
.nf-help-link{border:0;background:transparent;color:var(--accent);font-size:var(--fs-12);cursor:pointer;padding:2px 0}
.nf-help-link:hover{text-decoration:underline}
.nf-help-chips{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}
.nf-help-chip{border:1px solid var(--accent-line);background:var(--bg-surface);color:var(--accent-ink);border-radius:var(--r-full);padding:3px 10px;font-size:var(--fs-12);cursor:pointer;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.nf-help-chip:hover{background:var(--accent-soft)}
.nf-help-prev{padding:6px 8px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg-subtle);font-size:var(--fs-12);margin-bottom:8px;word-break:break-all}
.nf-help-prev.nf-help-ok{background:var(--ok-soft);border-color:var(--ok-line);color:var(--ok-ink)}
.nf-help-prev.nf-help-warn{background:var(--warn-soft);border-color:var(--warn-line);color:var(--warn-ink)}
.nf-help-muted{color:var(--ink-4)}
.nf-help-ok{color:var(--ok-ink)}
.nf-help-warn{color:var(--warn-ink)}
.nf-help-sec{border-top:1px solid var(--line-soft);padding:8px 0}
.nf-help-sec summary{cursor:pointer;display:flex;align-items:baseline;gap:6px;list-style:none;color:var(--ink-1);font-size:var(--fs-12)}
.nf-help-sec summary::-webkit-details-marker{display:none}
.nf-help-sec summary:before{content:"▸";color:var(--ink-4);font-size:10px}
.nf-help-sec[open] summary:before{content:"▾"}
.nf-help-sec summary b{font-weight:600}
.nf-help-cat{margin-left:auto;font-size:var(--fs-12);color:var(--ink-4);font-weight:400}
.nf-help-sig{display:block;margin:2px 0 4px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:var(--fs-12);color:var(--ink-3);word-break:break-all}
.nf-help-desc{margin:2px 0 6px;color:var(--ink-3);font-size:var(--fs-12)}
.nf-help-sec table{width:100%;border-collapse:collapse;font-size:var(--fs-12)}
.nf-help-sec th{text-align:left;color:var(--ink-3);font-weight:500;border-bottom:1px solid var(--line);padding:3px 4px;white-space:nowrap}
.nf-help-sec td{padding:3px 4px;vertical-align:top;border-bottom:1px dashed var(--line-soft)}
.nf-help-sec td code{white-space:nowrap;font-size:var(--fs-12)}
.nf-help-ins{border:1px solid var(--accent-line);background:var(--bg-surface);color:var(--accent-ink);border-radius:var(--r-sm);font-size:var(--fs-12);padding:1px 7px;cursor:pointer;white-space:nowrap}
.nf-help-ins:hover{background:var(--accent-soft)}
.nf-help-search input{width:100%;height:32px;padding:0 10px;border:1px solid var(--line-strong);border-radius:var(--r-sm);font-size:var(--fs-13);background:var(--bg-surface);color:var(--ink-1)}
.fh-notes{margin:8px 0 4px;padding-left:18px;color:var(--ink-3);font-size:var(--fs-12)}
.fh-notes li{margin:2px 0}
.nf-help-backdrop{display:none;position:fixed;inset:0;z-index:88;background:rgba(17,21,29,.45)}
.nf-help-backdrop.on,.nf-help-backdrop.show{display:block}
.nf-help-sheet{display:none;position:fixed;left:0;right:0;bottom:0;z-index:89;flex-direction:column;max-height:85vh;background:var(--bg-surface);border-radius:var(--r-lg) var(--r-lg) 0 0;box-shadow:0 -16px 48px rgba(17,21,29,.24);padding-bottom:env(safe-area-inset-bottom,0px)}
.nf-help-sheet.on,.nf-help-sheet.open{display:flex}
.nf-help-sheet[data-size="md"]{max-height:60vh}
.nf-help-sheet[data-size="lg"]{max-height:85vh}
.nf-help-grip{width:36px;height:4px;flex:0 0 4px;border-radius:var(--r-full);background:var(--line);margin:8px auto 0}
.nf-help-current{display:flex;gap:6px;align-items:baseline;flex-wrap:wrap;padding:6px 14px 8px;border-bottom:1px solid var(--line-soft);font-size:var(--fs-12);color:var(--ink-3)}
.nf-help-current b{color:var(--ink-1);font-family:ui-monospace,SFMono-Regular,Menlo,monospace;word-break:break-all}
.nf-help-sheet .nf-help-body{flex:1;min-height:0;padding:10px 14px 6px}
.nf-help-sheet .nf-help-sec table{font-size:var(--fs-12)}
.side-panel.nf-help-panel{z-index:90}
.nf-help-panel .nf-help-search{margin-bottom:8px}
@media (pointer:coarse),(max-width:640px){
  .nf-leaf .nf-example{display:none}
}
@media (pointer:coarse){
  .nf-leaf .nf-valwrap .nf-val{padding-right:6px}
  .nf-valwrap .nf-help-btn{position:static;transform:none;width:40px;height:40px;flex:0 0 40px;border-radius:var(--r-sm);font-size:12px}
}
.pagination{
  display:flex;align-items:center;gap:4px;flex-wrap:wrap;justify-content:center;
  padding:var(--sp-4) 0;font-size:var(--fs-12);color:var(--ink-3);
}
.pagination .page-btn,.pagination .active,.pagination .disabled,.pagination .nav-arrow{
  display:inline-grid;place-items:center;min-width:28px;height:28px;padding:0 8px;border-radius:var(--r-sm);
  border:1px solid var(--line);background:var(--bg-surface);color:var(--ink-2);text-decoration:none;font-size:var(--fs-12);
  transition:all var(--t-fast) var(--ease);
}
.pagination .page-btn:hover{background:var(--bg-hover);border-color:var(--line-strong);color:var(--ink-1)}
.pagination .active{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
.pagination .disabled{color:var(--ink-4);background:var(--bg-subtle);border-color:var(--line-soft);cursor:default}
.pagination .nav-arrow{font-size:14px;line-height:1}
.pagination .jump-box{display:inline-flex;align-items:center;gap:5px;margin-left:var(--sp-2);color:var(--ink-3)}
.pagination .jump-box input{width:52px;height:28px;text-align:center;font-size:var(--fs-12)}

/* ----------------------------------------------------------------- 10. 页签 */
.tabs{
  display:flex;align-items:center;gap:2px;position:relative;
  border-bottom:1px solid var(--line);margin-bottom:var(--sp-4);
}
.tab{
  appearance:none;border:0;background:transparent;font:inherit;font-size:var(--fs-13);font-weight:500;
  color:var(--ink-3);padding:9px 12px;cursor:pointer;position:relative;border-radius:var(--r-sm) var(--r-sm) 0 0;
  display:inline-flex;align-items:center;gap:6px;transition:color var(--t-fast) var(--ease);
}
.tab:hover{color:var(--ink-1);background:var(--bg-hover)}
.tab::after{
  content:"";position:absolute;left:8px;right:8px;bottom:-1px;height:2px;border-radius:2px 2px 0 0;
  background:var(--accent);transform:scaleX(0);transform-origin:center;transition:transform var(--t-med) var(--ease);
}
.tab.active{color:var(--ink-1);font-weight:600}
.tab.active::after{transform:scaleX(1)}
.tab .badge{margin-left:0}
.tabpanel{display:none}
.tabpanel.active{display:block;animation:panelIn var(--t-med) var(--ease)}
@keyframes panelIn{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}
/* 分段控件 */
.segment{
  display:inline-flex;align-items:center;padding:2px;gap:2px;background:var(--bg-sunken);
  border:1px solid var(--line);border-radius:var(--r-sm);
}
.segment button{
  appearance:none;border:0;background:transparent;font:inherit;font-size:var(--fs-12);font-weight:500;
  color:var(--ink-2);padding:4px 10px;border-radius:var(--r-xs);cursor:pointer;line-height:18px;
  transition:all var(--t-fast) var(--ease);
}
.segment button:hover{color:var(--ink-1)}
.segment button.active{background:var(--bg-surface);color:var(--ink-1);font-weight:600;box-shadow:var(--sh-1)}
.result-selector{margin-left:auto}

/* --------------------------------------------- 11. 抽屉 / 对话框 / 提示条 */
.side-panel{
  display:none;position:fixed;top:0;right:0;bottom:0;width:400px;max-width:92vw;z-index:80;
  background:var(--bg-surface);box-shadow:var(--sh-3);flex-direction:column;
  border-left:1px solid var(--line);animation:panelIn var(--t-med) var(--ease);
}
.side-panel.on,.side-panel.open{display:flex}   /* 生产 JS 加 .on；.open 为确认稿别名 */
.side-panel .panel-head{
  display:flex;align-items:center;gap:var(--sp-2);padding:var(--sp-4);border-bottom:1px solid var(--line-soft);
  flex:0 0 auto;
}
.side-panel .panel-head h3{font-size:var(--fs-14);font-weight:600;flex:1}
.side-panel > :not(.panel-head){padding:var(--sp-4);overflow-y:auto}
.side-panel > div[id^=fieldList],.side-panel .panel-body{overflow-y:auto}
.modal{
  display:none;position:fixed;inset:0;z-index:90;padding:var(--sp-4);
  background:rgba(17,21,29,.45);-webkit-backdrop-filter:blur(2px);backdrop-filter:blur(2px);
}
.modal.on,.modal.open{display:flex}   /* 同上 */
/* 对话框两种形态都要支持：
   ① 生产形态：.modal 内是 head/body/foot 三个并列兄弟（无包装），需纵向堆叠成一张卡；
   ② 确认稿形态：.modal 内是单个 .modal-box 包装。 */
.modal{flex-direction:column;align-items:center;justify-content:center}
.modal > .modal-head,.modal > .modal-body,.modal > .modal-foot{
  width:100%;max-width:520px;background:var(--bg-surface);margin:0;
  animation:modalIn var(--t-med) var(--ease);
}
.modal > .modal-head{border-radius:var(--r-lg) var(--r-lg) 0 0;border-bottom:1px solid var(--line-soft)}
.modal > .modal-body{overflow:auto;max-height:62vh}
.modal > .modal-foot{border-radius:0 0 var(--r-lg) var(--r-lg)}
.modal > .modal-head:last-child{border-radius:var(--r-lg)}
.modal > .modal-body:last-child{border-radius:0 0 var(--r-lg) var(--r-lg)}
.modal .modal-box{
  background:var(--bg-surface);border-radius:var(--r-lg);box-shadow:var(--sh-3);
  width:100%;max-width:520px;max-height:88vh;overflow:auto;animation:modalIn var(--t-med) var(--ease);
}
@keyframes modalIn{from{opacity:0;transform:translateY(8px) scale(.985)}to{opacity:1;transform:none}}
.modal-head{display:flex;align-items:center;gap:var(--sp-2);padding:var(--sp-4);border-bottom:1px solid var(--line-soft)}
.modal-head h3{font-size:var(--fs-16);font-weight:600}
.modal-body{padding:var(--sp-4)}
.modal-foot,.modal .modal-foot{
  display:flex;align-items:center;justify-content:flex-end;gap:var(--sp-2);
  padding:var(--sp-3) var(--sp-4);border-top:1px solid var(--line-soft);background:var(--bg-subtle);
}
/* 提示条 */
.flash{
  display:flex;align-items:flex-start;gap:var(--sp-2);padding:10px var(--sp-3);border-radius:var(--r-sm);
  font-size:var(--fs-13);line-height:var(--lh-13);margin-bottom:var(--sp-3);
  background:var(--bg-subtle);border:1px solid var(--line);color:var(--ink-1);
  border-left:3px solid var(--ink-4);
}
.flash::before{content:"";flex:0 0 auto;width:14px;height:14px;margin-top:3px;border-radius:var(--r-full);background:currentColor;opacity:.18}
.flash-info{background:var(--info-soft);border-color:var(--info-line);border-left-color:var(--info);color:var(--info-ink)}
.flash-success,.flash-ok{background:var(--ok-soft);border-color:var(--ok-line);border-left-color:var(--ok);color:var(--ok-ink)}
.flash-warn{background:var(--warn-soft);border-color:var(--warn-line);border-left-color:var(--warn);color:var(--warn-ink)}
.flash-error,.flash-danger{background:var(--danger-soft);border-color:var(--danger-line);border-left-color:var(--danger);color:var(--danger-ink)}
.flash-warn a,.flash-info a{color:inherit;text-decoration:underline;text-underline-offset:2px}
/* 执行失败「错误引导」：发生了什么 / 可能原因 / 如何解决 / 【编辑】入口
   （spec 2026-10-19 错误引导确认稿 v2，渲染入口为 report.render_sql_error_section） */
.flash-title{font-weight:600}
.flash-hint{margin-top:4px;font-size:var(--fs-12);line-height:var(--lh-12);color:var(--ink-2)}
.flash-hint strong{font-weight:600;color:var(--ink-1)}
.flash .grow{min-width:0}
.flash-actions{margin-left:auto;flex:0 0 auto;display:flex;align-items:center;gap:var(--sp-2)}
.flash-error a:not(.btn){color:inherit;text-decoration:underline;text-underline-offset:2px}
.flash-error .flash-hint a{font-weight:600}
.flash-details{margin-top:6px}
.flash-details summary{cursor:pointer;font-size:var(--fs-12);color:var(--ink-2)}
.flash-details pre{white-space:pre-wrap;font-size:var(--fs-12);color:var(--ink-2);margin:6px 0 0}
.memo-bar{
  display:flex;align-items:center;gap:var(--sp-3);padding:9px var(--sp-3);margin-bottom:var(--sp-3);
  background:var(--bg-surface);border:1px solid var(--line);border-left:3px solid var(--accent-line);
  border-radius:var(--r-sm);font-size:var(--fs-13);color:var(--ink-2);
}
.memo-bar .txt{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--ink-3);font-size:var(--fs-12)}
.memo-bar strong{font-size:var(--fs-12);color:var(--ink-2);font-weight:600}

/* --------------------------------------------------- 12. 徽标 / 状态点 */
.badge{
  display:inline-flex;align-items:center;gap:4px;height:20px;padding:0 7px;border-radius:var(--r-full);
  font-size:var(--fs-11);font-weight:600;line-height:1;background:var(--bg-subtle);color:var(--ink-2);
  border:1px solid var(--line);white-space:nowrap;vertical-align:middle;
}
.badge-ok{background:var(--ok-soft);color:var(--ok-ink);border-color:var(--ok-line)}
.badge-warn{background:var(--warn-soft);color:var(--warn-ink);border-color:var(--warn-line)}
.badge-danger{background:var(--danger-soft);color:var(--danger-ink);border-color:var(--danger-line)}
.badge-info{background:var(--info-soft);color:var(--info-ink);border-color:var(--info-line)}
.badge-neutral,.badge-pool{background:var(--bg-subtle);color:var(--ink-2);border-color:var(--line)}
.badge-accent{background:var(--accent-soft);color:var(--accent-ink);border-color:var(--accent-line)}
.cache-badge{
  display:inline-flex;align-items:center;gap:5px;height:22px;padding:0 9px;border-radius:var(--r-full);
  font-size:var(--fs-11);font-weight:500;background:var(--bg-subtle);color:var(--ink-2);border:1px solid var(--line);
}
.cache-badge::before{content:"";width:6px;height:6px;border-radius:var(--r-full);background:var(--ink-4)}
.cache-badge.fresh,.cache-badge.hit{background:var(--ok-soft);color:var(--ok-ink);border-color:var(--ok-line)}
.cache-badge.fresh::before,.cache-badge.hit::before{background:var(--ok)}
.cache-badge.stale,.cache-badge.warn{background:var(--warn-soft);color:var(--warn-ink);border-color:var(--warn-line)}
.cache-badge.stale::before,.cache-badge.warn::before{background:var(--warn)}
.cache-badge.miss,.cache-badge.off{background:var(--bg-subtle);color:var(--ink-3)}
.cache-badge.miss::before,.cache-badge.off::before{background:var(--ink-4)}
.dot{width:6px;height:6px;border-radius:var(--r-full);background:var(--ok);display:inline-block;flex:0 0 6px}
.dot.off,.dot.danger{background:var(--danger)}
.dot.warn{background:var(--warn)}
.pool-chip{
  display:inline-flex;align-items:center;gap:5px;max-width:140px;height:22px;padding:0 8px;
  background:var(--bg-subtle);border:1px solid var(--line);border-radius:var(--r-full);
  font-size:var(--fs-11);color:var(--ink-2);font-weight:500;
}
.pool-chip .txt{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.path-chip{
  display:inline-flex;align-items:center;height:20px;padding:0 7px;border-radius:var(--r-xs);
  background:var(--bg-subtle);border:1px solid var(--line);color:var(--ink-2);
  font-family:var(--font-mono);font-size:var(--fs-11);
}
/* 审计类型徽标 */
.audit-type{
  display:inline-flex;align-items:center;height:20px;padding:0 7px;border-radius:var(--r-xs);
  font-size:var(--fs-11);font-weight:600;white-space:nowrap;background:var(--bg-subtle);color:var(--ink-2);border:1px solid var(--line);
}
.audit-type-login{background:var(--accent-soft);color:var(--accent-ink);border-color:var(--accent-line)}
.audit-type-write{background:var(--warn-soft);color:var(--warn-ink);border-color:var(--warn-line)}
.audit-type-error{background:var(--danger-soft);color:var(--danger-ink);border-color:var(--danger-line)}
.audit-type-page_view,.audit-type-api_access{background:var(--info-soft);color:var(--info-ink);border-color:var(--info-line)}

/* ------------------------------- 13. 树 / API 行 / 报表卡片 / 列表卡 */
.tree{display:flex;flex-direction:column;gap:1px;font-size:var(--fs-13)}
.tree .cat{
  display:flex;align-items:center;gap:6px;padding:5px 6px;border-radius:var(--r-sm);cursor:pointer;
  color:var(--ink-2);transition:background var(--t-fast) var(--ease),color var(--t-fast) var(--ease);
}
.tree .cat:hover{background:var(--bg-hover);color:var(--ink-1)}
/* 独立展开箭头：折叠职责归箭头，行点击定位（BUG-3） */
.tree .cat-expand{
  width:16px;height:16px;flex:0 0 16px;display:inline-flex;align-items:center;justify-content:center;
  padding:0;margin-left:-2px;border:0;border-radius:var(--r-xs);background:transparent;
  color:var(--ink-3);font-size:10px;line-height:1;cursor:pointer;
  transition:background var(--t-fast) var(--ease),color var(--t-fast) var(--ease);
}
.tree .cat-expand:hover{background:var(--accent-soft);color:var(--accent-ink)}
.tree .cat-expand .chev{display:inline-flex;pointer-events:none}
.tree .cat-expand-space{width:16px;flex:0 0 16px;display:inline-block}
.tree .cat.active{background:var(--accent-soft);color:var(--accent-ink);font-weight:600}
.tree .cat .ico{width:15px;height:15px;flex:0 0 15px;color:var(--ink-4)}
.tree .cat.active .ico{color:var(--accent)}
.tree .cat .nm-wrap{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}
.tree .cat .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tree .cat .cat-path{display:none;font-size:var(--fs-11);line-height:1.35;font-weight:400;color:var(--ink-3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tree .cat.deep .nm{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;line-height:1.35}
.tree .cat.deep .cat-path{display:block}
.tree .cat .cnt{flex:0 0 auto;margin-left:auto;font-size:var(--fs-11);font-weight:600;color:var(--ink-3);font-variant-numeric:tabular-nums}
.tree .cat.active .cnt{color:var(--accent-ink)}
.tree .cat .ops{display:inline-flex;align-items:center;gap:2px;flex:0 0 auto}
.tree .cat .cat-more{
  width:22px;height:22px;padding:0;border:0;border-radius:var(--r-xs);background:transparent;
  color:var(--ink-3);font-size:14px;line-height:1;letter-spacing:-1px;cursor:pointer;
}
.tree .cat .cat-more:hover{background:var(--bg-active);color:var(--ink-1)}
.tree .cat .cat-action-form{display:none}
.tree .kids{display:none;margin-left:6px;padding-left:6px;border-left:1px solid var(--line-soft)}   /* 12px/级；cap 封顶 */
.tree .kids.on{display:block}
.tree .kids.cap{margin-left:0;padding-left:0;border-left:0}   /* 3 级后不再累加缩进（方案 A） */
aside.card .section-title{border-bottom:1px solid var(--line-soft)}
.tree-toggle{
  display:inline-flex;align-items:center;gap:6px;font-size:var(--fs-13);font-weight:600;
  color:var(--ink-1);background:transparent;border:0;cursor:pointer;padding:4px 0;
}
.tree-toggle:hover{color:var(--accent-ink)}

/* API 行卡片 */
.api-row{
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);
  margin-bottom:var(--sp-2);overflow:hidden;transition:border-color var(--t-fast) var(--ease),box-shadow var(--t-fast) var(--ease);
}
.api-row:hover{border-color:var(--accent-line);box-shadow:var(--sh-1)}
.api-main{
  display:flex;align-items:center;gap:var(--sp-3);padding:var(--sp-3) var(--sp-4);cursor:pointer;flex-wrap:wrap;
}
.api-main .name{font-size:var(--fs-14);font-weight:600;color:var(--ink-1)}
.api-main .name:hover{color:var(--accent-ink)}
.api-main .muted{font-size:var(--fs-12);color:var(--ink-3)}
.api-main .actions,.api-main .ops{margin-left:auto;display:flex;align-items:center;gap:var(--sp-2)}
.api-more{display:none;padding:var(--sp-3) var(--sp-4) var(--sp-4);border-top:1px solid var(--line-soft);background:var(--bg-subtle)}
.api-row.open .api-more,.api-more.on{display:block}   /* 生产 JS 加 .on；.open 为确认稿别名 */
.api-meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:var(--sp-2) var(--sp-4);margin-bottom:var(--sp-3)}
.api-meta > *{font-size:var(--fs-12);color:var(--ink-2)}
.api-desc{font-size:var(--fs-13);color:var(--ink-2);line-height:1.7;margin-bottom:var(--sp-3)}
.api-url-code,.api-url-code code{
  display:block;font-family:var(--font-mono);font-size:var(--fs-12);color:var(--ink-2);
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-xs);
  padding:6px 8px;margin-bottom:6px;overflow-x:auto;white-space:nowrap;
}
.api-more-btn{margin-left:auto}
.api-help{font-size:var(--fs-12);color:var(--ink-3)}

/* 报表卡片 / 双视图 */
.rpt-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:var(--sp-3)}
.rpt-card,.report-card{
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);padding:var(--sp-4);
  display:flex;flex-direction:column;gap:6px;transition:border-color var(--t-fast) var(--ease),box-shadow var(--t-fast) var(--ease),transform var(--t-fast) var(--ease);
}
.rpt-card:hover,.report-card:hover{border-color:var(--accent-line);box-shadow:var(--sh-2);transform:translateY(-1px)}
.rpt-card .name,.report-card .name{font-size:var(--fs-14);font-weight:600}
.rpt-card .muted,.report-card .muted{font-size:var(--fs-12);color:var(--ink-3);
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.card-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:var(--sp-3)}
.view-card{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:var(--sp-3)}
.view-card > .section,.view-card > div{background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);padding:var(--sp-4)}
.view-list{}
/* 排除规则行 */
.rule-row,.rule-group{display:flex;align-items:center;gap:var(--sp-2);font-size:var(--fs-13);padding:6px 0}
.nf-group-head{font-size:var(--fs-12);font-weight:600;color:var(--ink-2);padding:6px 0}
.schedule-row{display:flex;align-items:center;gap:var(--sp-2);padding:6px 0;font-size:var(--fs-13)}
.excl-fields{display:flex;flex-wrap:wrap;gap:var(--sp-2)}
.sched-reports-wrap{max-height:340px;overflow:auto;border:1px solid var(--line);border-radius:var(--r-sm)}
.rc-meta{display:flex;align-items:center;gap:var(--sp-3);font-size:var(--fs-12);color:var(--ink-3);flex-wrap:wrap}
.bind-col{font-weight:600;color:var(--ink-2);font-size:var(--fs-12)}
.bind-cell{font-size:var(--fs-12);color:var(--ink-2)}
.config-filter-box{
  display:flex;align-items:center;gap:var(--sp-2);margin-bottom:var(--sp-4);
}
.config-filter-input{
  height:34px;font-size:var(--fs-13);background:var(--bg-surface);border:1px solid var(--line-strong);
  border-radius:var(--r-sm);max-width:420px;
}

/* ------------------------------------------- 14. 代码面 / SQL 高亮 / Markdown */
/* 单一实现：底色 + 文字色必须成对出现。历史事故：<pre class="sql-debug code-block">
   同时命中「深底」与「深字」两条规则 → 正文 1.02:1 完全看不见。 */
pre,.code-block,.code-view,.sql-debug,.sql-preview,.sql-editor code{
  background:var(--code-bg);color:var(--code-ink);
  border:1px solid var(--code-border);border-radius:var(--r-sm);
  padding:12px 14px;margin:0;
  font-family:var(--font-mono);font-size:12.5px;line-height:1.75;
  overflow:auto;tab-size:2;white-space:pre-wrap;word-break:break-word;
}
pre b,pre strong{color:var(--code-kw);font-weight:600}
.sql-debug,.sql-preview{padding:12px 0}
.sql-debug pre,.sql-preview pre{
  background:transparent;border:0;border-radius:0;padding:0 14px;color:var(--code-ink);
}
/* 代码面工具条（语言标签 / 复制） */
.code-head{
  display:flex;align-items:center;gap:var(--sp-2);padding:7px 12px;
  background:var(--code-bg-2);border-bottom:1px solid var(--code-border);
  border-radius:var(--r-sm) var(--r-sm) 0 0;
  font-size:var(--fs-11);font-weight:600;letter-spacing:.04em;
  color:var(--code-dim);text-transform:uppercase;
}
.code-head .actions{margin-left:auto;display:flex;gap:6px;text-transform:none;letter-spacing:0}
.code-head .btn-ghost{color:var(--code-dim);height:22px;font-size:var(--fs-11)}
.code-head .btn-ghost:hover{background:rgba(255,255,255,.08);color:#fff}
.code-head + pre,.code-head + .code-view{border:0;border-radius:0 0 var(--r-sm) var(--r-sm)}
/* SQL 词法着色（同底色实测对比度 ≥6.4:1） */
.sql-hl-keyword{color:var(--code-kw);font-weight:600}
.sql-hl-string{color:var(--code-str)}
.sql-hl-number{color:var(--code-num)}
.sql-hl-comment{color:var(--code-comment);font-style:italic}
.sql-hl-function{color:var(--code-fn);font-weight:500}
/* 行内代码：浅色，与代码面明确区分 */
:not(pre) > code,.md-body code,td code,p code,li code{
  background:#eef0f4;border:1px solid var(--line-soft);border-radius:var(--r-xs);
  padding:1px 5px;color:var(--ink-1);font-size:12.5px;
}
/* SQL 编辑器（可编辑，保持浅色表单语境） */
/* .sql-editor 是「容器/编辑框」共用的外观类：只给边框与底色，**永不得设 overflow**。
   生产把该类直接挂在 <textarea class="sql-textarea sql-editor"> 上（config.py 报表编辑页
   ② SQL），写 overflow:hidden 会把编辑框自己的滚动条一起裁掉——2026-10-09 用户实测反馈
   「② SQL 缺少文本滚动条」（无头 Chrome：overflowY=hidden、scrollbarGutter=0、
   60 行 SQL 被裁在 clientHeight 318 / scrollHeight 1284）。滚动契约由 .sql-textarea 声明。 */
.sql-editor{border:1px solid var(--line-strong);border-radius:var(--r-sm);background:var(--bg-surface)}
.sql-toolbar{
  display:flex;align-items:center;gap:var(--sp-2);padding:7px 10px;
  border-bottom:1px solid var(--line-soft);background:var(--bg-subtle);
}
.sql-textarea{
  width:100%;border:0;border-radius:0;font-family:var(--font-mono);font-size:12.5px;line-height:1.75;
  padding:var(--sp-3) 14px;min-height:220px;background:var(--bg-surface);color:var(--ink-1);resize:vertical;
  overflow:auto;   /* 编辑框自身的滚动契约：长 SQL/备注必须出现滚动条，不靠 UA 默认 */
}
.sql-textarea:focus{box-shadow:none;border:0;outline:2px solid var(--accent);outline-offset:-2px}
/* Markdown 正文 */
/* 正文不设字符宽度上限：备注页卡需随屏幕自适应铺满（78ch 会把内容挤在左侧）。
   长行靠 word-break 兜底，pre/table 各自出滚动条。 */
.md-body{font-size:var(--fs-14);line-height:1.75;color:var(--ink-1);overflow-wrap:break-word}
.md-body h1{font-size:var(--fs-18);margin:0 0 var(--sp-3);padding-bottom:6px;border-bottom:1px solid var(--line-soft)}
.md-body h2{font-size:var(--fs-16);margin:var(--sp-4) 0 var(--sp-2)}
.md-body h3{font-size:var(--fs-14);margin:var(--sp-3) 0 var(--sp-2)}
.md-body p{margin:0 0 var(--sp-3)}
.md-body ul,.md-body ol{margin:0 0 var(--sp-3) var(--sp-4)}
.md-body li{margin-bottom:4px}
.md-body pre code{background:transparent;border:0;padding:0;color:inherit}
.md-body blockquote{border-left:3px solid var(--accent-line);padding-left:var(--sp-3);color:var(--ink-2);margin:0 0 var(--sp-3)}
.md-body table{margin-bottom:var(--sp-3)}
.md-body img{max-width:100%;border-radius:var(--r-sm)}
/* 快筛单元格：紧实的「操作符 + 值」成组控件（选择非“不筛选”时值输入框出现） */
.qf-row .filter-row{display:flex;gap:4px;align-items:center;min-width:0}
.qf-row .filter-op{
  width:auto;min-width:74px;max-width:96px;flex:0 0 auto;height:26px;
  font-size:var(--fs-12);padding:0 22px 0 8px;
}
.qf-row .filter-input{flex:1 1 auto;min-width:64px;max-width:150px;height:26px;font-size:var(--fs-12)}
.qf-row .filter-input:focus{max-width:220px}   /* 聚焦时临时放宽，失焦收回，避免把列撑开 */
.qf-row input[disabled]{background:var(--bg-subtle)}

/* 报表详情数据页签：表格工作区占满剩余视口（仅数据页；其它页签保持普通页面滚动） */
body.report-page.report-data-active{height:100vh;overflow:hidden}
@supports (height:100dvh){body.report-page.report-data-active{height:100dvh}}
body.report-page.report-data-active .app{height:100%;min-height:0;overflow:hidden}
body.report-page.report-data-active .main{height:100%;min-height:0;overflow:hidden}
body.report-page.report-data-active .container{
  height:100%;min-height:0;display:flex;flex-direction:column;overflow-y:auto;padding-bottom:var(--sp-3);
}
body.report-page.report-data-active .tabs{flex:0 0 auto;margin-bottom:var(--sp-3)}
body.report-page.report-data-active #reportDataPanel.active{flex:1 1 auto;display:flex;flex-direction:column;min-height:220px}
.report-data-workspace{
  flex:1 1 auto;min-height:0;display:flex;flex-direction:column;
}
.report-data-workspace .table-wrap{
  flex:1 1 auto;min-height:180px;max-height:none;overflow:auto;margin-bottom:var(--sp-2);
  overscroll-behavior:contain;
}
.report-data-workspace .pagination{flex:0 0 auto}

/* 报表数据单元格：紧凑截断 / 完整展开 */
#reportDataTable th,#reportDataTable td{vertical-align:middle}
#reportDataTable tbody td{padding:8px 12px;color:var(--ink-1);background:var(--bg-surface)}
#reportDataTable tbody tr:hover td{background:var(--bg-hover)}
#reportDataTable .cell-inner{
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;
  max-width:320px;line-height:18px;word-break:break-word;overflow-wrap:anywhere;
}
#reportDataTable td.num .cell-inner,#reportDataTable .cell-inner.short{max-width:none;-webkit-line-clamp:1;white-space:nowrap}
#reportDataPanel.full-mode #reportDataTable .cell-inner{display:block;-webkit-line-clamp:unset;overflow:visible;max-height:none;white-space:normal}
#reportDataTable tbody td.truncated{cursor:pointer}
#reportDataTable tbody td.truncated:hover .cell-inner{color:var(--accent-ink)}
#reportDataTable tbody td.truncated::after{
  content:"查看全文";display:inline-block;margin-left:6px;font-size:var(--fs-12);line-height:18px;
  color:var(--accent-ink);background:var(--bg-surface);border:1px solid var(--accent-line);
  border-radius:var(--r-full);padding:0 8px;vertical-align:middle;
}
#reportDataPanel.full-mode #reportDataTable tbody td.truncated{cursor:default}
#reportDataPanel.full-mode #reportDataTable tbody td.truncated::after{display:none}

/* 双层吸顶：列名行 + 快筛行 */
#reportDataTable thead th{
  position:sticky;top:0;z-index:12;background:color-mix(in srgb,var(--bg-subtle) 96%,transparent);
}
#reportDataTable thead .qf-row td{
  position:sticky;top:38px;z-index:11;background:var(--bg-subtle);
}

/* 任意前缀列冻结 */
#reportDataTable .frozen{position:sticky !important;left:var(--freeze-left,0px)}
#reportDataTable thead tr.head-row th.frozen{z-index:20}
#reportDataTable thead .qf-row td.frozen{z-index:19;top:38px}
#reportDataTable tbody td.frozen{z-index:6;background:var(--bg-surface)}
#reportDataTable tbody tr:hover td.frozen{background:var(--bg-hover)}
#reportDataTable .frozen.frozen-edge{box-shadow:1px 0 0 var(--line-strong)}
#reportDataTableWrap.x-scrolled .frozen.frozen-edge{box-shadow:2px 0 6px rgba(17,21,29,.12)}
#reportDataTable .th-inner{display:inline-flex;align-items:center;gap:4px;max-width:100%}
#reportDataTable .th-pin{
  display:inline-grid;place-items:center;width:18px;height:18px;margin-left:2px;padding:0;
  border:1px solid transparent;border-radius:var(--r-xs);background:transparent;color:var(--ink-4);
  cursor:pointer;flex:0 0 auto;
}
#reportDataTable .th-pin:hover{background:var(--bg-active);color:var(--ink-1);border-color:var(--line)}
#reportDataTable .th-pin[aria-pressed="true"]{color:var(--accent-ink);background:var(--accent-soft);border-color:var(--accent-line)}
#reportDataTable .th-pin svg{width:11px;height:11px;fill:currentColor;display:block}
.freeze-chip{
  display:inline-flex;align-items:center;height:28px;padding:0 10px;border-radius:var(--r-full);
  background:var(--bg-sunken);border:1px solid var(--line);color:var(--ink-3);font-size:var(--fs-12);
  white-space:nowrap;max-width:320px;overflow:hidden;text-overflow:ellipsis;
}
.freeze-chip.on{background:var(--accent-soft);border-color:var(--accent-line);color:var(--accent-ink);font-weight:600}
.table-mode-seg button[aria-pressed="true"]{background:var(--bg-surface);color:var(--ink-1);font-weight:600;box-shadow:var(--sh-1)}

/* 单元格全文浮层 */
.cell-pop-backdrop{position:fixed;inset:0;z-index:90;background:rgba(15,19,27,.32);display:none}
.cell-pop-backdrop.on{display:block}
.cell-pop{
  position:fixed;z-index:91;left:50%;top:50%;transform:translate(-50%,-50%);
  width:min(760px,calc(100vw - 32px));max-height:calc(100vh - 48px);
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-lg);box-shadow:var(--sh-3);
  display:none;flex-direction:column;overflow:hidden;
}
.cell-pop.on{display:flex}
.cell-pop .pop-head{display:flex;align-items:center;gap:8px;padding:12px 14px;border-bottom:1px solid var(--line);background:var(--bg-subtle)}
.cell-pop .pop-head h3{margin:0;font-size:var(--fs-14);color:var(--ink-1)}
.cell-pop .pop-head .col-name{font-size:var(--fs-12);color:var(--ink-3);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cell-pop .pop-head .close{margin-left:auto;border:0;background:transparent;color:var(--ink-3);font-size:20px;line-height:1;width:28px;height:28px;border-radius:var(--r-sm);cursor:pointer}
.cell-pop .pop-head .close:hover{background:var(--bg-active);color:var(--ink-1)}
.cell-pop .pop-body{flex:1 1 auto;min-height:0;overflow:auto;padding:12px 14px;background:var(--code-bg)}
.cell-pop .pop-body pre{font-family:var(--font-mono);font-size:12px;line-height:1.7;color:var(--code-ink);white-space:pre-wrap;word-break:break-word;overflow-wrap:anywhere;margin:0}
.cell-pop .pop-foot{display:flex;align-items:center;gap:8px;padding:10px 14px;border-top:1px solid var(--line);background:var(--bg-surface)}
.cell-pop .pop-foot .hint{font-size:var(--fs-12);color:var(--ink-3);flex:1;min-width:0}
.cell-pop .pop-foot .hint.ok{color:var(--ok-ink);font-weight:600}

/* --------------------------------------------------- 16. 页面级细节 */
/* 概览 */
.grid-stat + .card,.grid-stat + .grid-2{margin-top:var(--sp-4)}
/* 报表详情工具行 */
.tabpanel[data-panel=data] .toolbar{border-bottom:0}
.tabpanel[data-panel=data] > .toolbar + .filterbar{margin-top:var(--sp-3)}
/* 表格里的表单（快筛） */
.qf-row form{display:contents}
/* 排序列头 */
th > .sort-links + .filter-row{margin-top:4px}
/* 审计筛选快捷 */
.audit-filters input[type=date]{min-width:150px}

/* ------------------------------------------------------------ 17. 工具类 */
.text-right{text-align:right}
.nowrap{white-space:nowrap}
.tnum{font-variant-numeric:tabular-nums}
.mt-0{margin-top:0}
.mb-0{margin-bottom:0}

/* ------------------------------------------------- 18. 收尾 / 动效降级 */
@media (max-width:1280px){
  .grid-3{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media (max-width:1024px){
  .split,.split.split-resizable{grid-template-columns:minmax(0,1fr)}
  .grid-2{grid-template-columns:minmax(0,1fr)}
  .grid-3{grid-template-columns:minmax(0,1fr)}
  aside.card{position:static}
  .container{padding-left:var(--sp-4);padding-right:var(--sp-4)}
  .split-resizer{display:none}
  .cat-sheet-open{display:inline-flex}
  #cat-tree-panel{display:none}
  .field-dock-tip{display:none}
}
@media (max-width:640px){
  .container{padding:12px}
  .grid-stat{grid-template-columns:minmax(0,1fr)}
  .page-head{align-items:flex-start}
  .page-head .actions{width:100%}
  .filterbar input[type=text]{min-width:100%}
  .filterbar label{width:100%}
  .filterbar input,.filterbar select{width:100%}
  .formbar{flex-wrap:wrap}
  .formbar .right{width:100%;justify-content:flex-end}
  .field-ws-head{padding:10px 12px}
  .field-ws-head h3{font-size:var(--fs-16)}
  .field-ws-sub{font-size:var(--fs-11)}
  .field-ws-tools{padding:8px 12px;gap:6px}
  .field-ws-search{flex:1 1 100%;min-width:0}
  .field-ws-stat{display:none}
  .field-ws-tools .btn{flex:1 1 auto;height:30px;padding:0 8px;font-size:var(--fs-12)}
  .field-ws-scroll{padding:10px 12px 14px;gap:10px}
  .field-ws-zone-head{padding:8px 10px}
  .field-ws-hint{display:none}
  .field-ws-wall{padding:8px}
  #fieldShownWall{flex-direction:column;flex-wrap:nowrap}
  .field-ws-chip.shown-chip{flex:0 0 auto;width:100%;max-width:none;min-width:0}
  #fieldHiddenWall{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}
  #fieldHiddenWall .field-ws-chip{width:100%}
  .field-ws-chip.hidden-chip .name{max-width:none}
  .field-ws-foot{flex-wrap:wrap;padding:8px 12px;row-gap:6px}
  .field-ws-foot .summary{flex-basis:100%}
  .field-ws-foot .acts{margin-left:auto}
}
@media (prefers-reduced-motion:reduce){
  *,*::before,*::after{animation-duration:.001ms!important;animation-iteration-count:1!important;transition-duration:.001ms!important}
}

/* ------------------------------------- 20. 页面级组件补全（原散在内联样式里） */
/* 通用工具 */
.hidden{display:none!important}
/* 报表中心：搜索框 */
.search-box{position:relative;display:flex;align-items:center;flex:0 1 320px;min-width:180px}
.search-box svg{position:absolute;left:10px;width:15px;height:15px;color:var(--ink-4);pointer-events:none}
.search-box input,.search-box .input{padding-left:32px;height:32px}
/* 报表卡片（报表中心） */
.report-card{position:relative}
.report-card .t{font-size:var(--fs-14);font-weight:600;color:var(--ink-1);line-height:var(--lh-13)}
.report-card .meta{font-size:var(--fs-12);color:var(--ink-3)}
.report-card .desc{font-size:var(--fs-12);color:var(--ink-3);line-height:1.6;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.report-card .tags{display:flex;flex-wrap:wrap;gap:5px;margin-top:auto;padding-top:var(--sp-2)}
/* 报表配置卡片视图 */
.rpt-card{position:relative;gap:8px}
.rpt-card .rc-pick{position:absolute;top:12px;right:12px}
.rpt-card .rc-top{display:flex;align-items:center;gap:var(--sp-2);padding-right:24px}
.rpt-card .rc-name{font-size:var(--fs-14);font-weight:600;line-height:var(--lh-13)}
.rpt-card .rc-name a{color:var(--ink-1)}
.rpt-card .rc-name a:hover{color:var(--accent-ink)}
.rpt-card .rc-sql{margin:2px 0;color:var(--ink-3)}
.rpt-card .rc-memo{font-size:var(--fs-12);color:var(--ink-3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rpt-card .rc-foot{display:flex;align-items:center;gap:var(--sp-2);margin-top:auto;padding-top:var(--sp-2);border-top:1px solid var(--line-soft)}
.rpt-card .rc-ops{display:inline-flex;align-items:center;gap:4px;margin-left:auto}
.rpt-card .rc-ops form{display:inline}
.rpt-card .rc-api{font-size:var(--fs-12);color:var(--ink-3)}
.rpt-card .rc-api:hover{color:var(--accent-ink)}
/* 批量操作浮条 */
.batch-bar{display:flex;align-items:center;gap:var(--sp-2);flex-wrap:wrap;font-size:var(--fs-13);color:var(--ink-2)}
.batch-float{
  position:sticky;bottom:14px;z-index:35;margin:var(--sp-3) 0 0;padding:10px 14px;
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);
  box-shadow:var(--sh-2);
}
.batch-float select,.batch-float input{width:auto;height:28px;font-size:var(--fs-12);min-width:150px}
/* 方案A：动作分组 + 缓存设置（含保活）两行，避免 flex-wrap 拆散同一组 */
.batch-group{display:inline-flex;align-items:center;gap:8px;padding:4px 10px;border-left:1px solid var(--line)}
.batch-group:first-child{border-left:0;padding-left:0}
.batch-cache-group{flex-direction:column;align-items:flex-start;gap:6px}
.batch-cache-group .batch-row{display:inline-flex;align-items:center;gap:10px;white-space:nowrap}
.batch-group-title{font-weight:600;color:var(--ink-1)}
.batch-field{display:inline-flex;align-items:center;gap:6px}
.batch-unit,.batch-hint{color:var(--ink-3);font-size:var(--fs-12)}
.batch-hint{white-space:normal}
.batch-float input[type=number]{width:72px;min-width:0}
.batch-cache-group select{min-width:120px}
/* 日期快捷 */
.date-shortcuts{display:inline-flex;align-items:center;gap:6px}
/* 页头内联报表切换器 */
.select.compact-switch{
  width:auto;height:28px;font-size:var(--fs-13);font-weight:500;color:var(--ink-2);
  border-color:var(--line);background-color:var(--bg-surface);min-width:130px;
}
/* 导出对话框字段集 / 备注预览 */
fieldset.fs{border:1px solid var(--line);border-radius:var(--r-sm);padding:var(--sp-3) var(--sp-4);margin:0 0 var(--sp-3)}
fieldset.fs legend{font-size:var(--fs-12);font-weight:600;color:var(--ink-2);padding:0 6px}
.memo-preview{margin-top:var(--sp-2);padding:var(--sp-3);background:var(--bg-subtle);border:1px solid var(--line-soft);border-radius:var(--r-sm);min-height:56px}
/* 嵌套筛选构建器 */
.nf-builder{font-size:var(--fs-13);color:var(--ink-2);display:flex;flex-direction:column;gap:var(--sp-2)}
.nf-builder > div:first-child{font-size:var(--fs-12);color:var(--ink-3)}
/* 可折叠调试块 */
.debug-info{border-top:1px solid var(--line-soft);padding-top:var(--sp-2);margin-top:var(--sp-2)}
.debug-toggle{
  appearance:none;border:0;background:transparent;font:inherit;font-size:var(--fs-13);font-weight:600;
  color:var(--ink-2);cursor:pointer;padding:6px 0;display:inline-flex;align-items:center;gap:6px;
}
.debug-toggle:hover{color:var(--accent-ink)}
.debug-content{padding:var(--sp-2) 0 var(--sp-3)}
/* 抽屉遮罩 */
.backdrop{position:fixed;inset:0;z-index:70;background:rgba(17,21,29,.42);display:none}
.backdrop.on,.backdrop.show{display:block}   /* 生产 JS 加 .on */
/* 调度表单绑定表 */
.sched-reports{width:100%;font-size:var(--fs-12)}
.sched-reports th{font-size:var(--fs-11)}
/* 审计类型补充 */
.audit-type-web_access{background:var(--info-soft);color:var(--info-ink);border-color:var(--info-line)}
.audit-type-operation{background:var(--accent-soft);color:var(--accent-ink);border-color:var(--accent-line)}
.audit-type-login_fail,.audit-type-security{background:var(--danger-soft);color:var(--danger-ink);border-color:var(--danger-line)}
/* 生产遗留笔误 class */
.btn-smbtn-sm{height:26px;padding:0 9px;font-size:var(--fs-12)}
/* 概览快捷入口：3 列网格、44px 行高，末行单个时整行铺满（消除末行缺口） */
.card > .grid-3 > .btn{height:44px;font-size:var(--fs-13);justify-content:center}
.card > .grid-3 > .btn:last-child:nth-child(3n+1){grid-column:1 / -1}
/* 统计磁贴：6 磁贴排成 2×3（避免末行 ragged） */
.grid-stat{grid-template-columns:repeat(3,minmax(0,1fr))}
/* 可排序表头：默认次级色，hover/当前列才用主文字色 */
.sort-link{color:var(--ink-2)}
.sort-link:hover{color:var(--ink-1)}
/* 分页器内所有按钮统一 28px */
.pagination .btn{height:28px;padding:0 10px;font-size:var(--fs-12)}

/* --------------------------------------------- 19. 色调变体（同一套结构） */
/* 石墨蓝：更中性、更“工具” */
html[data-tint=steel]{
  --accent:#3f6ad8; --accent-hover:#355cc0; --accent-press:#2b4c9e;
  --accent-ink:#2b4c9e; --accent-soft:#f2f6ff; --accent-soft-2:#e2eaff; --accent-line:#c9d8f8;
}
html[data-tint=steel] .sidebar .brand .logo{background:linear-gradient(150deg,#6ea0f0,#3f6ad8 55%,#2b4c9e)}
/* 松绿：更冷静、偏“运维” */
html[data-tint=pine]{
  --accent:#0f8a6a; --accent-hover:#0c7358; --accent-press:#0a5c46;
  --accent-ink:#075c45; --accent-soft:#f0fbf6; --accent-soft-2:#dcf5ea; --accent-line:#b6e6d5;
}
html[data-tint=pine] .sidebar .brand .logo{background:linear-gradient(150deg,#3fbf9a,#0f8a6a 55%,#0a5c46)}

/* 树节点名 / API 单元格 / 调度表单微调 */
.api-cell a{font-size:var(--fs-12);color:var(--ink-2);display:inline-flex;align-items:center;gap:4px}
.api-cell a:hover{color:var(--accent-ink)}
.sched-form{display:flex;flex-direction:column;gap:var(--sp-4)}

/* ============ 21. 报表配置页重设计：分组卡 + 多级层级 + 行卡片 ============ */
/* 分组卡（一级分类） */
.cat-block{background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);margin-bottom:var(--sp-3);overflow:hidden}
.cat-block > .cat-head{
  display:flex;align-items:center;gap:var(--sp-2);padding:10px 14px;
  background:var(--bg-subtle);border-bottom:1px solid var(--line-soft);
}
.cat-block > .cat-head .cat-name{display:inline-flex;align-items:center;gap:7px;font-size:var(--fs-13);font-weight:600;color:var(--ink-1)}
.cat-block > .cat-head .cat-name svg{color:var(--ink-4)}
.cat-block > .cat-head .actions{margin-left:auto;display:flex;align-items:center;gap:2px;opacity:0;transition:opacity var(--t-fast) var(--ease)}
.cat-block:hover > .cat-head .actions,.cat-block:focus-within > .cat-head .actions{opacity:1}
.cat-block .cat-head .tree-toggle{font-size:var(--fs-13);font-weight:600;padding:2px 0}
.cat-block .cat-head .tree-toggle .chev{transition:transform var(--t-fast) var(--ease);display:inline-flex}
.cat-block.collapsed .cat-head .tree-toggle .chev{transform:rotate(-90deg)}
/* 折叠只作用「当前这一级」：本级的列表体（.cat-body）与卡片体（.cat-cards）
   必须一同隐藏，下级容器（.cat-children）整体收起。
   历史缺陷：只写了 .cat-body/.cat-children —— 卡片视图下 .rpt-grid.cat-cards
   不在选择器内且当时不带 .hidden，点折叠只收起下级、本级卡片留在原地
   （用户实测：折叠被错误地用到下一级，且无法实现当前级别全部折叠）。 */
.cat-block.collapsed > .cat-body,
.cat-block.collapsed > .cat-cards,
.cat-block.collapsed > .cat-children{display:none}

/* 层级导轨：父子关系靠「竖线 + 节点横线 + 逐级缩进 + 字号下沉」表达，不靠表格缩进 */
.cat-children{position:relative;margin-left:22px;padding:10px 0 10px 20px;border-left:1px solid var(--line)}
.cat-children > .cat-block{position:relative;margin-bottom:var(--sp-2);box-shadow:none}
.cat-children > .cat-block::before{
  content:"";position:absolute;left:-20px;top:17px;width:11px;height:1px;background:var(--line);
}
.cat-children > .cat-block > .cat-head{background:var(--bg-surface);border-bottom:1px solid var(--line-soft)}
.cat-children > .cat-block > .cat-head .cat-name{color:var(--ink-2);font-weight:600}
.cat-children > .cat-block > .cat-head .cat-name svg{color:var(--ink-4)}
.cat-block .cat-children .cat-children{margin-left:18px;padding-left:18px;border-left-color:var(--line)}
.cat-block .cat-children .cat-children > .cat-block > .cat-head .cat-name{font-size:var(--fs-12);color:var(--ink-2)}
/* 层级深度色带：三级及以上用主色系小圆点做锚点，避免无限缩进 */
.cat-depth-dot{width:6px;height:6px;border-radius:var(--r-full);flex:0 0 6px;background:var(--line-strong)}
.cat-depth-1 > .cat-head .cat-depth-dot{background:var(--accent)}
.cat-depth-2 > .cat-head .cat-depth-dot{background:var(--accent-line)}
.cat-depth-3 > .cat-head .cat-depth-dot{background:var(--line-strong)}

/* 报表行卡片（替代 10 列挤压表格） */
.rpt-body{display:flex;flex-direction:column}
.rpt-row{
  display:flex;align-items:center;gap:12px;padding:11px 14px;
  border-bottom:1px solid var(--line-soft);transition:background var(--t-fast) var(--ease);
}
.rpt-row:last-child{border-bottom:0}
.rpt-row:hover{background:var(--bg-hover)}
.rpt-row.picked{background:var(--accent-soft)}
.rpt-row .pick{display:flex;align-items:center;flex:0 0 auto}
.rpt-main{flex:1 1 auto;min-width:0;display:flex;flex-direction:column;gap:4px}
.rpt-line1{display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap}
.rpt-line1 .nm{font-size:var(--fs-14);font-weight:600;color:var(--ink-1);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
.rpt-line1 .nm:hover{color:var(--accent-ink)}
.rpt-meta{display:flex;align-items:center;flex-wrap:wrap;gap:6px;font-size:var(--fs-12);color:var(--ink-3);min-width:0}
.rpt-memo{font-size:var(--fs-12);color:var(--ink-3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
.rpt-sql{
  font-family:var(--font-mono);font-size:var(--fs-12);color:var(--ink-3);
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%;
}
.rpt-ops{
  flex:0 0 auto;display:flex;align-items:center;gap:2px;
  opacity:0;transition:opacity var(--t-fast) var(--ease);
}
.rpt-row:hover .rpt-ops,.rpt-row:focus-within .rpt-ops,.rpt-row.picked .rpt-ops{opacity:1}
/* 配置 chips：把「默认分页 / 缓存 / TTL」三列并成一列，消除挤压 */
.cfg-chips{display:inline-flex;align-items:center;gap:4px;flex-wrap:wrap;min-width:0}
.cfg-chip{
  display:inline-flex;align-items:center;gap:4px;height:20px;padding:0 7px;
  border-radius:var(--r-xs);background:var(--bg-subtle);border:1px solid var(--line);
  font-size:var(--fs-11);color:var(--ink-2);white-space:nowrap;
}
.cfg-chip b{font-weight:600;color:var(--ink-1);font-variant-numeric:tabular-nums}
.cfg-chip.ok{background:var(--ok-soft);border-color:var(--ok-line);color:var(--ok-ink)}
.cfg-chip.ok b{color:var(--ok-ink)}
.cfg-chip.warn{background:var(--warn-soft);border-color:var(--warn-line);color:var(--warn-ink)}
.cfg-chip.warn b{color:var(--warn-ink)}
.cfg-chip.accent{background:var(--accent-soft);border-color:var(--accent-line);color:var(--accent-ink)}
.cfg-chip.accent b{color:var(--accent-ink)}
.cfg-chip .dot{width:5px;height:5px;flex:0 0 5px}
/* 分类路径（方案 B：单表 + 路径列） */
.cat-path{display:inline-flex;align-items:center;gap:4px;font-size:var(--fs-12);color:var(--ink-3);white-space:nowrap}
.cat-path .sep{color:var(--ink-4)}
.cat-path .leaf{color:var(--ink-2);font-weight:500}
.cat-path .rt{color:var(--accent-ink);font-weight:500}
/* 方案切换条 */
.scheme-bar{
  display:flex;align-items:center;gap:var(--sp-3);flex-wrap:wrap;
  padding:10px 14px;margin-bottom:var(--sp-4);
  background:var(--accent-soft);border:1px solid var(--accent-line);border-radius:var(--r-md);
  font-size:var(--fs-12);color:var(--accent-ink);
}
.scheme-bar strong{font-weight:600}
.scheme-bar .segment{background:var(--bg-surface);border-color:var(--accent-line)}
.scheme-bar .segment button.active{background:var(--accent);color:#fff}
/* 空分组提示 */
.cat-empty{padding:14px;font-size:var(--fs-12);color:var(--ink-3);border-top:1px dashed var(--line);display:flex;align-items:center;gap:8px;justify-content:space-between}
.cat-empty .add{color:var(--accent-ink);font-weight:500}
@media (max-width:1400px){.split:not(.split-resizable){grid-template-columns:220px minmax(0,1fr)}}

.nowrap-chips{flex-wrap:nowrap;overflow:hidden}

/* —— 报表配置页 v2：卡片视图（与列表视图同数据各渲一份，.view-list/.view-card 语义与生产一致） —— */
.cat-cards{padding:12px 14px;display:grid;grid-template-columns:repeat(auto-fill,minmax(272px,1fr));gap:12px}
.cat-cards .rpt-card{padding:12px 14px;border-radius:var(--r-sm);gap:6px;min-width:0}
.cat-cards .rpt-card .rc-top{padding-right:22px}
.cat-cards .rpt-card .rc-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cat-cards .rpt-card .rc-sql{
  font-family:var(--font-mono);font-size:12px;color:var(--ink-3);
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
}
.cat-cards .rpt-card .rc-memo{
  font-size:var(--fs-12);color:var(--ink-3);min-height:36px;   /* 固定两行高度，卡片底边对齐 */
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;
}
.cat-cards .rpt-card .rc-meta{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.cat-cards .rpt-card .rc-foot{display:flex;align-items:center;gap:8px;margin-top:auto;padding-top:8px;border-top:1px solid var(--line-soft)}
.cat-cards .rpt-card .rc-ops{margin-left:auto;display:inline-flex;gap:2px;opacity:0;transition:opacity var(--t-fast) var(--ease)}
.cat-cards .rpt-card:hover .rc-ops,.cat-cards .rpt-card.picked .rc-ops{opacity:1}
.rpt-card.picked{border-color:var(--accent-line);background:var(--accent-soft)}

/* —— JS 运行时切换的动态类（必须存在，否则交互无视觉反馈） —— */
@keyframes rowHighlightFade{from{background:var(--accent-soft-2)}to{background:transparent}}
.row-highlight{animation:rowHighlightFade 2s ease forwards}
/* 左树定位锚点（BUG-3）：「全部报表」无对应 .cat-block，用零高锚点代表右侧顶部。
   scroll-margin-top 避开粘性页头，保证定位后目标不被遗住。 */
.cat-anchor{height:0;scroll-margin-top:72px}
.cat-block{scroll-margin-top:72px}
.flash.fading-out{opacity:0;transition:opacity .5s ease}
.btn-group{display:inline-flex;gap:8px;flex-wrap:wrap}
.btn-link{background:none;border:none;color:var(--accent-ink);height:auto;padding:0;font-weight:500}
.btn-link:hover{text-decoration:underline;text-underline-offset:2px}
.btn[disabled],.btn.disabled{opacity:.5;pointer-events:none}
.btn.loading{position:relative;color:transparent}
.btn.loading::after{
  content:"";position:absolute;width:14px;height:14px;border:2px solid rgba(255,255,255,.4);
  border-top-color:#fff;border-radius:var(--r-full);animation:querySpin .7s linear infinite;
}
.pagination .page-span,
.pagination a:not(.page-btn):not(.nav-arrow){
  display:inline-grid;place-items:center;min-width:28px;height:28px;padding:0 8px;border-radius:var(--r-sm);
  border:1px solid var(--line);background:var(--bg-surface);color:var(--ink-2);font-size:var(--fs-12);
}
.pagination a:not(.page-btn):not(.nav-arrow):hover{background:var(--bg-hover);border-color:var(--line-strong);color:var(--ink-1)}

/* ============ 22. 生产组件补全（原由页面级 CSS / 小分片提供，迁入单一来源） ============ */
/* —— 迷你按钮变体（原 _MINIBTN_CSS） —— */
.btn-mini-outline,.btn-mini-outline-light,.btn-mini-outline-key{
  background:var(--bg-surface);border:1px solid var(--line-strong);color:var(--ink-2);
}
.btn-mini-outline:hover,.btn-mini-outline-light:hover,.btn-mini-outline-key:hover{
  background:var(--bg-hover);border-color:#a9aeb8;color:var(--ink-1);
}
.btn-mini-outline-accent{background:var(--accent-soft);border:1px solid var(--accent-line);color:var(--accent-ink)}
.btn-mini-outline-accent:hover{background:var(--accent-soft-2);color:var(--accent-press)}
.btn-mini-success{background:var(--ok);border-color:var(--ok);color:#fff}
.btn-mini-success:hover{background:#037048;border-color:#037048;color:#fff}
.btn-mini-s{height:22px;padding:0 6px;font-size:var(--fs-11)}
.btn-mini-m{height:26px;padding:0 9px;font-size:var(--fs-12)}

/* —— 报表页工具条 .controls（原 report._CSS） —— */
.controls{
  display:flex;align-items:center;gap:var(--sp-3);flex-wrap:wrap;
  padding:12px var(--sp-4);background:var(--bg-subtle);border:1px solid var(--line);
  border-radius:var(--r-md);margin-bottom:var(--sp-4);
}
.controls label{display:inline-flex;align-items:center;gap:var(--sp-2);font-size:var(--fs-13);font-weight:500;color:var(--ink-2)}
.controls select{width:auto;height:30px;font-size:var(--fs-13)}
.controls .stat{margin-left:auto;font-size:var(--fs-12);color:var(--ink-3)}

/* —— 排序条 / 排序项 —— */
.sort-bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:8px 0;font-size:var(--fs-12);color:var(--ink-2)}
.sort-tag{
  display:inline-flex;align-items:center;gap:3px;padding:2px 8px;
  background:var(--accent-soft);border:1px solid var(--accent-line);border-radius:var(--r-xs);
  color:var(--accent-ink);font-size:var(--fs-12);
}
.sort-prio{
  display:inline-grid;place-items:center;min-width:15px;height:15px;padding:0 3px;
  background:var(--accent);color:#fff;border-radius:var(--r-full);font-size:10px;font-weight:600;
}
.sort-item{
  display:flex;align-items:center;gap:8px;padding:7px 9px;border:1px solid var(--line);
  border-radius:var(--r-sm);background:var(--bg-surface);cursor:grab;user-select:none;
}
.sort-item:hover{border-color:var(--accent-line);background:var(--accent-soft)}
.sort-up,.sort-down,.sort-remove{
  width:22px;height:22px;flex:0 0 22px;display:inline-grid;place-items:center;padding:0;
  border:1px solid var(--line);border-radius:var(--r-xs);background:var(--bg-surface);
  color:var(--ink-3);font-size:10px;line-height:1;cursor:pointer;
}
.sort-up:hover,.sort-down:hover{background:var(--bg-hover);color:var(--ink-1);border-color:var(--line-strong)}
.sort-remove{color:var(--ink-3);font-size:11px}
.sort-remove:hover{background:var(--danger-soft);border-color:var(--danger-line);color:var(--danger-ink)}
.sort-up:disabled,.sort-down:disabled{opacity:.4;cursor:not-allowed}
.clear-filter{display:inline-block;margin-left:8px;font-size:var(--fs-12);color:var(--ink-3)}
.clear-filter:hover{color:var(--danger-ink)}

/* —— 嵌套筛选构建器（nf-*） —— */
.nf-leaf,.nf-group{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:6px 0}
.nf-col,.nf-op{width:auto;min-width:104px;height:28px;font-size:var(--fs-12)}
.nf-op{min-width:88px}
.nf-val{flex:1 1 160px;max-width:240px;height:28px;font-size:var(--fs-12)}
.nf-val:disabled{background:var(--bg-subtle)}
.nf-example{font-size:var(--fs-11);color:var(--ink-4)}
.nf-rm{
  width:22px;height:22px;display:inline-grid;place-items:center;padding:0;border:1px solid var(--line);
  border-radius:var(--r-xs);background:var(--bg-surface);color:var(--ink-3);cursor:pointer;font-size:11px;
}
.nf-rm:hover{background:var(--danger-soft);border-color:var(--danger-line);color:var(--danger-ink)}
.nf-leaf.nf-copied{background:var(--accent-soft);border-radius:var(--r-xs)}
.nf-andor{width:auto;min-width:96px;height:28px;font-size:var(--fs-12);font-weight:600}
.nf-children{margin-left:14px;padding-left:12px;border-left:1px solid var(--line);display:flex;flex-direction:column;gap:2px}
.nf-empty{padding:var(--sp-4);text-align:center;font-size:var(--fs-12);color:var(--ink-3)}

/* —— 调度排除规则编辑器（excl-*） —— */
.excl-node{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:6px 0}
.excl-children{margin-left:14px;padding-left:12px;border-left:1px solid var(--line);display:flex;flex-direction:column;gap:2px}
.excl-type,.excl-op,.excl-dow{width:auto;height:28px;font-size:var(--fs-12)}
.excl-type{min-width:132px}
.excl-dow{min-width:88px}
.excl-from,.excl-to{width:auto;height:28px;font-size:var(--fs-12);padding:0 8px}
.excl-on{font-size:var(--fs-12);color:var(--ink-3)}

/* —— 报表切换卡 / 报表列表（report._CSS .report-select/.report-list） —— */
.report-select label{display:block;margin-bottom:6px;font-size:var(--fs-13);font-weight:500;color:var(--ink-2)}
.report-select select{width:100%;height:34px;font-size:var(--fs-13)}
.report-list{list-style:none;padding:0;margin-top:4px}
.report-list li{padding:7px 0;border-bottom:1px solid var(--line-soft)}
.report-list li:last-child{border-bottom:0}
.report-list a{display:flex;align-items:center;gap:8px;font-size:var(--fs-13);font-weight:500}
.report-list a::before{content:"→";color:var(--ink-4);font-weight:400}

/* —— 配置表单（原 config._CONFIG_EXTRA_CSS 的双栏网格） —— */
form.config-form{max-width:1200px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));
  grid-auto-flow:dense;column-gap:32px;row-gap:16px;align-items:start}
form.config-form.sched-form{max-width:1560px}
.branding-current{display:flex;align-items:center;gap:12px;padding:10px 12px;background:var(--bg-subtle);border:1px solid var(--line);border-radius:var(--r-md)}
.branding-current-icon{width:32px;height:32px;border:1px solid var(--line);border-radius:var(--r-sm);flex:none;image-rendering:pixelated}
.branding-current-main{display:flex;flex-direction:column;gap:2px;min-width:0}
.branding-current-title{font-size:var(--fs-13);font-weight:600;color:var(--ink-1)}
.branding-current-main .muted{font-size:var(--fs-12)}
form.config-form .span-full{grid-column:1 / -1}
.config-form label{display:block;margin-top:0;font-weight:600;font-size:var(--fs-13);color:var(--ink-2)}
.config-form .field-hint{display:block;margin-top:4px;font-weight:400;color:var(--ink-3);font-size:var(--fs-12)}
.config-form .check-inline{display:inline-flex;align-items:center;gap:6px;font-weight:400;margin:4px 18px 4px 0;cursor:pointer}
.config-form textarea{font-family:var(--font-mono);font-size:var(--fs-12);min-height:100px;resize:vertical}
.config-form .form-actions{margin-top:var(--sp-4);display:flex;align-items:center;gap:var(--sp-3);flex-wrap:wrap}
.config-form .form-actions .cancel{color:var(--ink-3);font-size:var(--fs-13);font-weight:500}
.config-form .form-actions .cancel:hover{color:var(--ink-1)}
.config-form .form-actions .test-result{font-size:var(--fs-13);font-weight:500;align-self:center}
.config-form .form-actions .test-result.ok{color:var(--ok-ink)}
.config-form .form-actions .test-result.err{color:var(--danger-ink)}
.proxy-box{grid-column:1 / -1;border:1px solid var(--line);border-radius:var(--r-md);background:var(--bg-subtle);padding:var(--sp-3);display:flex;flex-direction:column;gap:var(--sp-3)}
.proxy-head{display:flex;align-items:center;gap:8px;font-weight:600;font-size:var(--fs-13);color:var(--ink-2)}
.proxy-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--sp-3) var(--sp-4)}
.proxy-test-row{display:flex;align-items:center;gap:var(--sp-3);flex-wrap:wrap}
.proxy-test-row .test-result{font-size:var(--fs-13);font-weight:500}
.proxy-test-row .test-result.ok{color:var(--ok-ink)}
.proxy-test-row .test-result.err{color:var(--danger-ink)}
.pool-proxy-note{margin-top:4px}
@media (max-width:640px){.proxy-grid{grid-template-columns:1fr}}
.sched-reports-wrap{max-height:320px;overflow:auto;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg-surface)}
table.sched-reports{width:100%;border-collapse:separate;border-spacing:0;font-size:var(--fs-12)}
table.sched-reports thead th{position:sticky;top:0;background:var(--bg-subtle);text-align:left;padding:8px 12px;
  border-bottom:1px solid var(--line);color:var(--ink-2);font-weight:600;height:auto}
table.sched-reports tbody td{padding:7px 12px;border-bottom:1px solid var(--line-soft);vertical-align:middle}
table.sched-reports tbody tr:last-child td{border-bottom:0}
table.sched-reports .bind-col{width:56px;text-align:center}
/* SQL 预览 / 备注预览显隐（原 .show 契约） */
.sql-preview.show,.memo-preview.show{display:block}
.sql-preview:not(.show),.memo-preview:not(.show){display:none}

/* —— 加载遮罩 / 空态（原 _COMMON_CSS query-loading-overlay） —— */
.query-loading-overlay{
  display:none;                       /* 默认隐藏；JS 加 .show 才显示 */
  position:fixed;inset:0;z-index:200;flex-direction:column;align-items:center;justify-content:center;
  gap:var(--sp-3);background:rgba(17,21,29,.34);-webkit-backdrop-filter:blur(1.5px);backdrop-filter:blur(1.5px);
  color:var(--ink-1);font-size:var(--fs-13);font-weight:500;
}
.query-loading-overlay.show{display:flex}
.query-loading-overlay .spinner{
  width:34px;height:34px;border:3px solid rgba(255,255,255,.55);border-top-color:var(--accent);
  border-radius:var(--r-full);animation:querySpin .8s linear infinite;
}
@keyframes querySpin{to{transform:rotate(360deg)}}
.empty-state{color:var(--ink-3);font-size:var(--fs-13);padding:var(--sp-6) var(--sp-3);text-align:center}
.empty-state .icon{font-size:26px;line-height:1;opacity:.45;margin-bottom:8px}
.empty-state-row td{background:var(--bg-surface)}

/* —— 最近查看（报表中心） —— */
.recent-reports{margin-bottom:var(--sp-4)}
.recent-title{font-size:var(--fs-12);font-weight:600;color:var(--ink-3);margin-bottom:8px}
.recent-cards{display:flex;gap:8px;flex-wrap:wrap}
.recent-card{
  display:inline-flex;align-items:center;max-width:240px;height:28px;padding:0 12px;
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-full);
  color:var(--accent-ink);font-size:var(--fs-13);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
}
.recent-card:hover{border-color:var(--accent-line);background:var(--accent-soft);color:var(--accent-press)}

/* —— 杂项钩子 —— */
.sql-head{white-space:nowrap}
.report-checkbox{vertical-align:middle;margin:0}
.mermaid{
  background:var(--bg-subtle);border:1px solid var(--line);border-radius:var(--r-sm);
  padding:12px;font-family:var(--font-mono);font-size:var(--fs-12);overflow:auto;color:var(--ink-2);
}
.result-mode-section{display:flex;align-items:center;gap:var(--sp-2);flex-wrap:wrap}
.on{color:var(--ok-ink)}
.gone{color:var(--ink-3);text-decoration:line-through}
.act{color:var(--accent-ink);font-weight:500}

/* 规则 JSON 只读框（原内联深色样式 → 类） */
.code-textarea{
  width:100%;min-height:80px;margin:0;padding:12px;resize:vertical;
  background:var(--code-bg);color:var(--code-ink);border:1px solid var(--code-border);
  border-radius:var(--r-sm);font-family:var(--font-mono);font-size:12.5px;line-height:1.6;
}
.code-textarea:focus{outline:2px solid var(--accent);outline-offset:-2px}

/* 触屏：聚焦时把快筛输入框放大到固定宽度（JS 加 .filter-input-touch） */
.filter-input-touch{
  width:min(320px,80vw) !important;min-width:min(320px,80vw);
  box-shadow:0 8px 24px -6px rgba(17,21,29,.28);
  border-color:var(--accent) !important;background:var(--bg-surface);
}

/* —— 报表配置左栏：⋯ 操作菜单与移动端分类弹层（方案 A） —— */
#cat-action-menu{
  position:fixed;z-index:120;min-width:172px;padding:4px;display:none;
  background:var(--bg-surface);border:1px solid var(--line);border-radius:var(--r-md);
  box-shadow:var(--sh-3);
}
#cat-action-menu.on{display:block}
#cat-action-menu a,#cat-action-menu button{
  display:flex;align-items:center;width:100%;padding:8px 10px;border:0;border-radius:var(--r-sm);
  background:transparent;color:var(--ink-1);font:inherit;font-size:var(--fs-12);text-align:left;
  text-decoration:none;cursor:pointer;
}
#cat-action-menu a:hover,#cat-action-menu button:hover{background:var(--bg-hover);text-decoration:none}
#cat-action-menu button.danger{color:var(--danger-ink)}
#cat-action-menu button.danger:hover{background:var(--danger-soft)}
#cat-action-menu .menu-sep{height:1px;background:var(--line-soft);margin:4px 2px}
.sheet-menu, #cat-action-menu.sheet-menu{
  left:12px!important;right:12px;bottom:calc(12px + env(safe-area-inset-bottom,0px));top:auto!important;
  min-width:0;border-radius:14px;padding:6px;
}
#cat-action-menu.sheet-menu a,#cat-action-menu.sheet-menu button{padding:12px;font-size:var(--fs-14)}

.cat-sheet-backdrop{
  position:fixed;inset:0;z-index:110;display:none;background:rgba(17,21,29,.42);
}
.cat-sheet-backdrop.on{display:block}
.cat-sheet{
  position:fixed;left:0;right:0;bottom:0;z-index:115;display:none;flex-direction:column;
  max-height:84vh;background:var(--bg-surface);border-radius:18px 18px 0 0;
  box-shadow:0 -16px 48px rgba(17,21,29,.24);padding-bottom:env(safe-area-inset-bottom,0px);
}
.cat-sheet.on{display:flex}
.cat-sheet-head{
  display:flex;align-items:center;gap:var(--sp-2);padding:12px 14px 8px;
  border-bottom:1px solid var(--line-soft);
}
.cat-sheet-head h2{font-size:var(--fs-14);font-weight:600;margin:0}
.cat-sheet-path{flex:1;min-width:0;font-size:var(--fs-11);color:var(--ink-3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cat-sheet-close{
  width:32px;height:32px;flex:0 0 32px;border:0;border-radius:var(--r-full);
  background:var(--bg-subtle);color:var(--ink-2);font-size:16px;cursor:pointer;
}
.cat-sheet-body{overflow:auto;padding:8px 10px 12px;overscroll-behavior:contain}
.cat-sheet-foot{
  display:flex;gap:var(--sp-2);padding:10px 14px calc(10px + env(safe-area-inset-bottom,0px));
  border-top:1px solid var(--line-soft);
}
.cat-sheet-foot .btn{flex:1;height:40px;justify-content:center}
.cat-sheet .cat{padding:8px 6px;min-height:46px}
.cat-sheet .cat .cat-expand,
.cat-sheet .cat .cat-expand-space{width:40px;height:40px;flex:0 0 40px;font-size:14px}
.cat-sheet .cat .cat-more{width:36px;height:36px;font-size:16px}
.cat-sheet .cat .nm{font-size:var(--fs-14)}
@media (pointer:coarse){
  #cat-tree .cat-expand,#cat-tree .cat-expand-space{width:36px;height:36px;flex:0 0 36px}
}
@media (pointer:coarse){ .split-resizer{display:none} }
"""

MD_CSS = """
.md-body { font-size: 14px; line-height: 1.7; color: #1e293b; overflow-wrap: break-word; }
.md-body > :first-child { margin-top: 0; }
.md-body > :last-child { margin-bottom: 0; }
.md-body p { margin: 8px 0; }
.md-body h1, .md-body h2, .md-body h3, .md-body h4 {
  color: #0f172a; font-weight: 700; line-height: 1.35; margin: 20px 0 10px;
}
.md-body h1 { font-size: 21px; padding-bottom: 8px; border-bottom: 2px solid #e2e8f0; }
.md-body h2 { font-size: 18px; padding-bottom: 6px; border-bottom: 1px solid #eef2f7; }
.md-body h3 { font-size: 16px; }
.md-body h4 { font-size: 14px; color: #334155; }
.md-body ul, .md-body ol { margin: 6px 0; padding-left: 1.6em; }
.md-body ul ul, .md-body ol ol, .md-body ul ol, .md-body ol ul { margin: 2px 0; }
.md-body li { margin: 3px 0; }
.md-body li::marker { color: #94a3b8; }
.md-body blockquote {
  margin: 10px 0; padding: 8px 14px; background: #f8fafc;
  border-left: 3px solid #818cf8; border-radius: 0 6px 6px 0; color: #475569;
}
.md-body blockquote p { margin: 4px 0; }
.md-body code {
  font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace;
  background: #eef2f7; padding: 2px 6px; border-radius: 4px;
  font-size: 0.9em; color: #be185d;
}
.md-body pre {
  background: #0f172a; color: #e2e8f0; padding: 12px 14px; border-radius: 8px;
  overflow-x: auto; font-size: 13px; line-height: 1.6; margin: 10px 0;
}
.md-body pre code { background: none; padding: 0; color: inherit; font-size: 13px; }
.md-body .highlight {
  background: #0f172a; color: #e2e8f0; border-radius: 8px;
  overflow-x: auto; margin: 10px 0;
}
.md-body .highlight pre { background: none; padding: 12px 14px; margin: 0; }
.md-body .highlight code { background: none; padding: 0; color: inherit; }
.md-body pre.mermaid {
  background: #fff; border: 1px solid #e2e8f0; color: #334155;
  text-align: center; padding: 12px;
}
.md-body a { color: #4f46e5; text-decoration: none; border-bottom: 1px solid rgba(79,70,229,0.3); transition: border-color 0.15s; }
.md-body a:hover { border-bottom-color: #4f46e5; }
.md-body hr { border: none; border-top: 1px solid #e2e8f0; margin: 16px 0; }
.md-body img { max-width: 100%; height: auto; border-radius: 8px; }
.md-body table { margin: 10px 0; font-size: 13px; border-collapse: collapse; width: auto; max-width: 100%; }
.md-body th, .md-body td { border: 1px solid #e2e8f0; padding: 6px 12px; }
.md-body th { background: #f8fafc; }
.md-body tbody tr:hover { background: #f8fafc; }
.md-body del { color: #64748b; }
"""

COMMON_CSS = BASE_CSS + COMMON_CSS

SQL_HIGHLIGHT_JS = r"""
function h(t) {
  return t.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}
function highlight(txt) {
  var s = txt.replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>');
  var kw = 'SELECT|FROM|WHERE|AND|OR|NOT|IN|IS|NULL|LIKE|BETWEEN|EXISTS|AS|ON|JOIN|INNER|OUTER|LEFT|RIGHT|CROSS|FULL|NATURAL|USING|GROUP|BY|HAVING|ORDER|ASC|DESC|LIMIT|OFFSET|INSERT|INTO|VALUES|UPDATE|SET|DELETE|CREATE|TABLE|DROP|ALTER|ADD|COLUMN|INDEX|UNIQUE|PRIMARY|KEY|FOREIGN|REFERENCES|CASCADE|DEFAULT|DISTINCT|COUNT|SUM|AVG|MIN|MAX|CASE|WHEN|THEN|ELSE|END|UNION|ALL|EXCEPT|INTERSECT|WITH|RECURSIVE|REPLACE|TRUNCATE|EXPLAIN|DESCRIBE|SHOW|USE|DATABASE|IF|EXISTS|GRANT|REVOKE';
  var re = new RegExp(
    "('(?:[^'\\\\]|\\\\.)*'|\"(?:[^\"\\\\]|\\\\.)*\")|" +
    "(--[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/)|" +
    "\\b(\\d+(?:\\.\\d+)?)\\b|" +
    "\\b(" + kw + ")\\b|" +
    "\\b(\\w+)(?=\\s*\\()",
    "gi"
  );
  return s.replace(re, function(m, str, cmt, num, kw, fn) {
    if (str) return '<span class="sql-hl-string">' + str + '</span>';
    if (cmt) return '<span class="sql-hl-comment">' + cmt + '</span>';
    if (num) return '<span class="sql-hl-number">' + num + '</span>';
    if (kw) return '<span class="sql-hl-keyword">' + kw + '</span>';
    if (fn)  return '<span class="sql-hl-function">' + fn + '</span>';
    return m;
  });
}
"""

SQL_FORMATTER_JS = r"""
function fmt(t) {
  if (!t || !t.trim()) return t;
  var s = t.replace(/\s*;\s*$/,""), toks = [], lines = [], indent = 0, clauseCount = 0;
  s = s.replace(/(--[^\n]*|\/\*[\s\S]*?\*\/|'(?:[^'\\]|\\.|'')*'|"(?:[^"\\]|\\.|"")*"|`(?:[^`\\]|\\.|``)*`)/g,
    function(m) { toks.push(m); return "\u0001" + (toks.length - 1) + "\u0001"; });
  var parts = s.split(/\b(INNER\s+JOIN|LEFT\s+JOIN|RIGHT\s+JOIN|CROSS\s+JOIN|FULL\s+JOIN|NATURAL\s+JOIN|INSERT\s+INTO|DELETE\s+FROM|CREATE\s+TABLE|DROP\s+TABLE|ALTER\s+TABLE|GROUP\s+BY|ORDER\s+BY|UNION\s+ALL|SELECT|FROM|WHERE|JOIN|ON|AND|OR|GROUP|BY|HAVING|ORDER|LIMIT|OFFSET|UNION|VALUES|SET|CASE|WHEN|THEN|ELSE|END|INTO)\b/i);
  for (var i = 0; i < (parts ? parts.length : 0); i++) {
    var p = parts[i];
    if (!p || !p.trim()) continue;
    var w = p.trim(), u = w.toUpperCase();
    function pad() {
      if (indent === 0) return "";
      if (indent === 1) return "  ";
      return Array(indent + 1).join("  ");
    }
    if (u === "SELECT") { indent = indent === 0 ? 1 : (clauseCount > 0 && indent++); lines.push(pad() + "SELECT"); indent = 2; clauseCount++; }
    else if (u === "FROM" || u === "INNER JOIN" || u === "LEFT JOIN" || u === "RIGHT JOIN" || u === "CROSS JOIN" || u === "FULL JOIN" || u === "NATURAL JOIN" || u === "JOIN") { indent = Math.max(1, indent - 1); lines.push(pad() + w); indent = 2; }
    else if (u === "ON") { lines.push(pad() + w); indent = 2; }
    else if (u === "WHERE") { indent = Math.max(1, indent - 1); lines.push(pad() + "WHERE"); indent = 2; }
    else if (u === "AND" || u === "OR") { lines.push(pad() + w); indent = 2; }
    else if (u === "GROUP BY" || u === "GROUP") { indent = Math.max(1, indent - 1); lines.push(pad() + "GROUP BY"); indent = 2; }
    else if (u === "HAVING") { indent = Math.max(1, indent - 1); lines.push(pad() + "HAVING"); indent = 2; }
    else if (u === "ORDER BY" || u === "ORDER") { indent = Math.max(1, indent - 1); lines.push(pad() + "ORDER BY"); indent = 2; }
    else if (u === "LIMIT") { indent = Math.max(1, indent - 1); lines.push(pad() + "LIMIT"); indent = 1; }
    else if (u === "OFFSET") { lines.push(pad() + "OFFSET"); indent = 1; }
    else if (u === "UNION" || u === "UNION ALL") { indent = 0; lines.push(""); lines.push(w); }
    else if (u === "VALUES") { lines.push(pad() + "VALUES"); indent = 2; }
    else if (u === "SET") { lines.push(pad() + "SET"); indent = 2; }
    else if (u === "DELETE FROM" || u === "INSERT INTO" || u === "CREATE TABLE" || u === "DROP TABLE" || u === "ALTER TABLE") { indent = 0; lines.push(w); indent = 2; }
    else if (u === "CASE") { lines.push(pad() + "CASE"); indent++; }
    else if (u === "WHEN") { lines.push(pad() + "WHEN"); indent = 2; }
    else if (u === "THEN" || u === "ELSE") { lines.push(pad() + w); }
    else if (u === "END") { indent = Math.max(1, indent - 1); lines.push(pad() + "END"); }
    else if (u === "INTO") { lines.push(pad() + "INTO"); indent = 1; }
    else { lines.push(pad() + w); }
  }
  return lines.map(function(l) {
    return l.replace(/\u0001(\d+)\u0001/g, function(m, n) { return toks[+n]; });
  }).join("\n") + ";";
}
"""

API_TEMPLATE_JS = r'''
<script>
  var TPL_DEFAULTS = {
    single: '{\n  "data": {{data}},\n  "total": {{total}},\n  "page": {{page}},\n  "page_size": {{page_size}},\n  "total_pages": {{total_pages}}\n}',
    all: '{\n  "results": {{results}},\n  "mode": {{mode}},\n  "page": {{page}},\n  "page_size": {{page_size}}\n}'
  };
  var TPL_KEYS = {
    single: ['data', 'total', 'page', 'page_size', 'total_pages', 'full', 'meta'],
    all: ['results', 'mode', 'page', 'page_size', 'full', 'meta']
  };
  var TPL_META_SAMPLE = {
    "generated_at": "2026-08-05 10:00:00 +0800",
    "expires_at": null,
    "last_invalidated_at": null,
    "config_version": "ab12cd34"
  };
  var TPL_SAMPLE = {
    single: {
      data: [{"客户ID": 1, "客户名称": "张三"}, {"客户ID": 2, "客户名称": "李四"}],
      total: 42, page: 1, page_size: 20, total_pages: 3, full: true,
      meta: TPL_META_SAMPLE
    },
    all: {
      results: [{
        "name": "结果1",
        "data": [{"客户ID": 1, "客户名称": "张三"}, {"客户ID": 2, "客户名称": "李四"}],
        "total": 42, "page": 1, "page_size": 42, "total_pages": 1
      }],
      mode: "all", page: 1, page_size: 42, full: true,
      meta: TPL_META_SAMPLE
    }
  };
  function currentTemplateMode() {
    var radios = document.getElementsByName('result_mode');
    for (var i = 0; i < radios.length; i++) {
      if (radios[i].checked) return radios[i].value;
    }
    return 'single';
  }
  function lineColOf(text, pos) {
    var line = 1, col = 1;
    for (var i = 0; i < pos && i < text.length; i++) {
      if (text.charAt(i) === '\n') { line++; col = 1; } else { col++; }
    }
    return { line: line, col: col };
  }
  function jsonErrorLoc(msg, replaced) {
    var m = msg.match(/line (\d+) column (\d+)/);
    if (m) return { line: +m[1], col: +m[2] };
    m = msg.match(/position (\d+)/);
    if (m) return lineColOf(replaced, +m[1]);
    return null;
  }
  function renderTemplatePreview() {
    var ta = document.getElementById('json-template-input');
    var pre = document.getElementById('template-preview');
    var err = document.getElementById('template-preview-error');
    if (!ta || !pre || !err) return;
    var mode = currentTemplateMode();
    var tpl = ta.value;
    pre.textContent = '';
    err.textContent = '';
    if (!tpl.trim()) {
      pre.textContent = '（留空 = 默认输出）';
      return;
    }
    var re = /\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}/g;
    var keys = TPL_KEYS[mode];
    var m;
    while ((m = re.exec(tpl)) !== null) {
      if (keys.indexOf(m[1]) === -1) {
        var loc = lineColOf(tpl, m.index);
        err.textContent = '未知占位符 {{' + m[1] + '}} 位于第 ' + loc.line + ' 行第 ' + loc.col + ' 列；可用占位符: ' + keys.join(', ');
        return;
      }
    }
    var sqCbs = document.querySelectorAll('.smart-quote-cb');
    var smartMode = sqCbs.length > 0 && Array.prototype.some.call(sqCbs, function(cb) {
      return cb.checked;
    });
    var replaced = tpl.replace(re, function(mm, key) {
      var v = TPL_SAMPLE[mode][key];
      if (v === undefined) return 'null';
      return JSON.stringify(v);
    });
    if (smartMode) {
      // 智能去引号：判定逻辑单一来源在后端（复用约定），占位预览不做第二套实现
      pre.textContent = replaced + '\n（智能去引号模式：字符串值按勾选形态去引号，以真实数据预览为准）';
      return;
    }
    try {
      var parsed = JSON.parse(replaced);
      pre.textContent = JSON.stringify(parsed, null, 2);
    } catch (e) {
      var loc = jsonErrorLoc(e.message, replaced);
      if (loc) {
        err.textContent = 'JSON 格式非法（第 ' + loc.line + ' 行第 ' + loc.col + ' 列附近）: ' + e.message;
      } else {
        err.textContent = 'JSON 格式非法: ' + e.message;
      }
    }
  }
  function resetTemplateToDefault() {
    var ta = document.getElementById('json-template-input');
    if (!ta) return;
    ta.value = TPL_DEFAULTS[currentTemplateMode()];
    renderTemplatePreview();
  }
  function previewWithRealData() {
    var btn = document.getElementById('preview-live-btn');
    if (!btn) return;
    var pre = document.getElementById('template-preview');
    var err = document.getElementById('template-preview-error');
    var urlPath = btn.getAttribute('data-url');
    if (!urlPath || !pre || !err) return;
    btn.disabled = true;
    btn.textContent = '预览中...';
    var fd = new URLSearchParams();
    var ta = document.getElementById('json-template-input');
    fd.append('json_template', ta ? ta.value : '');
    var ruleTa = document.getElementsByName('rule_json')[0];
    fd.append('rule_json', ruleTa ? ruleTa.value : '');
    var radios = document.getElementsByName('result_mode');
    for (var i = 0; i < radios.length; i++) {
      if (radios[i].checked) fd.append('result_mode', radios[i].value);
    }
    var idxSel = document.getElementsByName('result_index')[0];
    fd.append('result_index', idxSel ? idxSel.value : '0');
    var rlInput = document.getElementsByName('row_limit')[0];
    fd.append('row_limit', rlInput ? rlInput.value : '0');
    var sqHidden = document.getElementById('smart-quote-flags-input');
    fd.append('smart_quote_flags', sqHidden ? sqHidden.value : '0');
    var reportSel = document.getElementById('report-id-select');
    fd.append('report_id', reportSel ? reportSel.value : '');
    var originInput = document.getElementsByName('original_report_id')[0];
    fd.append('original_report_id', originInput ? originInput.value : '');
    fetch(urlPath, {method: 'POST', body: fd})
      .then(function(r) {
        return r.json().catch(function() {
          return {ok: false, error: '响应解析失败（HTTP ' + r.status + '）'};
        });
      })
      .then(function(data) {
        if (data && data.ok) {
          try {
            pre.textContent = JSON.stringify(JSON.parse(data.output), null, 2);
          } catch (e) {
            pre.textContent = data.output;
          }
          err.textContent = '';
        } else {
          pre.textContent = '';
          err.textContent = '真实数据预览失败: ' + ((data && data.error) || '未知错误');
        }
      })
      .catch(function(e) {
        err.textContent = '真实数据预览失败: ' + e;
      })
      .then(function() {
        btn.disabled = false;
        btn.textContent = '用真实数据预览';
      });
  }
  function updateTemplateMode() {
    var mode = currentTemplateMode();
    var badgesSingle = document.getElementById('tpl-badges-single');
    var badgesAll = document.getElementById('tpl-badges-all');
    var defSingle = document.getElementById('tpl-default-single');
    var defAll = document.getElementById('tpl-default-all');
    if (badgesSingle) badgesSingle.style.display = mode === 'single' ? 'block' : 'none';
    if (badgesAll) badgesAll.style.display = mode === 'all' ? 'block' : 'none';
    if (defSingle) defSingle.style.display = mode === 'single' ? 'block' : 'none';
    if (defAll) defAll.style.display = mode === 'all' ? 'block' : 'none';
    renderTemplatePreview();
  }
  function updateTemplateState() {
    var fmtSel = document.querySelector('select[name="output_format"]');
    var isCsv = fmtSel && fmtSel.value === 'csv';
    var ta = document.getElementById('json-template-input');
    var btn = document.getElementById('template-reset-btn');
    var liveBtn = document.getElementById('preview-live-btn');
    var hint = document.getElementById('template-csv-hint');
    var section = document.getElementById('template-section');
    if (ta) ta.disabled = isCsv;
    if (btn) btn.disabled = isCsv;
    if (liveBtn) liveBtn.disabled = isCsv;
    if (hint) hint.style.display = isCsv ? 'inline' : 'none';
    if (section) section.style.opacity = isCsv ? '0.55' : '1';
  }
  onReady(function() {
    var radios = document.getElementsByName('result_mode');
    for (var i = 0; i < radios.length; i++) {
      radios[i].addEventListener('change', updateTemplateMode);
    }
    var fmtSel = document.querySelector('select[name="output_format"]');
    if (fmtSel) fmtSel.addEventListener('change', updateTemplateState);
    updateTemplateMode();
    updateTemplateState();
  });
</script>
'''

EXCL_EDITOR_JS = """
(function(){
  var DOWS = ["mon","tue","wed","thu","fri","sat","sun"];
  var DOW_LABELS = {mon:"一",tue:"二",wed:"三",thu:"四",fri:"五",sat:"六",sun:"日"};

  function el(html){var t=document.createElement("template");
    t.innerHTML=html.trim();return t.content.firstChild;}
  function rulesBox(){return document.getElementById("excl-rules");}
  function hiddenBox(){return document.getElementById("excl-json");}
  function sourceBox(){return document.getElementById("excl-source");}

  function leafFields(type,data){
    data=data||{};
    var w="padding:4px 6px;border:1px solid #cbd5e1;border-radius:6px";
    if(type==="dow"){
      var h="",set=data.in||[];
      for(var i=0;i<DOWS.length;i++){var d=DOWS[i];
        var ck=set.indexOf(d)>=0?" checked":"";
        h+='<label>'
          +'<input type="checkbox" class="excl-dow" value="'+d+'"'+ck+">"
          +DOW_LABELS[d]+"</label>";}
      return '<span>'+h+'</span>';
    }
    if(type==="tod")
      return '<span>从 <input type="time" class="excl-from" value="'
        +(data.from||"21:00")+'" style="'+w+'"> 到 <input type="time" '
        +'class="excl-to" value="'+(data.to||"09:00")+'" style="'+w
        +'">（含边界，可跨午夜）</span>';
    if(type==="date")
      return '<span>日期（逗号分隔 YYYY-MM-DD）<input type="text" '
        +'class="excl-on" value="'+(data.on||[]).join(",")+'" style="'
        +w+';width:220px"></span>';
    return '<span>自 <input type="date" class="excl-from" value="'
      +(data.from||"")+'" style="'+w+'"> 至 <input type="date" '
      +'class="excl-to" value="'+(data.to||"")+'" style="'+w
      +'">（闭区间）</span>';
  }

  function nodeHtml(kind,type){
    var head;
    if(kind==="group"){
      head='<select class="excl-op" style="padding:3px 5px;border:1px solid '
        +'#cbd5e1;border-radius:6px"><option value="OR">任一命中（OR）</option>'
        +'<option value="AND">全部满足（AND）</option></select>';
    }else{
      head='<select class="excl-type" onchange="exclRebuild(this)">'
        +'<option value="dow">星期（dow）</option>'
        +'<option value="tod">每日时段（tod）</option>'
        +'<option value="date">指定日期（date）</option>'
        +'<option value="date_range">日期区间（date_range）</option>'
        +'</select><span class="excl-fields"></span>';
    }
    var del=' onclick="exclDel(this)"';
    return '<div class="excl-node" data-kind="'+kind+'"'
      +(type?' data-type="'+type+'"':'')
      +' style="border:1px solid #e2e8f0;border-radius:8px;padding:8px 10px;'
      +'margin:6px 0;background:#fff"><div class="rule-row" style="display:flex;gap:8px;'
      +'align-items:center;flex-wrap:wrap;margin-bottom:0">'+head
      +'<button type="button" class="btn btn-outline btn-sm"'+del+'>删除</button></div>'
      +'<div class="excl-children"></div></div>';
  }

  function addChild(containerId,kind,json){
    var box=document.getElementById(containerId)||rulesBox();
    var isRoot=box===rulesBox();
    var type=isRoot||kind==="group"?null:(json?json.type:"dow");
    var div=el(nodeHtml(kind,type));
    if(kind==="leaf"){
      div.querySelector(".excl-type").value=type;
      div.querySelector(".excl-fields").innerHTML=
        leafFields(type,json);
    }else{
      var op=json&&json.op?json.op:(isRoot?"OR":"AND");
      if(isRoot)op="OR"; // 根固定 OR：多规则并行语义（规格 §4.5）
      div.querySelector(".excl-op").value=op;
      var kids=(json&&json.children)||[];
      for(var i=0;i<kids.length;i++)
        addChildInner(div.querySelector(".excl-children"),kids[i]);
    }
    box.appendChild(div);return div;
  }
  function addChildInner(container,json){
    var kind=json&&json.op?"group":"leaf";
    var div=el(nodeHtml(kind,kind==="leaf"?json.type:null));
    if(kind==="group"){
      div.querySelector(".excl-op").value=json.op;
      var kids=json.children||[];
      for(var i=0;i<kids.length;i++)
        addChildInner(div.querySelector(".excl-children"),kids[i]);
    }else{
      div.setAttribute("data-type",json.type);
      div.querySelector(".excl-type").value=json.type;
      div.querySelector(".excl-fields").innerHTML=leafFields(json.type,json);
    }
    container.appendChild(div);return div;
  }

  window.exclAddRule=function(){addChild("","leaf",{type:"dow"});};
  window.exclAddGroup=function(){addChild("","group",{op:"AND",children:[]});};
  window.exclAddChild=function(btn){
    addChildInner(btn.closest(".excl-node").querySelector(".excl-children"),
                  {type:"dow"});
  };
  window.exclAddSubgroup=function(btn){
    addChildInner(btn.closest(".excl-node").querySelector(".excl-children"),
                  {op:"AND",children:[]});
  };
  window.exclDel=function(btn){btn.closest(".excl-node").remove();};
  window.exclRebuild=function(sel){
    var node=sel.closest(".excl-node");
    node.setAttribute("data-type",sel.value);
    node.querySelector(".excl-fields").innerHTML=leafFields(sel.value,null);
  };

  function serializeNode(div){
    if(div.getAttribute("data-kind")==="group"){
      var op=div.querySelector(":scope > div > .excl-op").value,kids=[];
      div.querySelectorAll(":scope > .excl-children > .excl-node")
        .forEach(function(c){kids.push(serializeNode(c));});
      return {op:op,children:kids};
    }
    var type=div.getAttribute("data-type"),n={type:type};
    if(type==="dow"){var arr=[];
      div.querySelectorAll(".excl-dow:checked").forEach(function(c){arr.push(c.value);});
      n.in=arr;}
    else if(type==="tod"||type==="date_range"){
      n.from=div.querySelector(".excl-from").value;
      n.to=div.querySelector(".excl-to").value;}
    else{n.on=div.querySelector(".excl-on").value.split(",")
      .map(function(s){return s.trim();}).filter(Boolean);}
    return n;
  }
  function serializeAll(){
    var kids=[];
    rulesBox().querySelectorAll(":scope > .excl-node")
      .forEach(function(c){kids.push(serializeNode(c));});
    if(!kids.length)return "";
    return JSON.stringify({op:"OR",children:kids});
  }

  function showMsg(text){
    var m=document.getElementById("excl-msg");
    m.textContent=text;m.style.display=text?"block":"none";
  }

  window.exclToggleSource=function(){
    var src=sourceBox();
    if(src.style.display==="none"){
      try{src.value=serializeAll()||hiddenBox().value||"";}catch(e){}
      src.style.display="block";showMsg("");
    }else{
      var raw=src.value.trim();
      if(raw){
        try{
          var tree=JSON.parse(raw);
          if(!tree||typeof tree!=="object")throw new Error("根必须是对象");
          rulesBox().innerHTML="";
          var kids=tree.op==="OR"&&tree.children?tree.children:[tree];
          for(var i=0;i<kids.length;i++)addChildInner(rulesBox(),kids[i]);
        }catch(e){showMsg("JSON 无效："+e.message+"，已保留源码模式");return;}
      }
      src.style.display="none";showMsg("");
    }
  };

  function init(){
    var form=hiddenBox().closest("form");
    if(!form)return;
    form.addEventListener("submit",function(){
      if(sourceBox().style.display!=="none")
        hiddenBox().value=sourceBox().value.trim();
      else
        hiddenBox().value=serializeAll();
    });
    var raw=(hiddenBox().value||"").trim();
    if(!raw)return;
    try{
      var tree=JSON.parse(raw);
      var kids=tree.op==="OR"&&tree.children?tree.children:[tree];
      for(var i=0;i<kids.length;i++)addChildInner(rulesBox(),kids[i]);
    }catch(e){showMsg("既有排除规则不是合法 JSON，请点「源码」查看修正");}
  }
  if(document.readyState==="loading")
    document.addEventListener("DOMContentLoaded",init);
  else init();
})();
"""

