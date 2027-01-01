#!/usr/bin/env python3
"""前端冒煙測試：用真實的 data/db.js 把 index.html 的每一頁都渲染一遍，任何一頁丟例外就失敗。

index.html 是單檔、無 build 的前端，原本沒有任何自動檢查：語法錯誤或某一筆資料讓渲染丟例外，
要等讀者打開頁面才知道。這支測試在 node 裡用極簡的假 DOM 執行整份腳本，走真正的載入路徑
（script.onload → bootNetWeaver → route），逐一走訪：記錄簿、每個行為者、事件清單、每個事件、
敘事清單、每個敘事、來源、關聯全貌圖、關於，並實際觸發搜尋、篩選、頁內目錄、展開收合、角色篩選、
關聯全貌圖的選取與標示；另外用幾份壞資料驗證「開得起來」與「該講出來的錯誤有講」。

假 DOM 的紀律（否則檢查會變成永遠通過）：
  · getElementById 要的 id 必須真的出現在靜態 HTML 或目前渲染出的 HTML 裡，否則記為缺漏並失敗。
  · 載入器建立的 <script> 必須指向 data/db.js。
  · 每個清單頁都驗自己的標題，不只驗「沒有錯誤頁」。
  · 測試前提（資料裡要有某種樣本）不成立時明確失敗，不靜默跳過。
  · 同一份 HTML 查到的是同一批假元素（狀態與監聽器會留著），元素內的 querySelector 真的去比對該節的 HTML；
    只驗「沒出錯」或「呼叫過」會放過被停用、選錯元素、算出常數的功能，所以互動一律驗結果。
  · 假元素預設都回報同一個方框；要驗「線接在哪個名稱標籤上」時用 opts.rectOf 給每個元素各自的位置。

它驗的是「不丟例外、該出現的內容有出現、互動結果合理」，不驗版面。
用法：python3 pipeline/test_frontend_smoke.py（exit 0＝過）
"""
import json, pathlib, shutil, subprocess, tempfile

root = pathlib.Path(__file__).resolve().parent.parent

NODE = r"""
const fs = require("fs"), vm = require("vm");
const [htmlPath, dbPath] = process.argv.slice(2);
const html = fs.readFileSync(htmlPath, "utf8");
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).sort((a, b) => b.length - a.length)[0];
const staticIds = new Set([...html.replace(/<script>[\s\S]*?<\/script>/g, "").matchAll(/\bid="([^"]+)"/g)].map(m => m[1]));
const dbText = fs.readFileSync(dbPath, "utf8");

const fails = []; let checks = 0;
const ok = (cond, msg) => { checks++; if (!cond) fails.push(msg); };
const esc = s => String(s == null ? "" : s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// ---- 極簡假 DOM ----
function makeCtx(opts = {}) {
  const els = {}, handlers = {}, missing = new Set(), rafQ = [], queried = {}, appended = [], nsEls = [], ros = [], mqs = [];
  const stats = { focus: 0, scroll: 0, transform: 0, tvals: new Set(), scrolled: [], behaviors: [], blocks: [], focused: [], back: 0, cardFocus: null, lastFocus: null, focusOpts: null };   // 實際發生的動作——只驗「沒出錯」會放過被停用的功能
  const selCache = {};
  let lastScript = null;
  function makeEl() {
    const cls = new Set();                              // 真的會記住 class：選取、展開這類狀態才驗得到
    return { innerHTML: "", textContent: "", value: "", checked: false, open: false, src: "", dataset: {}, style: {}, _l: {}, _attrs: {}, _cls: cls, firstChild: null, isConnected: true,
      classList: { add(c) { cls.add(c); }, remove(c) { cls.delete(c); }, contains(c) { return cls.has(c); },
        toggle(c, on) { const want = on === undefined ? !cls.has(c) : !!on; if (want) cls.add(c); else cls.delete(c); return want; } },
      addEventListener(t, fn) { (this._l[t] = this._l[t] || []).push(fn); }, removeEventListener() {},
      setAttribute(k, v) { this._attrs[k] = String(v); if (k === "transform") { stats.transform++; stats.tvals.add(String(v)); } },
      getAttribute(k) { return k in this._attrs ? this._attrs[k] : null; },
      appendChild(c) { return c; }, removeChild() {},
      // 由 getElementById 取得的元素：在目前頁面的 HTML 裡找「這個 id 起、到下一節為止」有沒有該標籤，沒有就回 null
      querySelector(sel) {
        if (!this._id || !/^[a-z][a-z0-9]*$/.test(sel)) return makeEl();
        const m = els.app ? els.app.innerHTML : "", i = m.indexOf('id="' + this._id + '"');
        if (i < 0) return null;
        const j = m.indexOf('<div class="section"', i + 1);
        const tag = m.slice(i, j < 0 ? m.length : j).match(new RegExp("<" + sel + "(\\s[^>]*)?>"));
        if (!tag) return null;
        const e = makeEl(), attrs = tag[1] || "", secId = this._id;
        e.focus = () => { if (/\btabindex=/.test(attrs)) { stats.focus++; stats.focused.push(secId); } };   // 標題沒有 tabindex 時，瀏覽器的 focus() 不會有作用
        return e;
      },
      querySelectorAll(sel) { return bySelector(this.innerHTML, sel); },
      // 不能聚焦的元素，瀏覽器的 focus() 不會有作用：有 id 的元素必須在目前的 HTML 裡是原生可聚焦的標籤，或帶 tabindex
      focus(o) { if (this._id) { const m = (els.app ? els.app.innerHTML : "").match(new RegExp("<([a-z0-9]+)\\b[^>]*\\bid=\"" + this._id + "\"[^>]*>"));
          if (!m || !(/^(button|a|input|select|textarea|summary)$/.test(m[1]) || /\btabindex=/.test(m[0]))) return; }
        stats.focus++; stats.lastFocus = this._id || this.dataset.ent || this.dataset.ev || null; stats.focusOpts = o || null; if (this.dataset.card) stats.cardFocus = this.dataset.card; },
      contains(x) { return !!x && x._inside === this._id; },      // 測試用 { _inside: "<id>" } 表示「焦點在這個容器裡的某個元素上」
      scrollIntoView(o) { stats.scroll++; stats.scrolled.push(this._id || this.dataset.ent || null); stats.behaviors.push(o && o.behavior); stats.blocks.push(o && o.block); },
      getBoundingClientRect() { return (opts.rectOf && opts.rectOf(this)) || Object.assign({ left: 0, top: 0, width: 900, height: 600 }, opts.rect || {}); },
      setPointerCapture() {} };
  }
  // 只支援前端實際用到的幾個選擇器：從 HTML 字串數出元素，回傳可掛監聽器的假元素
  function bySelector(markup, sel) {
    const c = selCache[sel];
    if (c && c.markup === markup) { queried[sel] = c.list; return c.list; }   // 同一份 HTML → 同一批元素（像真的 DOM）
    const mk = (re, key) => [...markup.matchAll(re)].map(m => { const e = makeEl(); if (key) e.dataset[key] = m[1]; return e; });
    const list = sel === "[data-goto]" ? mk(/data-goto="([^"]+)"/g, "goto")
      : sel === "[data-src-all]" ? mk(/data-src-all="([^"]+)"/g, "srcAll")
      : sel === "details.src-block" ? [...markup.matchAll(/<details class="src-block"([^>]*)>/g)].map(m => { const e = makeEl(); e.open = /\bopen\b/.test(m[1]); return e; })
      : sel === "#f-role button" ? mk(/data-role="([^"]+)"/g, "role")
      : sel === ".nm-grp h2 > span" ? mk(/<h2><span class="t">([^<]*)<\/span>/g, "hd")
      : sel === "button.nm-pill" ? mk(/<button type="button" class="nm-pill[^"]*" data-ent="([^"]+)"/g, "ent")
      : sel === "button.nm-ev" ? mk(/<button type="button" class="nm-ev[^"]*" data-ev="([^"]+)"/g, "ev")
      : sel === "a.card" ? mk(/<a class="card [^"]*" href="#\/entity\/([^"]+)"/g, "card") : [];
    selCache[sel] = { markup, list }; queried[sel] = list;
    return list;
  }
  const ctx = {
    console: { log() {}, warn() {}, error() {} }, setTimeout, clearTimeout,
    location: { hash: "", reload() {} },
    requestAnimationFrame(cb) { rafQ.push(cb); return rafQ.length; },
    ResizeObserver: function (cb) { const o = { cb, targets: [] }; ros.push(o);
      this.observe = function (el) { o.targets.push(el); }; this.disconnect = function () { o.targets.length = 0; }; },
    document: {
      title: "", activeElement: null, head: Object.assign(makeEl(), { appendChild(c) { appended.push(c); return c; } }),
      getElementById(id) {
        if (!staticIds.has(id) && !Object.values(els).some(e => e.innerHTML.includes('id="' + id + '"'))) missing.add(id);
        return els[id] || (els[id] = Object.assign(makeEl(), { _id: id,        // <details open> 的展開狀態照目前的 HTML
          open: new RegExp('<details\\b[^>]*\\bid="' + id + '"[^>]*\\sopen\\b').test(els.app ? els.app.innerHTML : "") }));
      },
      querySelector() { return makeEl(); },
      querySelectorAll(sel) { return bySelector(els.app ? els.app.innerHTML : "", sel); },
      createElement(tag) { const e = makeEl(); if (tag === "script") lastScript = e; return e; },
      createElementNS(ns, tag) { const e = makeEl(); e._tag = tag; nsEls.push(e); return e; },
    },
    scrollTo() {}, addEventListener(t, fn) { handlers[t] = fn; },
    history: { length: 2, back() { stats.back++; } },
    // opts.narrow＝手機寬度；opts.reduced＝系統設定「減少動態效果」；opts.hover＝有滑鼠（可以滑過）
    // 媒體查詢會記住誰在監聽：X.media(on) 模擬視窗變窄或變寬（手機轉向、拉動視窗）
    matchMedia(q) { const m = { get matches() { return (!!opts.narrow && /max-width/.test(q)) || (!!opts.reduced && /reduced-motion/.test(q)) || (!!opts.hover && /hover: hover/.test(q)); },
      addEventListener(t, fn) { if (t === "change") mqs.push({ q, fn, m }); } }; return m; },
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  if (!opts.skipDb) vm.runInContext(dbText, ctx);
  if (opts.mutate) opts.mutate(ctx.NETWEAVER_DB);
  vm.runInContext(script, ctx);                     // 定義 bootNetWeaver 並執行載入器
  const app = els.app;
  return { ctx, els, app, handlers, missing, queried, stats, DB: ctx.NETWEAVER_DB,
    script: () => lastScript,
    loaded: () => appended.includes(lastScript),          // script 有沒有真的被掛上文件（沒掛上瀏覽器就不會載入）
    boot() { if (appended.includes(lastScript)) lastScript.onload(); },
    // 視窗大小或字級改變：每個「真的有在觀察某個元素」的 ResizeObserver 都會被通知——包含已離開的那幾頁註冊的
    // （真實瀏覽器在元素離開文件時也會再通知一次），所以頁面程式得自己判斷那張圖還在不在
    // 給了元素＝「那個元素的大小變了」，只通知觀察它的；不給＝全部通知
    resize(el) { ros.slice().forEach(o => { if (el ? o.targets.includes(el) : o.targets.length) o.cb(); }); },
    // 換頁＝整頁重繪：頁內元素是全新的；舊的元素（連同它們的狀態與監聽器）已不在文件裡（#app 與靜態元素除外）
    go(hash) { nsEls.length = 0;
      for (const id in els) if (!staticIds.has(id)) { els[id].isConnected = false; delete els[id]; }
      for (const k in selCache) { selCache[k].list.forEach(e => { e.isConnected = false; }); delete selCache[k]; }
      ctx.location.hash = hash; handlers.hashchange(); },
    media(on) { opts.narrow = !!on; mqs.slice().forEach(x => { if (/max-width/.test(x.q)) x.fn({ matches: x.m.matches }); }); },
    ns: () => nsEls.slice(), pending: () => rafQ.length,
    isErr: () => app.innerHTML.includes('role="alert"'),
    last(id, t) { return els[id]._l[t][els[id]._l[t].length - 1]; },
    flush(n) { for (let k = 0; k < n; k++) rafQ.splice(0).forEach(cb => cb()); } };
}

// ================= A. 正式資料：逐頁走訪 =================
const P = makeCtx(), { els, app, DB } = P;
ok(app.innerHTML.includes("載入資料中"), "載入器應先放上「載入資料中…」");
ok(P.script() && /^data\/db\.js\?t=\d+$/.test(P.script().src), "載入器建立的 script 應指向 data/db.js?t=<時間戳>，實際：" + (P.script() && P.script().src));
ok(P.loaded(), "載入器必須把 script 掛到 document.head，否則瀏覽器不會載入資料");
if (!P.loaded()) { console.log(JSON.stringify({ checks, fails, nFails: fails.length, pages: 0 })); process.exit(0); }   // 沒載入就無從測下去
P.boot();
ok(!P.isErr() && app.innerHTML.includes("行為者記錄簿"), "開機後應顯示記錄簿");
ok(typeof P.handlers.hashchange === "function", "應註冊 hashchange");

const count = (s, re) => (s.match(re) || []).length;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const SRCS = Object.create(null); DB.sources.forEach(s => { SRCS[s.id] = s; });
const httpUrl = u => /^https?:\/\//i.test(String(u || "").trim());
// 宣稱文字裡的換行怎麼呈現，要看來源：PDF 按版面硬換行（句子被切開）→ 兩個中日韓字元之間直接接起來；
// 網頁的換行是區塊／表格欄位的界線 → 折成一個空格。兩種樣本資料裡都要有，否則這組檢查等於沒驗。
const CJK_NL = /([\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef])\s*\n\s*(?=[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef])/g;
const isPdfSrc = id => /\.pdf(?:[?#]|$)/i.test(String((SRCS[id] || {}).url || ""));
const nlJoined = t => t.replace(CJK_NL, "$1"), nlSpaced = t => t.replace(/\s*\n\s*/g, " ");
const nlClaims = DB.entities.flatMap(e => (e.claims || []).filter(c => /\n/.test(c.text || "")));
ok(nlClaims.some(c => isPdfSrc(c.source_id) && nlJoined(c.text) !== c.text) && nlClaims.some(c => !isPdfSrc(c.source_id) && nlJoined(c.text) !== nlSpaced(c.text)),
   "測試前提不成立：資料裡要同時有「PDF 來源、中文跨行」與「網頁來源、含換行」的宣稱");
// 期望值一律由資料推得：頁面該列出的連結，一個都不能少
for (const e of DB.entities) { P.go("#/entity/" + e.id); const h = app.innerHTML;
  ok(!P.isErr() && h.includes("<h1>" + esc(e.name_zh) + "</h1>"), "行為者頁出錯或標題不對：" + e.id);
  ok(P.ctx.document.title.startsWith(e.name_zh + "｜"), "行為者頁分頁標題不對：" + e.id);
  ok((e.event_ids || []).every(id => h.includes('href="#/event/' + id + '"')), "行為者頁應列出它的每個事件：" + e.id);
  ok((e.related || []).every(r => h.includes('href="#/entity/' + r.target_id + '"')), "行為者頁應列出每個關聯實體：" + e.id);
  ok(count(h, /<div class="claim k-/g) === (e.claims || []).length, "行為者頁的宣稱數應等於資料（" + (e.claims || []).length + "）：" + e.id);
  for (const c of (e.claims || []).filter(c => /\n/.test(c.text || ""))) {
    const pdf = isPdfSrc(c.source_id), want = esc(pdf ? nlJoined(c.text) : nlSpaced(c.text)), bad = esc(pdf ? nlSpaced(c.text) : nlJoined(c.text));
    ok(h.includes("</span>" + want + "</div>"), "宣稱卡的換行呈現不對（" + (pdf ? "PDF 來源應把中文跨行接起來" : "網頁來源應把換行折成空格") + "）：" + e.id + "｜" + c.source_id);
    if (want !== bad) ok(!h.includes(bad), "頁面上不該出現另一種換行呈現（宣稱卡與引文共現都照來源決定）：" + e.id + "｜" + c.source_id);
  }
  if (!(e.claims || []).length) ok(count(h, /class="src-chip"/g) === (e.source_ids || []).length, "沒有宣稱的行為者頁應以來源標籤列出每份來源：" + e.id);
  const secs = [...h.matchAll(/class="section" id="(sec-[a-z]+)"/g)].map(m => m[1]), toc = [...h.matchAll(/data-goto="([^"]+)"/g)].map(m => m[1]);
  ok(same(secs, toc), "頁內目錄的項目應與頁面上的各節一一對應：" + e.id + "｜節 " + secs + "｜目錄 " + toc);
  ok(h.includes('id="sec-rel"') === h.includes('href="#/network?focus=' + encodeURIComponent(e.id) + '"'), "有關聯實體的行為者頁應連到關聯圖並選取它：" + e.id);
  ok(/<div class="file-meta">行為者檔案 · [^<]+<\/div>/.test(h) && !h.includes("來源地") && !h.includes("待審"), "行為者頁不應出現內部用語（檔案代號、來源地、待審）：" + e.id); }
ok(DB.entities.some(e => e.sensitivity === "domestic-named") && DB.entities.some(e => (e.related || []).length), "測試前提不成立：資料裡要有在地具名與有關聯的行為者");
{ const dn = DB.entities.find(e => e.sensitivity === "domestic-named"); P.go("#/entity/" + dn.id);
  ok(app.innerHTML.includes(">在地具名</span>") && app.innerHTML.includes("所在地："), "在地具名的行為者頁應標「在地具名」，並以「所在地」稱呼國別"); }
for (const ev of DB.events) { P.go("#/event/" + ev.id); const h = app.innerHTML;
  ok(!P.isErr() && h.includes("<h1>" + esc(ev.name_zh) + "</h1>"), "事件頁出錯或標題不對：" + ev.id);
  ok((ev.participant_ids || []).every(id => h.includes('href="#/entity/' + id + '"')), "事件頁應列出每個參與行為者：" + ev.id);
  ok((ev.narratives || []).every(id => h.includes('href="#/narrative/' + id + '"')), "事件頁應連到每個涉及的敘事：" + ev.id);
  ok((ev.source_ids || []).every(id => SRCS[id] && (!httpUrl(SRCS[id].url) || h.includes('href="' + esc(SRCS[id].url.trim()) + '"'))), "事件頁應連到每份來源：" + ev.id);
  ok(count(h, /class="src-chip"/g) === (ev.source_ids || []).length, "事件頁「本檔依據」的來源標籤數應等於資料（" + (ev.source_ids || []).length + "）：" + ev.id); }
for (const n of DB.narratives) { P.go("#/narrative/" + n.id); const h = app.innerHTML;
  ok(!P.isErr() && h.includes("<h1>" + esc(n.name_zh) + "</h1>"), "敘事頁出錯或標題不對：" + n.id);
  const tagged = DB.events.filter(ev => (ev.narratives || []).includes(n.id)), kids = DB.narratives.filter(k => k.parent === n.id);
  ok(tagged.every(ev => h.includes('href="#/event/' + ev.id + '"')) && h.includes("標記了這個敘事的事件 (" + tagged.length + ")"),
     "敘事頁應列出標記了它的每個事件（" + tagged.length + "）：" + n.id);
  ok(kids.every(k => h.includes('href="#/narrative/' + k.id + '"')) && (!n.parent || h.includes('href="#/narrative/' + n.parent + '"')),
     "敘事頁應連到上層與每個子分類：" + n.id);
  ok(count(h, /class="src-chip"/g) === (n.source_ids || []).length, "敘事頁「本檔依據」的來源標籤數應等於資料（" + (n.source_ids || []).length + "）：" + n.id); }
ok(DB.narratives.some(n => DB.events.some(ev => (ev.narratives || []).includes(n.id))) && DB.narratives.some(n => n.parent),
   "測試前提不成立：資料裡要有被事件標記的敘事與有上層的敘事");

P.go("#/gallery");
ok(!P.isErr() && app.innerHTML.includes("<h1>行為者記錄簿"), "記錄簿出錯或缺標題");
ok(count(els.grid.innerHTML, /class="card /g) === DB.entities.length, "記錄簿卡片數應等於行為者數");
const cardOf = Object.create(null);
els.grid.innerHTML.split('<a class="card ').slice(1).forEach(seg => { const m = seg.match(/href="#\/entity\/([^"]+)"/); if (m) cardOf[m[1]] = seg; });
ok(DB.entities.every(e => { const seg = cardOf[e.id] || "", ev = (e.event_ids || []).length, cl = (e.claims || []).length;
     return seg.includes(">" + esc(e.name_zh) + "<") && (ev ? seg.includes("⊙ " + ev + " 事件<") : !/⊙ \d+ 事件/.test(seg))
       && (cl ? seg.includes("❝ " + cl + " 條宣稱<") : seg.includes(">" + (e.source_ids || []).length + " 份來源<")); }),
   "每張卡片應顯示名稱；有事件才顯示事件數（不寫「0 事件」）；有宣稱顯示宣稱數，否則顯示來源數");
ok(DB.entities.some(e => !(e.event_ids || []).length) && DB.entities.some(e => !(e.claims || []).length) && DB.entities.some(e => (e.event_ids || []).length > 1),
   "測試前提不成立：資料裡要有沒有事件、沒有宣稱、與多個事件的行為者");
ok(els["g-more"].innerHTML === "", "桌面應一次顯示全部卡片，不分批（瀏覽器的頁內搜尋才找得到每一張）");
{ const order = () => [...els.grid.innerHTML.matchAll(/<a class="card [^"]*" href="#\/entity\/([^"]+)"/g)].map(m => m[1]);
  const stable = f => DB.entities.map((e, i) => [e, i]).sort((a, b) => f(a[0], b[0]) || a[1] - b[1]).map(x => x[0].id);
  ok(same(order(), DB.entities.map(e => e.id)), "記錄簿預設應為登錄順序");
  P.last("f-sort", "change")({ target: { value: "events" } });
  ok(same(order(), stable((a, b) => b.event_ids.length - a.event_ids.length)), "排序「事件多→少」的順序不對");
  ok(els["f-more-n"].textContent === "（已套用 1）", "「更多篩選」應標出目前套用了幾項（收合時也看得出有篩選在作用），實際：" + els["f-more-n"].textContent);
  P.last("f-sort", "change")({ target: { value: "claims" } });
  ok(same(order(), stable((a, b) => b.claims.length - a.claims.length)), "排序「宣稱多→少」的順序不對");
  P.last("f-sort", "change")({ target: { value: "recent" } });
  ok(same(order(), DB.entities.map(e => e.id).reverse()), "排序「最近登錄在前」的順序不對");
  P.last("f-sort", "change")({ target: { value: "default" } });
  ok(same(order(), DB.entities.map(e => e.id)) && els["f-more-n"].textContent === "", "回到登錄順序後應恢復原狀");
  P.last("f-more", "click")();                       // 假元素在程式第一次取用時才建立，所以先按再讀
  const box = els["g-filters"], btn = els["f-more"];
  ok(!!box && box.classList.contains("open") && btn.getAttribute("aria-expanded") === "true", "按「更多篩選」應展開進階篩選");
  P.last("f-more", "click")(); ok(!!box && !box.classList.contains("open") && btn.getAttribute("aria-expanded") === "false", "再按一次「更多篩選」應收合"); }
ok(!els.grid.innerHTML.includes("宣稱中提到"), "沒有搜尋時卡片不應出現命中片段");
P.go("#/events");
ok(!P.isErr() && app.innerHTML.includes("<h1>事件與行動"), "事件清單出錯或缺標題");
ok(count(els["ev-list"].innerHTML, /class="link-row"/g) === DB.events.length, "事件清單列數應等於事件數");
P.go("#/narratives");
ok(!P.isErr() && app.innerHTML.includes("<h1>敘事"), "敘事清單出錯或缺標題");
ok(count(app.innerHTML, /href="#\/narrative\//g) === DB.narratives.length, "敘事清單應列出每個敘事恰一次");
P.go("#/sources");
ok(!P.isErr() && app.innerHTML.includes("<h1>來源"), "來源清單出錯或缺標題");
ok(count(els["src-list"].innerHTML, /<details class="src-block"/g) === DB.sources.length, "來源清單列數應等於來源數");
const byDate = list => list.slice().sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")));
const srcBlocks = () => els["src-list"].innerHTML.split('<details class="src-block">').slice(1);
const cites = s => ({ ents: DB.entities.filter(e => (e.source_ids || []).includes(s.id) || (e.claims || []).some(c => c.source_id === s.id)),
  evs: DB.events.filter(ev => (ev.source_ids || []).includes(s.id)), narrs: DB.narratives.filter(n => (n.source_ids || []).includes(s.id)),
  claims: DB.entities.reduce((k, e) => k + (e.claims || []).filter(c => c.source_id === s.id).length, 0) });
{ const want = byDate(DB.sources), got = srcBlocks();
  ok(got.length === want.length && want.every((s, i) => got[i].includes(">" + esc(s.title) + "<")), "來源清單應依日期新→舊列出每份來源");
  ok(want.every((s, i) => { const c = cites(s), b = got[i] || "";
    return c.ents.every(e => b.includes('href="#/entity/' + e.id + '"')) && c.evs.every(ev => b.includes('href="#/event/' + ev.id + '"'))
      && c.narrs.every(n => b.includes('href="#/narrative/' + n.id + '"')) && b.includes(c.claims ? ">" + c.claims + " 條宣稱<" : "無逐字宣稱")
      && (!httpUrl(s.url) || b.includes('href="' + esc(s.url.trim()) + '"')); }), "每份來源應列出引用它的行為者、事件、敘事、宣稱數與原始連結");
  ok(want.some(s => cites(s).evs.length) && want.some(s => cites(s).narrs.length) && want.some(s => cites(s).claims),
     "測試前提不成立：資料裡要有被事件、敘事、宣稱引用的來源"); }
const selOpts = id => { const m = app.innerHTML.match(new RegExp('<select id="' + id + '"[^>]*>([\\s\\S]*?)</select>')); return m ? [...m[1].matchAll(/<option value="([^"]*)"/g)].map(x => x[1]) : null; };
const srcYears = [...new Set(DB.sources.map(s => String(s.date || "").slice(0, 4)).filter(y => /^\d{4}$/.test(y)))].sort().reverse();
ok(same(selOpts("src-year"), ["all", ...srcYears]), "來源年份選單應列出每個有來源的年份，實際：" + selOpts("src-year"));
ok(same((selOpts("src-type") || []).slice().sort(), ["all", ...new Set(DB.sources.map(s => s.type))].sort()), "來源類型選單應列出每種類型");
{ const y = srcYears[1], tp = DB.sources[0].type, word = "graphika";
  const nRows = () => count(els["src-list"].innerHTML, /<details class="src-block"/g);
  P.last("src-year", "change")({ target: { value: y } });
  ok(nRows() === DB.sources.filter(s => String(s.date || "").startsWith(y)).length && els["src-count"].textContent === nRows() + " / " + DB.sources.length, "來源年份篩選（" + y + "）的列數不對");
  P.last("src-year", "change")({ target: { value: "all" } });
  P.last("src-type", "change")({ target: { value: tp } });
  ok(nRows() === DB.sources.filter(s => s.type === tp).length, "來源類型篩選（" + tp + "）的列數不對");
  P.last("src-type", "change")({ target: { value: "all" } });
  const hits = DB.sources.filter(s => (s.title + " " + s.org).toLowerCase().includes(word));
  ok(hits.length > 0 && hits.length < DB.sources.length, "測試前提不成立：要有一部分來源的標題或機構含 " + word);
  P.last("src-q", "input")({ target: { value: word } });
  ok(nRows() === hits.length && hits.every(s => els["src-list"].innerHTML.includes(">" + esc(s.title) + "<")), "來源搜尋（" + word + "）應列出標題或機構符合的每份來源");
  P.last("src-q", "input")({ target: { value: "" } });
  ok(nRows() === DB.sources.length, "清空來源搜尋後應回到全部"); }
P.go("#/network");
ok(!P.isErr() && app.innerHTML.includes("<h1>關聯全貌圖"), "關聯全貌圖出錯或缺標題");
ok(P.ctx.document.title.startsWith("關聯全貌圖｜"), "關聯全貌圖的分頁標題不對：" + P.ctx.document.title);
// ---- 關聯全貌圖：期望值由資料推得（與前端各算各的） ----
const ENT = Object.create(null); DB.entities.forEach(e => { ENT[e.id] = e; });
const RELS = []; DB.entities.forEach(e => e.related.forEach(r => { if (ENT[r.target_id] && r.target_id !== e.id) RELS.push({ from: e.id, to: r.target_id, rel: r.relation, note: r.note || "" }); }));
const pk = (a, b) => (a < b ? a + "|" + b : b + "|" + a);
const PAIRS = new Map(); RELS.forEach(r => { const k = pk(r.from, r.to); if (!PAIRS.has(k)) PAIRS.set(k, []); PAIRS.get(k).push(r); });
const nbOf = id => new Set(RELS.filter(r => r.from === id || r.to === id).map(r => (r.from === id ? r.to : r.from)));
const partsOf = ev => [...new Set((ev.participant_ids || []).filter(id => ENT[id]))];
const EVS = DB.events.slice().sort((a, b) => (String(a.date) < String(b.date) ? -1 : String(a.date) > String(b.date) ? 1 : 0));
const evsOf = id => EVS.filter(ev => partsOf(ev).includes(id));
const famOf = recs => (recs.some(r => r.rel === "attributed-to") ? "attr" : recs.some(r => ["runs", "operated-by", "subsidiary-of"].includes(r.rel)) ? "op"
  : recs.some(r => r.rel === "supplies-tech-to") ? "tech" : "link");
const FAM_LABEL = { attr: "歸因", op: "操作／隸屬", tech: "技術供應", link: "關聯" };
const rl = t => '<span class="nm-rl">' + t + "</span>";
const SENT = { "operated-by": (a, b) => a + rl("受") + b + rl("操作"), "runs": (a, b) => a + rl("操作") + b, "supplies-tech-to": (a, b) => a + rl("供應技術給") + b,
  "affiliated-with": (a, b) => a + rl("關聯於") + b, "subsidiary-of": (a, b) => a + rl("隸屬於") + b, "linked-to": (a, b) => a + rl("連結至") + b,
  "attributed-to": (a, b) => a + rl("歸因於") + b + rl("（人工核可）") };
const hitOn = (X, id, css, data) => X.last(id, "click")({ target: { closest: s => (s === css ? { dataset: data || {} } : null) } });
const PICK = "[data-ent],[data-ev]";
const pillsOf = X => X.queried["button.nm-pill"] || [], marksOf = X => X.queried["button.nm-ev"] || [];
const having = (list, key, cls) => list.filter(el => el.classList.contains(cls)).map(el => el.dataset[key]).sort();
const edgesOf = X => [...X.els["nm-edges"].innerHTML.matchAll(/<g class="nm-eg f-([a-z]+)( is-on)?" data-a="([^"]+)" data-b="([^"]+)"><path d="M([-\d.]+),([-\d.]+) C([-\d.]+),([-\d.]+) ([-\d.]+),([-\d.]+) ([-\d.]+),([-\d.]+)"\/>/g)]
  .map(m => ({ fam: m[1], on: !!m[2], a: m[3], b: m[4], x1: +m[5], y1: +m[6], c1: [+m[7], +m[8]], c2: [+m[9], +m[10]], x2: +m[11], y2: +m[12] }));
// 讀者實際看到的標籤文字（與前端各寫各的：前端把標題、動詞、角色標錯時要抓得到）
const CATL = { "state-organ": "國家機關", "tech-vendor": "技術供應商", "pr-firm": "公關公司", "content-farm": "內容農場", "cib-network": "協同造假網絡", "state-media": "官方媒體", "domestic-amplifier": "在地放大者", "commentator": "評論者" };
const RELL = { "operated-by": "受其操作", "runs": "操作", "supplies-tech-to": "供應技術給", "affiliated-with": "關聯於", "subsidiary-of": "隸屬於", "linked-to": "連結至", "attributed-to": "歸因於（人工核可）" };
const ROLEL = { attacker: "攻擊者", collaborator: "協力者", amplifier: "放大者" };
const EVTL = { "election-op": "選舉作戰", "narrative-campaign": "敘事戰役", "platform-takedown": "平台下架", "exercise-linked": "軍演伴隨", "exposure": "揭露", "incident": "事件" };
const sortedIds = list => list.map(x => (typeof x === "string" ? x : x.id)).sort();
{ const h = app.innerHTML, map = els["nm-map"], tl = els["nm-tl"], panel = els["nm-panel"];
  ok(RELS.every(r => SENT[r.rel]), "測試前提不成立：資料裡出現了測試不認得的關係種類：" + [...new Set(RELS.map(r => r.rel).filter(x => !SENT[x]))]);
  // ① 名冊裡每個行為者都在圖上恰一次，並排在自己的類別區塊；沒有關係的照樣在圖上，只是標成 iso
  const segs = h.split('<button type="button" class="nm-pill').slice(1).map(s => s.slice(0, s.indexOf("</button>")));
  const segOf = Object.create(null); segs.forEach(s => { const m = s.match(/^( iso)?" data-ent="([^"]+)"/); if (m) segOf[m[2]] = { iso: !!m[1], html: s }; });
  ok(segs.length === DB.entities.length && DB.entities.every(e => segOf[e.id]), "圖上應有名冊裡的每一個行為者，各一次（" + segs.length + "／" + DB.entities.length + "）");
  ok(DB.entities.every(e => { const s = segOf[e.id], n = evsOf(e.id).length; return s && s.iso === !nbOf(e.id).size && s.html.includes(">" + esc(e.name_zh) + "</span>")
       && s.html.includes('class="nm-rm ' + e.role + '"') && (n ? s.html.includes('<span class="nm-n" aria-label="' + n + ' 個事件">' + n + "</span>") : !s.html.includes('class="nm-n"')); }),
     "每個名稱標籤應有名稱與角色記號；沒有登錄關係的標成 iso；有現身事件才顯示事件數");
  const secs = h.split('<details class="nm-grp').slice(1).map(s => s.slice(0, s.indexOf("</details>")));
  const cats = [...new Set(DB.entities.map(e => e.category))];
  ok(secs.length === cats.length && secs.every(s => { const ids = [...s.matchAll(/class="nm-pill[^"]*" data-ent="([^"]+)"/g)].map(m => m[1]);
       const cs = new Set(ids.map(id => ENT[id].category)), linked = ids.filter(id => nbOf(id).size).length;
       const lab = CATL[[...cs][0]];
       return cs.size === 1 && !!lab && s.includes(' id="nm-g-' + [...cs][0] + '"') && s.includes('<h2><span class="t">' + lab + "</span>")
         && ids.length === DB.entities.filter(e => e.category === [...cs][0]).length && s.includes(">" + ids.length + " 個｜" + linked + " 個有登錄關係<"); }),
     "每個類別一個區塊：標題是該類別的名稱、只放該類別的行為者、一個不少，並寫出總數與有登錄關係的數量");
  ok(secs.every(x => /^[^>]*\sopen>/.test(x) && x.includes('<summary class="nm-gh" tabindex="-1">')), "寬螢幕時每個類別都應展開，類別標題不佔鍵盤的停留點");
  const nLinked = DB.entities.filter(e => nbOf(e.id).size).length, nEvOnly = DB.entities.filter(e => !nbOf(e.id).size && evsOf(e.id).length).length;
  const nNone = DB.entities.filter(e => !nbOf(e.id).size && !evsOf(e.id).length).length;        // 直接數，不拿前兩個數去減
  ok(h.includes("虛線＝沒有名冊內的行為者") && !h.includes("來源未指認</div>") && !h.includes("只有來源宣稱") && DB.entities.some(e => !nbOf(e.id).size && !evsOf(e.id).length && !(e.claims || []).length),
     "統計與圖例的說法要與實際算的東西一致：虛線格＝沒有名冊內的行為者（不一定是來源未指認）；「兩者皆無」的行為者不一定有宣稱");
  ok(h.includes("<b>" + DB.entities.length + "</b><span>個行為者</span>") && h.includes("<b>" + nLinked + "</b><span>個有登錄關係（共 " + PAIRS.size + " 對）</span>")
     && h.includes("<b>" + nEvOnly + "</b><span>個沒有關係線、但現身於事件</span>") && h.includes("<b>" + nNone + "</b><span>個沒有登錄關係、也不在事件裡</span>")
     && h.includes("<b>" + DB.events.length + "</b><span>個事件</span>"), "頁首的統計數字應等於資料");
  ok(nLinked > 10 && nLinked < DB.entities.length && nEvOnly > 0, "測試前提不成立：資料裡要同時有「有關係」「只現身於事件」「兩者皆無」的行為者");
  // ② 時間軸：每個事件一格、依日期由舊到新；格內數字＝被記錄的行為者數，沒有的是虛線格；沒有事件的年份也要列出
  const mk = [...h.matchAll(/<button type="button" class="nm-ev( none)?" data-ev="([^"]+)" aria-pressed="false" title="([^"]*)" aria-label="([^"]*)">([^<]*)<\/button>/g)].map(m => ({ none: !!m[1], id: m[2], title: m[3], label: m[4], txt: m[5] }));
  ok(EVS.every(ev => /^(?:19|20)\d{2}/.test(String(ev.date))), "測試前提不成立：正式資料的事件日期都要以年份開頭（沒有年份的情形另由怪資料情境驗）");
  ok(mk.every((x, i) => { const ev = EVS[i], n = partsOf(ev).length; return x.label === esc(ev.name_zh) + "，" + esc(ev.date) + "，" + n + " 個被記錄的行為者" && x.title === esc(ev.name_zh) + "（" + esc(ev.date) + "）"; }),
     "時間軸每一格的報讀文字與提示應有事件名稱、日期與行為者數（格子上只有一個數字，看不出是哪個事件）");
  ok(same(mk.map(x => x.id), EVS.map(ev => ev.id)), "時間軸應依日期由舊到新列出每一個事件");
  ok(mk.every((x, i) => { const n = partsOf(EVS[i]).length; return x.none === !n && x.txt === (n ? String(n) : "·"); }), "時間軸格內數字應是該事件被記錄的行為者數；沒有的用虛線格");
  const yrs = EVS.map(ev => +String(ev.date).slice(0, 4)), wantY = []; for (let y = Math.min(...yrs); y <= Math.max(...yrs); y++) wantY.push(String(y));
  ok(same([...h.matchAll(/<span class="y">([^<]*)<\/span>/g)].map(m => m[1]), wantY) && wantY.some(y => !yrs.includes(+y)) === h.includes('<span class="gap">'),
     "時間軸應逐年列出（沒有事件的年份也在，看得出空檔），實際：" + [...h.matchAll(/<span class="y">([^<]*)<\/span>/g)].map(m => m[1]));
  ok(EVS.some(ev => !partsOf(ev).length) && EVS.some(ev => partsOf(ev).length > 5), "測試前提不成立：資料裡要有無參與者與多參與者的事件");
  ok(/<details class="nm-tl" id="nm-tl" open>/.test(h) && /<details class="nm-opts" id="nm-opts" open>/.test(h), "桌面寬度時，時間軸與圖例應直接展開");
  // ③ 線：同一對行為者不論登錄幾筆只畫一條，線型依其中最強的關係種類
  const eg = edgesOf(P);
  ok(eg.length === PAIRS.size && same(eg.map(e => pk(e.a, e.b)).sort(), [...PAIRS.keys()].sort()), "每一對有登錄關係的行為者應恰有一條線（" + eg.length + "／" + PAIRS.size + "）");
  ok(eg.every(e => e.fam === famOf(PAIRS.get(pk(e.a, e.b)))), "線型應依該對最強的關係種類（歸因＞操作／隸屬＞技術供應＞關聯）");
  ok(new Set(eg.map(e => e.fam)).size === 4 && [...PAIRS.values()].some(v => v.length > 2), "測試前提不成立：資料裡要有四種線型，且有一對登錄了多筆關係");
  ok(eg.every(e => !e.on) && !map.classList.contains("has-focus") && panel.innerHTML.includes("點一個行為者或事件") && panel.classList.contains("idle"), "還沒選取時不應有任何標示，右欄顯示提示");
  ok(same([...h.matchAll(/<div class="nl-row"><a href="#\/entity\/([^"]+)">([^<]*)<\/a>\s*<span class="rel-label">([^<]*)<\/span><a href="#\/entity\/([^"]+)">([^<]*)<\/a>/g)].map(m => [m[1], m[2], m[3], m[4], m[5]]),
          RELS.map(r => [r.from, esc(ENT[r.from].name_zh), RELL[r.rel] + " →", r.to, esc(ENT[r.to].name_zh)]))
     && h.includes("以清單檢視全部 " + RELS.length + " 條明確關係"), "圖下方的清單應列出每一條明確關係：誰、什麼關係（動詞）、對誰，都要與資料一致（鍵盤與螢幕閱讀器的替代途徑）");
  // 還沒選取時右欄的入口：關係最多的行為者（數字＝對象數，不是事件數）與行為者最多的事件
  const top = (list, f) => list.map((x, i) => [x, i]).sort((a, b) => f(b[0]) - f(a[0]) || a[1] - b[1]).map(x => x[0]);
  ok(same([...panel.innerHTML.matchAll(/<button type="button" class="nm-start" data-ent="([^"]+)">[\s\S]*?<span class="nm-nm">([^<]*)<\/span><span class="nm-n">([^<]*)<\/span>/g)].map(m => [m[1], m[2], m[3]]),
          top(DB.entities.filter(e => nbOf(e.id).size), e => nbOf(e.id).size).slice(0, 6).map(e => [e.id, esc(e.name_zh), nbOf(e.id).size + " 個對象"])),
     "右欄的「關係最多的行為者」應是對象數最多的六個，並寫明數字是對象數");
  ok(same([...panel.innerHTML.matchAll(/<li class="nm-evrow"><span class="nm-date">([^<]*)<\/span><button type="button" class="nm-lb" data-ev="([^"]+)">([^<]*)<\/button><span class="nm-note">(\d+) 個行為者<\/span>/g)].map(m => [m[1], m[2], m[3], +m[4]]),
          top(EVS.filter(ev => partsOf(ev).length), ev => partsOf(ev).length).slice(0, 4).map(ev => [esc(ev.date), ev.id, esc(ev.name_zh), partsOf(ev).length])),
     "右欄的「行為者最多的事件」應是參與者最多的四個，日期、名稱、人數都對");
  ok(/<svg class="nm-edges" id="nm-edges" aria-hidden="true">/.test(h) && /<aside class="nm-panel" id="nm-panel" role="status"/.test(h), "線是裝飾（關係另有文字清單），右欄的變動應會被報讀");
  // ④ 選取行為者：亮出每個鄰居、每條相連的線、它現身的每個事件；右欄逐筆列出關係（方向、登錄備註）與事件
  // 範例要同時滿足「某個對象登錄了三筆以上關係」：那是下面逐筆比對（備註不掛錯筆）真正要用到的情況
  const T = DB.entities.find(e => nbOf(e.id).size >= 3 && RELS.some(r => r.from === e.id && r.note) && RELS.some(r => r.to === e.id && r.note) && evsOf(e.id).length >= 2
    && [...PAIRS.entries()].some(([k, recs]) => k.split("|").includes(e.id) && recs.length >= 3));
  ok(!!T, "測試前提不成立：要有一個鄰居 ≥3、去向來向都有備註、事件 ≥2、且與某個對象登錄了三筆以上關係的行為者");
  const mine = RELS.filter(r => r.from === T.id || r.to === T.id), pills = pillsOf(P), marks = marksOf(P);
  const hash0 = P.ctx.location.hash;
  hitOn(P, "nm-map", PICK, { ent: T.id });
  ok(same(having(pills, "ent", "is-sel"), [T.id]) && map.classList.contains("has-focus") && pills.find(el => el.dataset.ent === T.id).getAttribute("aria-pressed") === "true"
     && pills.filter(el => el.getAttribute("aria-pressed") === "true").length === 1, "點一下名稱應選取它（恰一個，且標成已按下）");
  ok(same(having(pills, "ent", "is-on"), [...nbOf(T.id)].sort()), "選取時應亮出每個有登錄關係的對象，不多不少");
  ok(same(having(marks, "ev", "is-on"), sortedIds(evsOf(T.id))) && tl.classList.contains("has-focus"), "選取時時間軸應亮出它現身的每個事件");
  ok(same(edgesOf(P).filter(e => e.on).map(e => pk(e.a, e.b)).sort(), [...PAIRS.keys()].filter(k => k.split("|").includes(T.id)).sort()), "選取時應亮出每一條與它相連的線，不多不少");
  ok(panel.innerHTML.includes('href="#/entity/' + T.id + '"') && panel.innerHTML.includes("<b>" + esc(T.name_zh) + "</b>") && !panel.classList.contains("idle"), "選取後右欄應有名稱與檔案連結");
  // 逐個對象、逐筆比對：句子（主受詞方向）與它自己的備註必須在同一筆裡——備註掛到別筆關係底下就是把話安到別的主張上
  const recHtml = r => SENT[r.rel](esc(ENT[r.from].name_zh), esc(ENT[r.to].name_zh)) + (r.note ? '<span class="nm-note">登錄備註：' + esc(r.note) + "</span>" : "");
  const wantNb = [...PAIRS.entries()].filter(([k]) => k.split("|").includes(T.id)).map(([k, recs]) => ({ o: k.split("|").find(x => x !== T.id), fam: FAM_LABEL[famOf(recs)], recs: recs.map(recHtml) }));
  const gotNb = panel.innerHTML.split('<li class="nm-nb">').slice(1).map(b => ({ o: (b.match(/class="nm-lb" data-ent="([^"]+)"/) || [])[1], fam: (b.match(/<span class="fam">([^<]*)<\/span>/) || [])[1],
    recs: [...b.matchAll(/<li class="nm-rec">([\s\S]*?)<\/li>/g)].map(m => m[1]) }));
  ok(same(gotNb, wantNb), "右欄應逐個對象、逐筆列出關係：句子的主受詞方向、各筆自己的登錄備註、該對的關係種類都要與資料一致（對象 " + gotNb.length + "／" + wantNb.length + "）");
  ok(wantNb.some(n => n.recs.length >= 3 && new Set(n.recs).size === n.recs.length) && !panel.innerHTML.includes("依據："),
     "測試前提不成立（要有一個對象登錄了三筆以上、各不相同的關係），或備註被標成「依據」（它是登錄時的說明，不是來源引文）");
  ok(same([...panel.innerHTML.matchAll(/<li class="nm-evrow">[\s\S]*?data-ev="([^"]+)"/g)].map(m => m[1]), evsOf(T.id).map(ev => ev.id)), "右欄應列出它現身的每個事件");
  ok(P.ctx.location.hash === hash0, "選取不應離開這一頁");
  // ⑤ 取消選取的四種方式：再點一次、點空白處、Esc、「清除選取」
  const cleared = () => !having(pills, "ent", "is-sel").length && !having(pills, "ent", "is-on").length && !map.classList.contains("has-focus") && !edgesOf(P).some(e => e.on)
    && panel.innerHTML.includes("點一個行為者或事件") && pills.every(el => el.getAttribute("aria-pressed") === "false");
  hitOn(P, "nm-map", PICK, { ent: T.id }); ok(cleared(), "再點一次同一個名稱應取消選取");
  hitOn(P, "nm-map", PICK, { ent: T.id }); hitOn(P, "nm-map", "(空白處)"); ok(cleared(), "點圖上的空白處應取消選取");
  { let prevented = false; hitOn(P, "nm-map", PICK, { ent: T.id });
    P.last("nm-map", "click")({ target: { closest: x => (x === "summary.nm-gh" ? {} : null) }, preventDefault() { prevented = true; } });
    ok(prevented && same(having(pills, "ent", "is-sel"), [T.id]), "寬螢幕點類別標題：不應收合區塊，也不算點空白處（選取不變）");
    hitOn(P, "nm-map", PICK, { ent: T.id }); ok(cleared(), "（收尾）再點一次取消選取"); }
  hitOn(P, "nm-map", PICK, { ent: T.id }); P.handlers.keydown({ key: "Enter" }); ok(!cleared(), "按其他鍵不應取消選取");
  P.handlers.keydown({ key: "Escape" }); ok(cleared(), "按 Esc 應取消選取（按鍵掛在 window：焦點不在圖上時也有效）");
  hitOn(P, "nm-map", PICK, { ent: T.id }); hitOn(P, "nm-panel", "[data-clear]"); ok(cleared(), "按「清除選取」應取消選取");
  // ⑥ 從右欄點對象：改選它，並把它捲進畫面（它可能在很遠的區塊）
  const N1 = [...nbOf(T.id)][0]; hitOn(P, "nm-map", PICK, { ent: T.id });
  const s0 = P.stats.scroll; hitOn(P, "nm-panel", PICK, { ent: N1 });
  ok(same(having(pills, "ent", "is-sel"), [N1]) && P.stats.scroll === s0 + 1 && P.stats.scrolled[P.stats.scrolled.length - 1] === N1 && P.stats.behaviors[P.stats.behaviors.length - 1] === "smooth"
     && P.stats.blocks[P.stats.blocks.length - 1] === "start", "從右欄點對象應改選它，並把它的名稱捲到畫面上方（下半可能被說明面板蓋住）");
  // 右欄重畫後，原本被聚焦的按鈕已經不存在：鍵盤焦點要交給圖上對應的名稱（否則掉回頁首）
  ok(P.stats.lastFocus === N1, "從右欄點對象後，鍵盤焦點應交給圖上那個名稱，實際：" + P.stats.lastFocus);
  P.stats.lastFocus = null; hitOn(P, "nm-panel", "[data-clear]"); ok(cleared() && P.stats.lastFocus === N1, "按「清除選取」後，焦點應回到剛才選取的名稱，實際：" + P.stats.lastFocus);
  ok(tl.open === true && /<aside class="nm-panel" id="nm-panel" role="status" aria-live="polite" tabindex="-1">/.test(h) && P.stats.focusOpts && P.stats.focusOpts.preventScroll === true,
     "測試前提：桌面的時間軸是展開的、右欄帶 tabindex（才接得住焦點）；交接焦點時不可捲動畫面");
  hitOn(P, "nm-map", PICK, { ent: T.id }); P.stats.focusOpts = null; hitOn(P, "nm-panel", PICK, { ev: evsOf(T.id)[0].id });
  ok(P.stats.lastFocus === evsOf(T.id)[0].id && !!P.stats.focusOpts && P.stats.focusOpts.preventScroll === true, "從右欄點事件、時間軸展開時：焦點應交給時間軸上那一格（不捲動畫面），實際：" + P.stats.lastFocus);
  P.stats.lastFocus = null; hitOn(P, "nm-panel", "[data-clear]"); ok(P.stats.lastFocus === evsOf(T.id)[0].id, "清除事件的選取後，焦點應回到那一格，實際：" + P.stats.lastFocus);
  tl.open = false;
  hitOn(P, "nm-map", PICK, { ent: T.id }); hitOn(P, "nm-panel", PICK, { ev: evsOf(T.id)[0].id });
  ok(P.stats.lastFocus === "nm-panel", "從右欄點事件、而時間軸是收合的：焦點留在右欄（收合的格子無法聚焦），實際：" + P.stats.lastFocus);
  hitOn(P, "nm-panel", "[data-clear]"); tl.open = true;
  // Esc：焦點正在右欄裡時（重畫後那顆按鈕就不存在了）交給圖上原本選取的名稱；焦點不在右欄就不搬動
  hitOn(P, "nm-map", PICK, { ent: T.id }); P.ctx.document.activeElement = { _inside: "nm-panel" }; P.stats.lastFocus = null;
  P.handlers.keydown({ key: "Escape" }); ok(cleared() && P.stats.lastFocus === T.id, "焦點在右欄裡時按 Esc：取消選取後焦點應交給圖上原本選取的名稱，實際：" + P.stats.lastFocus);
  hitOn(P, "nm-map", PICK, { ent: T.id }); P.ctx.document.activeElement = { _inside: "elsewhere" }; P.stats.lastFocus = null;
  P.handlers.keydown({ key: "Escape" }); ok(cleared() && P.stats.lastFocus === null, "焦點不在右欄時按 Esc 不應搬動焦點，實際：" + P.stats.lastFocus);
  P.ctx.document.activeElement = null;
  hitOn(P, "nm-map", PICK, { ent: N1 });
  const s1 = P.stats.scroll; hitOn(P, "nm-map", PICK, { ent: T.id }); ok(P.stats.scroll === s1, "在圖上直接點名稱不需要捲動（它就在手指底下）");
  // ⑦ 選取事件：亮出被記錄的行為者，線只亮這些行為者彼此之間的；右欄依本站角色分組並說明分組不代表分工
  const EVT = EVS.find(ev => { const ps = partsOf(ev); return ps.length >= 4 && [...PAIRS.keys()].some(k => k.split("|").every(x => ps.includes(x))) && [...PAIRS.keys()].some(k => k.split("|").filter(x => ps.includes(x)).length === 1); });
  ok(!!EVT, "測試前提不成立：要有一個參與者 ≥4、其中有人彼此有關係、也有人的關係對象不在場的事件");
  const ps = partsOf(EVT); hitOn(P, "nm-tl", PICK, { ev: EVT.id });
  ok(same(having(marks, "ev", "is-sel"), [EVT.id]) && !having(pills, "ent", "is-sel").length && same(having(pills, "ent", "is-on"), ps.slice().sort()), "選取事件應亮出它被記錄的每個行為者");
  ok(same(marks.filter(el => el.getAttribute("aria-pressed") === "true").map(el => el.dataset.ev), [EVT.id]), "選取的事件格應標成已按下（恰一個）");
  // 每個角色標題底下列的，必須正是該角色的行為者——標題和名單各自正確不算數，要對在一起
  const gotGroups = panel.innerHTML.split('<div class="nm-role">').slice(1).map(b => ({ mark: (b.match(/class="nm-rm ([a-z]+)"/) || [])[1], label: (b.match(/<\/span>([^<]*)（本站分類）<\/div>/) || [])[1],
    ids: [...b.slice(0, b.indexOf("</ul>")).matchAll(/<li class="nm-part"><button type="button" class="nm-lb" data-ent="([^"]+)"/g)].map(m => m[1]) }));
  const wantGroups = ["attacker", "collaborator", "amplifier"].map(role => ({ mark: role, label: ROLEL[role], ids: ps.filter(id => ENT[id].role === role) })).filter(g => g.ids.length);
  ok(same(gotGroups, wantGroups) && wantGroups.length >= 2, "事件的右欄：每個角色標題（與記號）底下應正是該角色的行為者，實際分組 " + gotGroups.map(g => g.label + g.ids.length).join("／"));
  ok(panel.innerHTML.includes('<div class="nm-p-meta">' + esc(EVT.period || EVT.date) + " · " + EVTL[EVT.type] + "</div>") && panel.innerHTML.includes("<b>" + esc(EVT.name_zh) + "</b>"), "事件的右欄應有名稱、期間（或日期）與類型");
  ok(!edgesOf(P).some(e => e.on) && els["nm-labels"].innerHTML === "", "選取事件時不亮任何線、也不標關係種類：資料沒有記錄那些關係是否與這起事件有關（在場的行為者之間確實有登錄關係時也一樣）");
  ok(panel.innerHTML.includes('href="#/event/' + EVT.id + '"') && same([...panel.innerHTML.matchAll(/<li class="nm-part"><button type="button" class="nm-lb" data-ent="([^"]+)"/g)].map(m => m[1]).sort(), ps.slice().sort())
     && panel.innerHTML.includes("不代表它們在這起事件中的分工或責任") && panel.innerHTML.includes("本站沒有記錄它們是否與這起事件有關") && !panel.innerHTML.includes("不是這起事件裡的往來") && count(panel.innerHTML, /（本站分類）<\/div>/g) === new Set(ps.map(id => ENT[id].role)).size,
     "事件的右欄應列出每個行為者、依本站角色分組，並說明分組不代表分工；對既有的關係只能說「沒有記錄是否與這起事件有關」，不可斷言無關");
  const EV0 = EVS.find(ev => !partsOf(ev).length); hitOn(P, "nm-tl", PICK, { ev: EV0.id });
  ok(!P.isErr() && same(having(marks, "ev", "is-sel"), [EV0.id]) && !having(pills, "ent", "is-on").length && panel.innerHTML.includes("本站沒有為這起事件登錄名冊內的行為者。") && !panel.innerHTML.includes("來源未指認"),
     "沒有參與者的事件：右欄只說本站沒有登錄（原因可能是來源未指認、對象不在名冊，或尚未登錄，資料分不出來）");
  hitOn(P, "nm-tl", PICK, { ev: EV0.id }); ok(cleared() && !having(marks, "ev", "is-sel").length && !tl.classList.contains("has-focus"), "再點一次同一個事件應取消選取");
  hitOn(P, "nm-map", PICK, { ent: T.id }); hitOn(P, "nm-panel", PICK, { ev: evsOf(T.id)[0].id });
  ok(same(having(marks, "ev", "is-sel"), [evsOf(T.id)[0].id]) && panel.innerHTML.includes('href="#/event/' + evsOf(T.id)[0].id + '"'), "從行為者的右欄點事件應改選該事件");
  hitOn(P, "nm-panel", "[data-clear]");
  // ⑧ 在圖上找：名稱或別名符合的亮起來；有選取時以選取為準
  const lc = s => String(s || "").toLowerCase(), names = e => [e.name_zh, e.name_en];
  const find = (w, withAlias) => DB.entities.filter(e => names(e).concat(withAlias ? e.aliases || [] : []).some(x => lc(x).includes(lc(w)))).map(e => e.id).sort();
  const word = "新聞"; ok(find(word, true).length > 1 && find(word, true).length < DB.entities.length, "測試前提不成立：要有一部分行為者的名稱含「" + word + "」");
  P.last("nm-q", "input")({ target: { value: " " + word + " " } });
  ok(same(having(pills, "ent", "is-on"), find(word, true)) && map.classList.contains("has-focus") && !tl.classList.contains("has-focus") && !having(pills, "ent", "is-sel").length, "在圖上找：名稱符合的應亮起來，其餘變淡");
  const al = DB.entities.flatMap(e => (e.aliases || []).map(a => a)).find(a => a.length >= 3 && find(a, true).length > find(a, false).length);
  ok(!!al, "測試前提不成立：要有一個只出現在別名裡的詞");
  P.last("nm-q", "input")({ target: { value: al } }); ok(same(having(pills, "ent", "is-on"), find(al, true)), "在圖上找也應比對別名（" + al + "）");
  hitOn(P, "nm-map", PICK, { ent: T.id }); ok(same(having(pills, "ent", "is-on"), [...nbOf(T.id)].sort()), "有選取時以選取為準，不被搜尋蓋過");
  hitOn(P, "nm-panel", "[data-clear]"); P.last("nm-q", "input")({ target: { value: "" } }); ok(cleared(), "清空搜尋後應恢復原狀");
  // ⑨ 顯示選項
  P.last("nm-lines", "change")({ target: { checked: false } }); ok(map.classList.contains("no-lines"), "取消「顯示全部關係線」應收起線");
  ok(/\.nm-map\.no-lines \.nm-eg:not\(\.is-on\) \{ display: none; \}/.test(html), "樣式裡要有「關掉關係線時只留亮起的線」的規則：選取事件或搜尋時，其餘的線不可又淡淡地冒出來（假 DOM 不套樣式，只能驗規則在）");
  P.last("nm-lines", "change")({ target: { checked: true } }); ok(!map.classList.contains("no-lines"), "重新勾選應恢復線");
  const cb = els["nm-linked"], ISO_EV = DB.entities.find(e => !nbOf(e.id).size && evsOf(e.id).length);
  ok(/\.nm-map\.only-linked \.nm-pill\.iso, \.nm-map\.only-linked \.nm-grp\.empty \{ display: none; \}/.test(html), "樣式裡要有「只看有登錄關係的」把其餘名稱與空區塊收起來的規則（假 DOM 不套樣式，只能驗規則在）");
  P.last("nm-linked", "change")({ target: { checked: true } }); ok(map.classList.contains("only-linked") && cb.checked === true && edgesOf(P).length === PAIRS.size, "「只看有登錄關係的行為者」應收起其餘名稱，線照畫");
  // 選到一個有參與者被收起來的事件：要先把名稱放回圖上，圖上標的才和右欄的名單一致
  hitOn(P, "nm-tl", PICK, { ev: evsOf(ISO_EV.id)[0].id });
  ok(!map.classList.contains("only-linked") && cb.checked === false && having(pills, "ent", "is-on").includes(ISO_EV.id), "選到的事件有參與者被收起來時，應自動取消「只看有登錄關係的」");
  P.last("nm-linked", "change")({ target: { checked: true } });
  ok(map.classList.contains("only-linked") && cleared() && !having(marks, "ev", "is-sel").length, "收起名稱時，若選取中的事件有參與者會被收起，應取消選取");
  // 選到被收起來的名稱本身（例如由輔助科技直接啟動）：同樣先放回圖上
  hitOn(P, "nm-map", PICK, { ent: ISO_EV.id });
  ok(same(having(pills, "ent", "is-sel"), [ISO_EV.id]) && !map.classList.contains("only-linked") && cb.checked === false, "選到被收起來的名稱時，應自動取消「只看有登錄關係的」讓它回到圖上");
  // 反過來：選著一個沒有登錄關係的名稱時勾選收起，選取要取消
  P.last("nm-linked", "change")({ target: { checked: true } });
  ok(map.classList.contains("only-linked") && cleared(), "收起名稱時，若選取中的名稱會被收起，應取消選取");
  hitOn(P, "nm-map", PICK, { ent: T.id }); P.last("nm-linked", "change")({ target: { checked: false } });
  ok(!map.classList.contains("only-linked") && same(having(pills, "ent", "is-sel"), [T.id]), "取消後應恢復全部名稱；有登錄關係的選取不受影響");
  hitOn(P, "nm-panel", "[data-clear]");
  // ⑩ #/network?focus=<id>：直接選取並捲到它；沒有任何關係的行為者也選得到
  const ISO = DB.entities.find(e => !nbOf(e.id).size && !evsOf(e.id).length);
  for (const who of [T, ISO]) { const sc = P.stats.scroll; P.go("#/network?focus=" + encodeURIComponent(who.id));
    ok(same(having(pillsOf(P), "ent", "is-sel"), [who.id]) && els["nm-panel"].innerHTML.includes('href="#/entity/' + who.id + '"') && P.stats.scroll === sc + 1 && P.stats.scrolled[P.stats.scrolled.length - 1] === who.id,
       "#/network?focus=<id> 應直接選取並捲到該行為者：" + who.id); }
  ok(els["nm-panel"].innerHTML.includes("本站沒有登錄它與其他行為者的關係。") && els["nm-panel"].innerHTML.includes("沒有被記錄在任何事件裡。") && !edgesOf(P).some(e => e.on), "沒有關係也沒有事件的行為者：右欄應照實說明");
  P.go("#/network?focus=no-such-id");
  ok(!P.isErr() && !having(pillsOf(P), "ent", "is-sel").length && els["nm-panel"].innerHTML.includes("點一個行為者或事件") && els["nm-panel"].classList.contains("idle"),
     "focus 指向不存在的 id 時不應出錯，也不算有選取（右欄維持未選取狀態）");
  P.go("#/network?focus=%E0%A4%A"); ok(!P.isErr(), "focus 參數解不開時不應出錯");
  P.go("#/network?focus=constructor"); ok(!P.isErr() && !having(pillsOf(P), "ent", "is-sel").length, "focus 為 constructor 不應被當成存在的行為者");
}
P.go("#/about");
ok(!P.isErr() && app.innerHTML.includes("關於 NetWeaver") && app.innerHTML.includes("如何閱讀本站"), "關於頁出錯或缺圖例");
ok(/<a href="#\/network" data-tab="network">關聯<\/a>/.test(html) && !html.includes("關聯全貌圖（實驗）"), "導覽列應有關聯全貌圖的分頁；頁尾不再另放一個入口");
ok(/<link rel="icon" href="data:image\/svg\+xml,/.test(html) && /<meta name="description" content="[^"]{30,}"/.test(html) && /<meta property="og:title" content="[^"]+"/.test(html),
   "頁面應有網站圖示、描述與分享標題");
ok(P.ctx.document.title.startsWith("關於｜"), "關於頁分頁標題不對");
const nAttr = DB.entities.reduce((k, e) => k + (e.related || []).filter(r => r.relation === "attributed-to").length, 0);
ok(nAttr > 0 && app.innerHTML.includes("（目前 " + nAttr + " 筆）"), "關於頁的人工核可歸因筆數應等於資料（" + nAttr + "）");
ok(["攻擊者", "協力者", "放大者"].every(w => app.innerHTML.includes(w)) && app.innerHTML.includes(DB.meta.updated), "關於頁應有三種角色的說明與資料更新日");

// ---- 搜尋與篩選：期望值由資料推得 ----
const withClaim = DB.entities.find(e => (e.claims || []).some(c => /GNews\.cz/.test(c.text || "")));
ok(!!withClaim, "測試前提不成立：資料裡找不到含 GNews.cz 的宣稱（請換一個只出現在宣稱裡的詞）");
P.go("#/gallery");
if (withClaim) {
  P.last("f-q", "input")({ target: { value: "GNews.cz" } });
  ok(els.grid.innerHTML.includes('href="#/entity/' + withClaim.id + '"'), "只在宣稱裡的詞應找得到該行為者");
  ok(els.grid.innerHTML.includes("宣稱中提到") && /<mark>GNews\.cz<\/mark>/i.test(els.grid.innerHTML), "只在宣稱命中時應顯示命中片段");
  // OR 查詢：靠名稱成立的那一組，不該拿另一組的宣稱詞來解釋
  P.last("f-q", "input")({ target: { value: "GNews.cz zzz-no-such-term OR " + withClaim.name_zh } });
  ok(els.grid.innerHTML.includes('href="#/entity/' + withClaim.id + '"') && !els.grid.innerHTML.includes("<mark>"),
     "名稱本身符合時不應顯示宣稱片段（OR 的另一組未成立）");
}
// 命中片段也照來源決定換行：找一條 PDF 來源、中文跨行的宣稱，查詢詞取換行後第二個字起的四個字——
// 讓換行完整落在「命中詞之前的片段」裡（換行若緊貼命中詞，會被切在片段尾端，接合規則看不到下一個字）。
let nlSnip = null;
for (const e of DB.entities) for (const c of (e.claims || [])) {
  if (nlSnip || !isPdfSrc(c.source_id)) continue;
  const m = /([\u4e00-\u9fff])\s*\n\s*([\u4e00-\u9fff])([\u4e00-\u9fff]{4})/.exec(c.text || ""); if (!m) continue;
  P.last("f-q", "input")({ target: { value: m[3] } });
  const g = els.grid.innerHTML;
  if (g.includes('href="#/entity/' + e.id + '"') && new RegExp(m[1] + "\\s*" + m[2] + "<mark>" + m[3] + "</mark>").test(g)) nlSnip = { g, want: m[1] + m[2] + "<mark>" + m[3] + "</mark>", term: m[3], id: e.id };
}
ok(!!nlSnip, "測試前提不成立：找不到可用來驗證命中片段換行呈現的宣稱（PDF 來源、中文跨行、且查詢詞只在宣稱裡命中）");
if (nlSnip) ok(nlSnip.g.includes(nlSnip.want), "命中片段裡 PDF 來源的中文跨行應接起來：" + nlSnip.id + "｜" + nlSnip.term);
P.last("f-q", "input")({ target: { value: "zzz-no-such-term" } });
ok(els.grid.innerHTML.includes("沒有符合條件的行為者") && els["f-count"].textContent.startsWith("0 /"), "查無結果應顯示空狀態");
const evHit = DB.events.find(ev => /Taiwan Gossip Net/.test(ev.summary_zh || ""));
ok(!!evHit, "測試前提不成立：找不到摘要含 Taiwan Gossip Net 的事件（請換一個只出現在事件裡的詞）");
if (evHit) {
  P.last("f-q", "input")({ target: { value: "Taiwan Gossip Net" } });
  ok(els["f-also"].innerHTML.includes("個事件符合") && els["f-also"].innerHTML.includes('href="#/events?q=Taiwan%20Gossip%20Net"'),
     "事件裡有結果時應指路到事件清單，且查詢在網址裡");
  const alsoN = +((els["f-also"].innerHTML.match(/<b>(\d+)<\/b>/) || [])[1]);
  P.go("#/events?q=Taiwan%20Gossip%20Net");
  ok(app.innerHTML.includes('value="Taiwan Gossip Net"') && els["ev-list"].innerHTML.includes('href="#/event/' + evHit.id + '"')
     && count(els["ev-list"].innerHTML, /class="link-row"/g) < DB.events.length, "由網址帶入的查詢應套用到事件清單");
  ok(alsoN === count(els["ev-list"].innerHTML, /class="link-row"/g) && els["ev-count"].textContent === alsoN + " / " + DB.events.length,
     "記錄簿說的「另有 N 個事件」應等於事件清單實際列出的數量（" + alsoN + "）");
  P.last("ev-q", "input")({ target: { value: "" } });
}
P.go("#/gallery"); P.last("f-q", "input")({ target: { value: "" } });
// 角色篩選（不整頁重繪）
const roleBtns = P.queried["#f-role button"] || [];
const atk = roleBtns.find(b => b.dataset.role === "attacker");
ok(!!atk && atk._l.click, "找不到攻擊者篩選鈕的 click 監聽");
if (atk && atk._l.click) { atk._l.click[0]();
  ok(count(els.grid.innerHTML, /class="card /g) === DB.entities.filter(e => e.role === "attacker").length, "角色篩選的卡片數不對");
  const all = (P.queried["#f-role button"] || []).find(b => b.dataset.role === "all") || roleBtns.find(b => b.dataset.role === "all");
  all._l.click ? all._l.click[0]() : roleBtns.find(b => b.dataset.role === "all")._l.click[0](); }
// 事件年份：以事件涵蓋的年份區間（date 與 period）判斷
const span = ev => { const ys = ((String(ev.date || "") + " " + String(ev.period || "")).match(/\b(?:19|20)\d{2}\b/g) || []).map(Number);
  return ys.length ? [Math.min(...ys), Math.max(...ys)] : null; };
P.go("#/events");
const evYears = new Set(); DB.events.forEach(ev => { const s = span(ev); if (s) for (let y = s[0]; y <= s[1]; y++) evYears.add(String(y)); });
ok(same(selOpts("ev-year"), ["all", ...[...evYears].sort().reverse()]), "事件年份選單應列出每個有事件涵蓋的年份，實際：" + selOpts("ev-year"));
ok(same((selOpts("ev-type") || []).slice().sort(), ["all", ...new Set(DB.events.map(ev => ev.type))].sort()), "事件類型選單應列出每種類型");
{ const tp = DB.events[0].type; P.last("ev-type", "change")({ target: { value: tp } });
  ok(count(els["ev-list"].innerHTML, /class="link-row"/g) === DB.events.filter(ev => ev.type === tp).length, "事件類型篩選（" + tp + "）的列數不對");
  P.last("ev-type", "change")({ target: { value: "all" } }); }
ok(same([...els["ev-list"].innerHTML.matchAll(/class="link-row" href="#\/event\/([^"]+)"/g)].map(m => m[1]),
        DB.events.slice().sort((a, b) => String(b.date || "").localeCompare(String(a.date || ""))).map(ev => ev.id)), "事件清單應依日期新→舊排列");
for (const y of ["2024", "2022"]) {
  P.last("ev-year", "change")({ target: { value: y } });
  ok(count(els["ev-list"].innerHTML, /class="link-row"/g) === DB.events.filter(ev => { const s = span(ev); return s && s[0] <= +y && +y <= s[1]; }).length,
     "年份篩選（" + y + "）的列數不對");
}
P.last("ev-year", "change")({ target: { value: "all" } });

// ---- 檔案頁互動：目錄跳轉、展開收合 ----
const big = DB.entities.slice().sort((a, b) => (b.claims || []).length - (a.claims || []).length)[0];
P.go("#/entity/" + big.id);
const gotos = P.queried["[data-goto]"] || [], toggles = P.queried["[data-src-all]"] || [];
ok(gotos.length >= 3 && gotos.every(b => b._l.click), "宣稱最多的行為者頁應有頁內目錄且都掛了 click");
const f0 = P.stats.focus, s0 = P.stats.scroll; P.stats.scrolled.length = 0; P.stats.focused.length = 0;
gotos.forEach(b => b._l.click[0]());                // 目標 id 不存在會被記進 missing
const wantSecs = gotos.map(b => b.dataset.goto);
ok(new Set(wantSecs).size === wantSecs.length && same(P.stats.scrolled, wantSecs) && same(P.stats.focused, wantSecs),
   "頁內目錄的每個按鈕應捲到並聚焦「自己那一節」｜按鈕 " + wantSecs + "｜捲到 " + P.stats.scrolled + "｜聚焦 " + P.stats.focused);
ok(P.stats.scroll - s0 === gotos.length && P.stats.focus - f0 === gotos.length,
   "頁內目錄每次點擊都應捲動，並把焦點移到該節內帶 tabindex 的標題（捲動 " + (P.stats.scroll - s0) + "、聚焦 " + (P.stats.focus - f0) + "／" + gotos.length + "）");
ok(toggles.length === 2 && toggles.every(b => b._l.click), "來源超過三份時應有展開／收合全部");
const blocks = () => app.querySelectorAll("details.src-block");      // 同一份 HTML → 與頁面程式拿到的是同一批元素
ok(blocks().length > 3 && blocks().filter(d => d.open).length === 3, "有宣稱的來源應只預設展開前三份（其餘收合）");
for (const want of ["open", "close", "open"]) {    // 開→關→開：每一步都要真的改變狀態
  const b = toggles.find(x => x.dataset.srcAll === want);
  if (b && b._l.click) b._l.click[0]();
  ok(blocks().every(d => d.open === (want === "open")), "「" + (want === "open" ? "展開" : "收合") + "全部報告」應把每個來源塊都設成" + (want === "open" ? "展開" : "收合"));
}
ok(count(app.innerHTML, /<details class="src-block" open>/g) === 3, "有宣稱的來源應只預設展開前三份");

// ---- 「← 返回」：上一頁正是它要回去的清單時用瀏覽器的返回（保留捲動位置），否則照連結走 ----
const clickBack = (X, href, extra) => { let prevented = false; const before = X.stats.back;
  X.els.app._l.click[0](Object.assign({ target: { closest: s => s === "a.back" ? { getAttribute: () => href } : null }, button: 0, preventDefault() { prevented = true; } }, extra || {}));
  return [X.stats.back - before, prevented]; };
ok((els.app._l.click || []).length === 1, "#app 上應只有一個 click 監聽（返回連結用）");
P.go("#/gallery"); P.go("#/entity/" + DB.entities[0].id);
ok(app.innerHTML.includes('<a class="back" href="#/gallery">'), "行為者頁應有返回記錄簿的連結");
ok(same(clickBack(P, "#/gallery"), [1, true]), "從記錄簿點進檔案後，「返回」應用瀏覽器的返回");
ok(same(clickBack(P, "#/gallery", { metaKey: true }), [0, false]), "按著修飾鍵點「返回」應照連結走（另開分頁）");
ok(same(clickBack(P, "#/gallery", { button: 1 }), [0, false]), "用中鍵點「返回」應照連結走");
P.go("#/events?q=Taiwan"); P.go("#/event/" + DB.events[0].id);
ok(same(clickBack(P, "#/events"), [1, true]), "帶查詢的事件清單也算同一個清單");
P.go("#/events"); P.last("ev-q", "input")({ target: { value: "" } });
P.go("#/event/" + DB.events[0].id); P.go("#/entity/" + DB.entities[0].id);
ok(same(clickBack(P, "#/gallery"), [0, false]), "從別的頁面（事件頁）過來時，「返回」應照連結走");
{ const F = makeCtx(); F.ctx.location.hash = "#/entity/" + DB.entities[0].id; F.boot();
  ok(F.app.innerHTML.includes("<h1>" + esc(DB.entities[0].name_zh) + "</h1>") && same(clickBack(F, "#/gallery"), [0, false]), "直接開啟檔案頁（沒有上一頁）時，「返回」應照連結走"); }

// ---- 找不到頁面／怪 id／資料毀損 ----
P.go("#/nope"); ok(app.innerHTML.includes("找不到頁面"), "未知路由應顯示找不到頁面");
P.go("#/constructor"); ok(app.innerHTML.includes("找不到頁面") && P.ctx.document.title.startsWith("NetWeaver"), "未知路由的分頁標題不應是內建屬性的內容：" + P.ctx.document.title);
P.go("#/entity/does-not-exist"); ok(app.innerHTML.includes("找不到此行為者"), "未知行為者應顯示找不到");
P.go("#/entity/constructor"); ok(app.innerHTML.includes("找不到此行為者"), "id 為 constructor 不應被當成存在的行為者");
P.go("#/narrative/toString"); ok(app.innerHTML.includes("找不到此敘事"), "id 為 toString 不應被當成存在的敘事");
P.go("#/event/hasOwnProperty"); ok(app.innerHTML.includes("找不到此事件"), "id 為 hasOwnProperty 不應被當成存在的事件");
const victim = DB.entities[0], keep = victim.claims;
P.go("#/entity/" + DB.entities[1].id);
victim.claims = "oops"; P.go("#/entity/" + victim.id);
ok(P.isErr() && !app.innerHTML.includes(esc(DB.entities[1].name_zh)), "渲染丟例外時應顯示錯誤頁，且不殘留上一頁內容");
victim.claims = [{ source_id: "x" }]; P.go("#/entity/" + victim.id);
ok(!P.isErr() && app.innerHTML.includes(esc(victim.name_zh)), "宣稱缺 text 不應讓頁面出錯");
victim.claims = keep;
ok(P.missing.size === 0, "程式取用了頁面上不存在的元素 id：" + [...P.missing].join(", "));

// ================= A2. 手機寬度：記錄簿分批顯示 =================
{ const N = makeCtx({ narrow: true, rect: { width: 345, height: 560 } }); N.boot();
  const total = DB.entities.length, nCards = () => count(N.els.grid.innerHTML, /class="card /g);
  ok(total > 60, "測試前提不成立：行為者要多於兩批半");
  ok(nCards() === 24 && N.els["g-more"].innerHTML.includes(">再顯示 24 個（還有 " + (total - 24) + " 個）<") && N.els["f-count"].textContent === total + " / " + total,
     "窄螢幕應先顯示 24 張，並說明還有幾張；總數照常顯示");
  N.last("g-more-btn", "click")();
  ok(nCards() === 48 && N.els["g-more"].innerHTML.includes("還有 " + (total - 48) + " 個"), "按「再顯示」應多顯示一批");
  ok(N.stats.cardFocus === DB.entities[24].id, "「再顯示」後焦點應移到新出現的第一張，實際：" + N.stats.cardFocus);
  let guard = 0; while (N.els["g-more"].innerHTML && guard++ < 12) N.last("g-more-btn", "click")();
  ok(nCards() === total && N.els["g-more"].innerHTML === "", "一直按「再顯示」應顯示全部，按鈕消失");
  const cat = "state-media", nCat = DB.entities.filter(e => e.category === cat).length;
  ok(nCat > 24, "測試前提不成立：" + cat + " 類要多於一批");
  N.last("f-cat", "change")({ target: { value: cat } });
  ok(nCards() === 24 && N.els["g-more"].innerHTML.includes(">再顯示 " + Math.min(24, nCat - 24) + " 個（還有 " + (nCat - 24) + " 個）<"), "條件一變應從第一批重新開始（不沿用先前展開的數量）");
  N.last("f-q", "input")({ target: { value: "zzz-no-such-term" } });
  ok(nCards() === 0 && N.els["g-more"].innerHTML === "" && N.els.grid.innerHTML.includes("沒有符合條件的行為者"), "查無結果時不應有「再顯示」");
  // 窄螢幕：時間軸與圖例預設收合（先把畫面讓給圖），內容一樣完整
  N.go("#/network");
  ok(!N.isErr() && /<details class="nm-tl" id="nm-tl">/.test(N.app.innerHTML) && /<details class="nm-opts" id="nm-opts">/.test(N.app.innerHTML), "窄螢幕時，時間軸與圖例應預設收合");
  // 手機寬度改用清單式：每個行為者都在，但不畫線；類別預設收合，選取或搜尋到時才展開
  const nh = N.app.innerHTML, grpsN = [...nh.matchAll(/<details class="nm-grp[^"]*" id="nm-g-([^"]+)"[^>]*>/g)];
  ok(/<div class="nm-page list" id="nm-page">/.test(nh) && count(nh, /<button type="button" class="nm-pill/g) === total
     && edgesOf(N).length === 0 && N.els["nm-labels"].innerHTML === "", "手機寬度應改用清單式：每個行為者都在，但不畫線、不放線上的字");
  ok(grpsN.length === new Set(DB.entities.map(e => e.category)).size && grpsN.every(m => !/\sopen\b/.test(m[0])) && !nh.includes('<summary class="nm-gh" tabindex'),
     "清單式的類別應預設收合，標題留在鍵盤的停留點上（要靠它展開）");
  ok(nh.includes('<span class="only-list">') && nh.includes('<label class="only-wide"><input type="checkbox" id="nm-lines"') && /\.nm-page\.list \.only-wide \{ display: none; \}/.test(html)
     && /\.nm-page:not\(\.list\) \.only-list \{ display: none; \}/.test(html) && /\.nm-page\.list \.nm-map svg\.nm-edges \{ display: none; \}/.test(html),
     "清單式不該出現講「線」的說明與選項（改顯示清單式的說明）；樣式要把線收起來");
  const isOpen = c => !!(N.els["nm-g-" + c] && N.els["nm-g-" + c].open);
  const TN = DB.entities.find(e => nbOf(e.id).size >= 2), others = grpsN.map(m => m[1]).filter(c => c !== TN.category);
  hitOn(N, "nm-map", PICK, { ent: TN.id });
  ok(isOpen(TN.category) && !others.some(isOpen), "清單式選取行為者時，應展開它所在的類別（其他類別不動）");
  ok(N.els["nm-panel"].innerHTML.includes("<b>" + esc(TN.name_zh) + "</b>") && count(N.els["nm-panel"].innerHTML, /<li class="nm-nb">/g) === nbOf(TN.id).size
     && having(pillsOf(N), "ent", "is-sel").join() === TN.id && edgesOf(N).length === 0, "清單式選取後，面板應列出它的每個關係對象；名稱標成選取中；仍不畫線");
  { let prevented = false; N.last("nm-map", "click")({ target: { closest: x => (x === "summary.nm-gh" ? {} : null) }, preventDefault() { prevented = true; } });
    ok(!prevented && having(pillsOf(N), "ent", "is-sel").join() === TN.id, "清單式點類別標題：交給瀏覽器展開或收合（不攔下），也不算點空白處"); }
  hitOn(N, "nm-map", PICK, { ent: TN.id });
  const OT = DB.entities.find(e => e.category !== TN.category && !isOpen(e.category));
  N.last("nm-q", "input")({ target: { value: OT.name_zh } });
  ok(isOpen(OT.category) && having(pillsOf(N), "ent", "is-on").includes(OT.id), "清單式搜尋時，應展開命中名稱所在的類別並標出它");
  N.go("#/network?focus=" + encodeURIComponent(TN.id));
  ok(new RegExp('<details class="nm-grp[^"]*" id="nm-g-' + TN.category + '"[^>]* open>').test(N.app.innerHTML) && having(pillsOf(N), "ent", "is-sel").join() === TN.id
     && count(N.app.innerHTML, /<details class="nm-grp[^>]* open>/g) === 1, "清單式從檔案頁連過來：被選取的行為者所在的類別一開始就展開（只有那一類）"); }
// ================= A2b. 寬窄切換（手機轉向、拉動視窗）：清單式與圖之間即時切換 =================
{ const W = makeCtx(); W.boot(); W.go("#/network");
  const cs = [...W.app.innerHTML.matchAll(/<details class="nm-grp[^"]*" id="nm-g-([^"]+)"/g)].map(m => m[1]);
  const TW = DB.entities.find(e => nbOf(e.id).size >= 2); hitOn(W, "nm-map", PICK, { ent: TW.id });
  ok(!W.isErr() && cs.length > 1 && !W.els["nm-page"].classList.contains("list") && edgesOf(W).length === PAIRS.size, "（前提）寬螢幕是圖：有每一條線");
  W.media(true);
  ok(!W.isErr() && W.els["nm-page"].classList.contains("list") && edgesOf(W).length === 0 && cs.every(c => W.els["nm-g-" + c].open === (c === TW.category))
     && having(pillsOf(W), "ent", "is-sel").join() === TW.id, "視窗變窄應切到清單式：不畫線、類別收合，只留選取中行為者所在的那一類；選取不變");
  W.media(false);
  ok(!W.isErr() && !W.els["nm-page"].classList.contains("list") && edgesOf(W).length === PAIRS.size && cs.every(c => W.els["nm-g-" + c].open === true)
     && edgesOf(W).filter(e => e.on).length === nbOf(TW.id).size, "視窗變寬應回到圖：類別全部展開、線重新畫出，選取中的線照樣亮著");
  W.go("#/gallery"); const kept = W.app.innerHTML; W.media(true);
  ok(!W.isErr() && W.app.innerHTML === kept && ![...W.missing].some(id => id.indexOf("nm-") === 0), "離開關聯全貌圖後，視窗寬窄改變不應再動到它（不可去找已經不在的元素）"); }
// ================= A3. 關聯全貌圖的幾何：每個名稱標籤有自己的位置時，線接在對的地方、線上的字不壓到名稱 =================
{ const order = new Map(), W = 900, PW = 70; let shift = 0, firstHd = null;
  // 十欄的密格子：相鄰名稱只隔 80px，比一個「操作／隸屬」的字還窄——線上的字不互相避讓就一定會撞在一起。
  // 名稱的高度一高一矮（同一列的下緣不一樣高）：同列的線兩端要各接自己的下緣
  const rel = i => ({ x: 20 + (i % 10) * 80, y: 40 + Math.floor(i / 10) * 60, w: PW, h: i % 2 ? 36 : 30 });
  // 第一個區塊標題佔住第一、二列之間左邊那一段：線上的字要避開它（其餘標題不佔位置）
  const BAND = { x: 0, y: 78, w: 260, h: 20 };
  const G = makeCtx({ hover: true, rectOf(el) { if (el._id === "nm-map") return { left: 10, top: 100, width: W, height: 2000 };
    if (el.dataset && el.dataset.hd !== undefined) { firstHd = firstHd || el;
      return el === firstHd ? { left: 10 + BAND.x, top: 100 + BAND.y + shift, width: BAND.w, height: BAND.h } : { left: 0, top: 0, width: 0, height: 0 }; }
    const id = el.dataset && el.dataset.ent; if (!id) return null;
    if (!order.has(id)) order.set(id, order.size); const r = rel(order.get(id));
    return { left: 10 + r.x, top: 100 + r.y + shift, width: r.w, height: r.h }; } });
  G.boot(); G.go("#/network");
  const R = id => rel(order.get(id)), eg = edgesOf(G), near = (a, b) => Math.abs(a - b) < 0.11, inX = (x, r) => x >= r.x - 0.11 && x <= r.x + r.w + 0.11;
  ok(order.size === DB.entities.length && G.els["nm-edges"].getAttribute("viewBox") === "0 0 " + W + " 2000" && G.els["nm-labels"].getAttribute("viewBox") === "0 0 " + W + " 2000",
     "線的畫布應與圖同大小，座標以圖的左上角為原點");
  ok(eg.length === PAIRS.size, "每個名稱都有位置時，每一對關係都應畫出線（" + eg.length + "／" + PAIRS.size + "）");
  // 同一列：兩端都接在下緣；不同列：上面那個的下緣 → 下面那個的上緣。接點要落在各自標籤的寬度內
  ok(eg.every(e => { const A = R(e.a), B = R(e.b);
       if (A.y === B.y) return near(e.y1, A.y + A.h) && near(e.y2, B.y + B.h) && inX(e.x1, A) && inX(e.x2, B);
       const U = A.y < B.y ? A : B, D = A.y < B.y ? B : A; return near(e.y1, U.y + U.h) && near(e.y2, D.y) && inX(e.x1, U) && inX(e.x2, D); }),
     "線的兩端應接在對的名稱標籤上（同列各接自己的下緣；不同列由上者下緣到下者上緣）");
  ok(eg.some(e => R(e.a).y === R(e.b).y && R(e.a).h !== R(e.b).h) && eg.some(e => R(e.a).y !== R(e.b).y), "測試前提不成立：格子裡要有「同列但高度不同」與不同列的線");
  // 同一個標籤同一邊有多條線時，接點要攤開
  const HUB = DB.entities.map(e => e.id).sort((a, b) => nbOf(b).size - nbOf(a).size)[0];
  const ends = eg.flatMap(e => { const A = R(e.a), B = R(e.b), same = A.y === B.y, up = same ? null : (A.y < B.y ? e.a : e.b);
    return [{ id: same ? e.a : up, x: e.x1, y: e.y1 }, { id: same ? e.b : (up === e.a ? e.b : e.a), x: e.x2, y: e.y2 }]; }).filter(p => p.id === HUB);
  const bySide = new Map(); ends.forEach(p => { if (!bySide.has(p.y)) bySide.set(p.y, []); bySide.get(p.y).push(p.x); });
  ok(ends.length === nbOf(HUB).size && [...bySide.values()].some(xs => xs.length >= 2) && [...bySide.values()].every(xs => new Set(xs).size === xs.length),
     "同一個名稱標籤同一邊的多條線，接點應各不相同（攤開，不全擠在中點）");
  // 視窗大小或字級改變（名稱重新換行、位置改變）後，線要跟著重算
  // 曲線的控制點：從端點垂直離開名稱（同列往下繞、不同列在兩者之間），不會甩到別處
  ok(eg.every(e => { const sameRow = R(e.a).y === R(e.b).y;
       return near(e.c1[0], e.x1) && near(e.c2[0], e.x2) && e.c1[1] >= e.y1 + 10 && e.c1[1] <= e.y1 + 400 && (sameRow ? e.c2[1] >= e.y2 + 10 && e.c2[1] <= e.y2 + 40 : e.c2[1] <= e.y2 - 10 && e.c2[1] >= e.y2 - 400); }),
     "曲線的控制點應在各自端點的正下方（同列）或兩個名稱之間（不同列）");
  shift = 37; G.resize(G.els["nm-linked"]);
  ok(same(edgesOf(G), eg), "別的元素大小改變不該被當成圖的大小改變（大小監聽要觀察的是圖本身）");
  G.resize(G.els["nm-map"]); const eg2 = edgesOf(G);
  ok(eg2.length === eg.length && eg2.every((e, i) => near(e.x1, eg[i].x1) && near(e.y1, eg[i].y1 + 37) && near(e.y2, eg[i].y2 + 37)), "名稱標籤的位置改變後，線應跟著重算");
  shift = 0; G.resize(G.els["nm-map"]); ok(same(edgesOf(G), eg), "位置還原後，線也應回到原處");
  // 圖的大小沒變、位置卻變了（例如字型換了）不會有通知：所以每次選取都要重新量一次
  const ANY = DB.entities.find(e => nbOf(e.id).size).id;
  shift = 11; hitOn(G, "nm-map", PICK, { ent: ANY });
  ok(edgesOf(G).every((e, i) => near(e.y1, eg[i].y1 + 11)), "選取時應重新量名稱的位置（不能只靠大小改變的通知）");
  shift = 0; hitOn(G, "nm-map", PICK, { ent: ANY }); ok(same(edgesOf(G).map(e => [e.x1, e.y1, e.x2, e.y2]), eg.map(e => [e.x1, e.y1, e.x2, e.y2])), "取消選取後位置還原");
  shift = 7; G.last("nm-map", "mouseover")({ target: { closest: q => (q === "button.nm-pill, button.nm-ev" ? { dataset: { ent: ANY } } : null) } });
  ok(edgesOf(G).every((e, i) => near(e.y1, eg[i].y1 + 7)), "滑過預覽時也應重新量名稱的位置（否則線會畫在舊的位置上）");
  shift = 0; G.last("nm-map", "mouseleave")(); ok(same(edgesOf(G), eg), "滑鼠離開後位置還原、預覽消失");
  // 選取後線上的字：只標在不碰到任何名稱標籤、也不互相重疊的位置
  hitOn(G, "nm-map", PICK, { ent: HUB });
  const labels = [...G.els["nm-labels"].innerHTML.matchAll(/<text class="nm-elabel" x="([-\d.]+)" y="([-\d.]+)">([^<]*)<\/text>/g)].map(m => ({ x: +m[1], y: +m[2] - 4, t: m[3] }));
  const box = l => ({ x: l.x - l.t.length * 12.5 / 2, y: l.y - 6, w: l.t.length * 12.5, h: 12 });
  const cross = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  const all = DB.entities.map(e => R(e.id)), onFam = eg.filter(e => e.a === HUB || e.b === HUB).map(e => FAM_LABEL[e.fam]);
  ok(labels.length >= 2 && labels.length <= onFam.length && labels.every(l => onFam.includes(l.t)), "選取後應在相連的線上標出關係種類（" + labels.length + "／" + onFam.length + " 條有位置可標）");
  ok(labels.every(l => !all.some(r => cross(box(l), r))), "線上的字不應壓到任何名稱標籤");
  ok(!!firstHd && labels.every(l => !cross(box(l), BAND)), "線上的字不應壓到區塊標題");
  ok(labels.every((l, i) => labels.every((m, j) => i === j || !cross(box(l), box(m)))), "線上的字不應互相重疊");
  ok(!G.isErr(), "幾何情境下不應出錯"); }
// ================= A4. 系統設定「減少動態效果」：捲到名稱標籤時不用平滑捲動 =================
{ const RM = makeCtx({ reduced: true }); RM.boot(); RM.go("#/network");
  const T = DB.entities.find(e => nbOf(e.id).size >= 2), N1 = [...nbOf(T.id)][0];
  hitOn(RM, "nm-map", PICK, { ent: T.id }); hitOn(RM, "nm-panel", PICK, { ent: N1 });
  ok(!RM.isErr() && RM.stats.behaviors[RM.stats.behaviors.length - 1] === "auto", "減少動態效果時，捲到名稱標籤應直接跳過去（不平滑捲動），實際：" + RM.stats.behaviors[RM.stats.behaviors.length - 1]); }

// ================= A5. 有滑鼠的裝置：還沒選取時滑過先預覽；有選取時以選取為準 =================
{ const H = makeCtx({ hover: true }); H.boot(); H.go("#/network");
  const T = DB.entities.find(e => nbOf(e.id).size >= 3), O = DB.entities.find(e => nbOf(e.id).size >= 2 && e.id !== T.id && !nbOf(T.id).has(e.id));
  const pills = pillsOf(H), map = H.els["nm-map"], panel = H.els["nm-panel"], HOV = "button.nm-pill, button.nm-ev";
  const over = (id, data) => H.last(id, "mouseover")({ target: { closest: s => (s === HOV && data ? { dataset: data } : null) } });
  ok(!!T && !!O && !!(map._l.mouseover || []).length && !!(map._l.mouseleave || []).length, "測試前提不成立，或有滑鼠的裝置上沒有掛滑過的監聽");
  over("nm-map", { ent: T.id });
  ok(same(having(pills, "ent", "is-sel"), [T.id]) && same(having(pills, "ent", "is-on"), [...nbOf(T.id)].sort()) && edgesOf(H).some(e => e.on), "還沒選取時，滑過名稱應預覽它的對象與線");
  ok(panel.innerHTML.includes("點一個行為者或事件") && panel.classList.contains("idle") && pills.every(el => el.getAttribute("aria-pressed") === "false"), "滑過只是預覽：右欄不變，也不標成已按下");
  H.last("nm-map", "mouseleave")(); ok(!map.classList.contains("has-focus") && !having(pills, "ent", "is-sel").length, "滑鼠離開後預覽應消失");
  over("nm-tl", { ev: evsOf(T.id)[0].id });
  ok(same(having(marksOf(H), "ev", "is-sel"), [evsOf(T.id)[0].id]) && same(having(pills, "ent", "is-on"), partsOf(evsOf(T.id)[0]).slice().sort()) && !edgesOf(H).some(e => e.on),
     "滑過時間軸的格子應預覽該事件的每個行為者，但不亮任何線（預覽時右欄沒有說明，線會被讀成事件裡的往來）");
  H.last("nm-tl", "mouseleave")();
  hitOn(H, "nm-map", PICK, { ent: O.id }); over("nm-map", { ent: T.id });
  ok(same(having(pills, "ent", "is-sel"), [O.id]) && same(having(pills, "ent", "is-on"), [...nbOf(O.id)].sort()) && panel.innerHTML.includes("<b>" + esc(O.name_zh) + "</b>"),
     "有選取時滑過別的名稱不應改變標示（圖上亮的和右欄寫的要是同一個）");
  H.handlers.keydown({ key: "Escape" });
  ok(same(having(pills, "ent", "is-sel"), [T.id]) && panel.classList.contains("idle"), "滑鼠還停在別的名稱上時按 Esc 取消選取：應回到那個名稱的預覽");
  hitOn(H, "nm-map", PICK, { ent: O.id }); over("nm-map", { ent: T.id }); H.last("nm-map", "mouseleave")(); hitOn(H, "nm-panel", "[data-clear]");
  ok(!map.classList.contains("has-focus") && !having(pills, "ent", "is-sel").length, "滑鼠移到右欄按「清除選取」後，圖上不應殘留任何標示");
  const NH = makeCtx(); NH.boot(); NH.go("#/network");
  ok(!(NH.els["nm-map"]._l.mouseover || []).length, "沒有滑鼠的裝置（觸控）不掛滑過的監聽"); }
// ================= B. 壞資料：集合缺漏、混入 null、與內建屬性同名的 id =================
const B = makeCtx({ mutate(db) {
  db.entities.push(null);
  db.entities[0].claims = (db.entities[0].claims || []).concat([{ source_id: "constructor", about: "x", text: "y" }, null,
    { source_id: db.sources[0].id, about: db.entities[0].name_zh, text: "ς then σ" },
    { source_id: db.sources[0].id, about: db.entities[0].name_zh, text: "ςσσ tail" }]);
  db.entities.push({ id: "no-name" });                       // 只有 id 的記錄
  db.entities[2].name_en = 7;                                // 數字名稱：名稱索引會對每個名稱做字串運算
  db.entities[3].aliases = ["ok", 5, null, { x: 1 }];
  db.sources[1].date = 2024; db.sources[1].title = 99;
  db.entities[0].event_ids = { length: "<em>oops</em>" };   // 不是陣列
  db.entities[1].aliases = "not-an-array";
  db.events = [null, { id: "e1", name_zh: "測試事件", type: "exposure", date: "2026", narratives: ["toString"], participant_ids: ["nope"], source_ids: ["hasOwnProperty"] },
    { id: "e2", name_zh: "數字日期", type: "exposure", date: 2024, period: {}, summary_zh: 5 },     // 數字日期：清單排序會呼叫字串方法
    { id: "e3", name_zh: "數字日期二", type: "exposure", date: 2025, participant_ids: [db.entities[0].id, 9] }];
  delete db.narratives;
} });
B.ctx.console.warn = true;                               // 有整理就會留警告；console.warn 不是函式時不得讓開機失敗
B.boot();
ok(!B.isErr() && B.app.innerHTML.includes("行為者記錄簿"), "集合缺漏或混入 null 時仍應開得起來（即使 console.warn 不是函式）");
{ let msg = ""; const W = makeCtx({ mutate(db) { db.entities[0].name_en = 7; } }); W.ctx.console.warn = (...a) => { msg = a.join(" "); }; W.boot();
  ok(!W.isErr() && /1 處形狀不對/.test(msg), "整理過壞欄位時應在主控台留一筆警告並說明處數，實際：" + msg);
  const Q = makeCtx(); let quiet = true; Q.ctx.console.warn = () => { quiet = false; }; Q.boot();
  ok(quiet, "正式資料不應觸發任何整理警告"); }
ok(!B.els.grid.innerHTML.includes("oops"), "不是陣列的 event_ids 不得進到卡片的 HTML");
B.last("f-q", "input")({ target: { value: "σ" } });
ok(B.els.grid.innerHTML.includes("then <mark>σ</mark>") && !B.els.grid.innerHTML.includes("<mark>ς</mark>"), "片段應標在轉小寫後與查詢詞完全相同的那一處");
B.last("f-q", "input")({ target: { value: "σσ" } });
ok(B.els.grid.innerHTML.includes("ς<mark>σσ</mark> tail"), "被拒絕的那一處之後若有重疊的符合處，仍應標出來");
B.last("f-q", "input")({ target: { value: "" } });
ok(/href="#\/entity\/no-name"[\s\S]{0,400}?>no-name</.test(B.els.grid.innerHTML), "沒有名稱的記錄，卡片應以 id 顯示而不是空白");
B.go("#/entity/no-name"); ok(!B.isErr() && B.app.innerHTML.includes("<h1>no-name</h1>"), "沒有名稱的記錄，檔案頁標題應以 id 顯示");
B.go("#/gallery");
B.go("#/entity/" + B.DB.entities[1].id); ok(!B.isErr(), "欄位型別錯誤（aliases 不是陣列）不應讓檔案頁出錯");
B.go("#/gallery");
ok(count(B.els.grid.innerHTML, /class="card /g) === B.DB.entities.length && B.DB.entities.every(Boolean), "null 行為者應被濾掉、其餘照常顯示");
for (const h of ["#/events", "#/event/e1", "#/event/e2", "#/event/e3", "#/narratives", "#/sources", "#/network", "#/about",
                 "#/entity/" + B.DB.entities[0].id, "#/entity/" + B.DB.entities[2].id, "#/entity/" + B.DB.entities[3].id]) {
  B.go(h);
  ok(!B.isErr(), "壞資料下此頁不應出錯：" + h); }
B.go("#/network");
for (const id of [B.DB.entities[0].id, "no-name"]) { hitOn(B, "nm-map", PICK, { ent: id });
  ok(!B.isErr() && B.els["nm-panel"].innerHTML.includes('href="#/entity/' + id + '"'), "壞資料下在關聯全貌圖選取行為者不應出錯：" + id); }
hitOn(B, "nm-tl", PICK, { ev: "e3" });
ok(!B.isErr() && B.els["nm-panel"].innerHTML.includes("數字日期二") && B.els["nm-panel"].innerHTML.includes('data-ent="' + B.DB.entities[0].id + '"'), "壞資料下選取事件不應出錯，且只列出名冊裡有的參與者");
{ const U = makeCtx({ mutate(db) { db.entities[0].category = "zzz-cat";
    db.entities[1].related = [{ target_id: db.entities[0].id, relation: "constructor", note: "n1" }, { target_id: db.entities[0].id, relation: "toString" }, { target_id: "nope", relation: "runs" }];
    db.entities[2].role = "constructor"; db.entities[2].category = "__proto__"; db.entities[2].origin = "toString";       // 與物件內建屬性同名的值
    db.events[0].participant_ids = [db.entities[2].id, db.entities[0].id]; db.events[0].type = "valueOf";
    db.events[1].date = ""; } });
  U.boot(); U.go("#/network");
  const sec = U.app.innerHTML.split('<details class="nm-grp').slice(1).find(s => s.includes(' id="nm-g-other"')) || "";
  ok(!U.isErr() && sec.includes('data-ent="' + U.DB.entities[0].id + '"') && count(U.app.innerHTML, /<button type="button" class="nm-pill/g) === U.DB.entities.length,
     "類別不在已知清單裡的行為者應歸到「其他」區，不可從圖上消失");
  hitOn(U, "nm-map", PICK, { ent: U.DB.entities[1].id }); const ph = U.els["nm-panel"].innerHTML;
  ok(!U.isErr() && !/native code|function /.test(ph) && count(ph, /<span class="nm-rl">constructor<\/span>/g) === 1 && ph.includes("登錄備註：n1") && count(ph, /<span class="nm-rl">toString<\/span>/g) === 1
     && !ph.includes("nope"), "不認得的關係種類應原樣顯示（兩筆各出現一次，不可取到物件的內建屬性），指向不存在對象的關係略過");
  const odd = U.DB.entities[2], bad = x => /native code|function |\[object /.test(x);
  ok(sec.includes('data-ent="' + odd.id + '"') && !bad(U.app.innerHTML), "類別、角色與內建屬性同名的行為者應歸到「其他」區，頁面不可印出物件的內建屬性");
  hitOn(U, "nm-map", PICK, { ent: odd.id });
  ok(!U.isErr() && !bad(U.els["nm-panel"].innerHTML) && U.els["nm-panel"].innerHTML.includes("未分類（本站分類）· __proto__ · toString"), "與內建屬性同名的角色／類別／所在地應原樣顯示或標未分類：" + U.els["nm-panel"].innerHTML.slice(0, 160).replace(/\s+/g, " "));
  hitOn(U, "nm-tl", PICK, { ev: U.DB.events[0].id }); const eh = U.els["nm-panel"].innerHTML;
  ok(!U.isErr() && !bad(eh) && same([...eh.matchAll(/<li class="nm-part"><button type="button" class="nm-lb" data-ent="([^"]+)"/g)].map(m => m[1]).sort(), [U.DB.entities[0].id, odd.id].sort()) && eh.includes(" · valueOf<"),
     "角色不在三種之內的參與者仍要列在事件的名單上（不可從名單消失），事件類型不認得時原樣顯示");
  ok(new RegExp('<span class="y">不明</span><div class="nm-ms"><button type="button" class="nm-ev[^"]*" data-ev="' + U.DB.events[1].id + '"').test(U.app.innerHTML), "沒有年份的事件應列在時間軸的「不明」那一列，不可消失"); }
// ================= K. 離開關聯全貌圖之後：它登記的按鍵處理與大小監聽都不該再動作 =================
{ const K = makeCtx(); K.boot(); K.go("#/network");
  const T = DB.entities.find(e => nbOf(e.id).size >= 2);
  hitOn(K, "nm-map", PICK, { ent: T.id });
  const oldPanel = K.els["nm-panel"], oldSvg = K.els["nm-edges"], oldMap = K.els["nm-map"];
  ok(oldMap.isConnected === true && oldPanel.innerHTML.includes("<b>" + esc(T.name_zh) + "</b>"), "測試前提不成立：離開前圖在文件裡、右欄顯示選取的行為者");
  K.go("#/gallery");
  ok(oldMap.isConnected === false && K.els["nm-map"] === undefined, "假 DOM 的前提：換頁後舊頁的元素已不在文件裡");
  const stalePanel = oldPanel.innerHTML; oldSvg.innerHTML = "MARK";
  K.handlers.keydown({ key: "Escape" });
  ok(!K.isErr() && oldPanel.innerHTML === stalePanel, "離開關聯全貌圖後按 Esc 不應再觸發它的處理");
  K.resize();
  ok(!K.isErr() && oldSvg.innerHTML === "MARK" && K.app.innerHTML.includes("行為者記錄簿"), "離開關聯全貌圖後，它的大小監聽不應再重算、更不應動到新的一頁");
  ok(K.missing.size === 0, "離開後不應再去取那一頁的元素 id：" + [...K.missing].join(", ")); }
B.go("#/events");
ok(same([...B.els["ev-list"].innerHTML.matchAll(/href="#\/event\/([^"]+)"/g)].map(m => m[1]), ["e1", "e3", "e2"]), "數字日期應當成字串處理並照常排序");
B.go("#/event/e2");
ok(B.app.innerHTML.includes("時間：2024") && !B.app.innerHTML.includes("[object Object]"), "型別不對的 period 不得以 [object Object] 顯示");
for (const e of B.DB.entities.filter(e => (e.claims || []).length).slice(0, 12)) { B.go("#/entity/" + e.id);
  ok(!B.isErr(), "別的記錄的名稱型別不對，不應讓有宣稱的檔案頁出錯：" + e.id); }

// ================= C. 行為者清單為空／資料檔沒載到：要講出來 =================
for (const [label, bad] of [["空陣列", []], ["全是 null", [null, null]], ["項目是陣列", [[]]], ["項目沒有 id", [{ name_zh: "x" }]]]) {
  const C = makeCtx({ mutate(db) { db.entities = bad; } });
  C.boot();
  ok(C.app.innerHTML.includes('role="alert"') && C.app.innerHTML.includes("頁面啟動時發生錯誤") && C.app.innerHTML.includes("重新載入"),
     "行為者清單無有效項目（" + label + "）時應顯示啟動錯誤與重新載入鈕，不可靜靜顯示一本空記錄簿");
}
const D = makeCtx({ skipDb: true });
D.boot();
ok(D.app.innerHTML.includes('role="alert"') && D.app.innerHTML.includes("資料沒有載入成功"), "資料檔沒載到時應顯示載入失敗訊息");

console.log(JSON.stringify({ checks, fails: fails.slice(0, 14), nFails: fails.length,
  pages: DB.entities.length + DB.events.length + DB.narratives.length }));
"""

tmpdir = pathlib.Path(tempfile.mkdtemp())
try:
    js = tmpdir / "smoke.js"
    js.write_text(NODE, encoding="utf-8")
    out = subprocess.run(["node", str(js), str(root / "index.html"), str(root / "data" / "db.js")],
                         capture_output=True, text=True)
finally:
    shutil.rmtree(tmpdir, ignore_errors=True)
print("前端冒煙測試（真實資料逐頁渲染）")
if out.returncode != 0:
    print("✗ node 執行失敗：", (out.stderr or out.stdout)[-1200:]); raise SystemExit(1)
res = json.loads(out.stdout.strip().splitlines()[-1])
print(f"  走訪 {res['pages']} 個詳細頁＋清單頁、手機寬度、減少動態與三份壞資料，共 {res['checks']} 項檢查")
if res["nFails"]:
    print(f"✗ {res['nFails']} 項失敗："); [print("   -", f) for f in res["fails"]]; raise SystemExit(1)
print("✓ 通過")
