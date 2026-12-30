#!/usr/bin/env python3
"""前端冒煙測試：用真實的 data/db.js 把 index.html 的每一頁都渲染一遍，任何一頁丟例外就失敗。

index.html 是單檔、無 build 的前端，原本沒有任何自動檢查：語法錯誤或某一筆資料讓渲染丟例外，
要等讀者打開頁面才知道。這支測試在 node 裡用極簡的假 DOM 執行整份腳本，走真正的載入路徑
（script.onload → bootNetWeaver → route），逐一走訪：記錄簿、每個行為者、事件清單、每個事件、
敘事清單、每個敘事、來源、關聯圖、關於，並實際觸發搜尋、篩選、頁內目錄、展開收合、角色篩選、
關聯圖動畫；另外用三份壞資料驗證「開得起來」與「該講出來的錯誤有講」。

假 DOM 的紀律（否則檢查會變成永遠通過）：
  · getElementById 要的 id 必須真的出現在靜態 HTML 或目前渲染出的 HTML 裡，否則記為缺漏並失敗。
  · 載入器建立的 <script> 必須指向 data/db.js。
  · 每個清單頁都驗自己的標題，不只驗「沒有錯誤頁」。
  · 測試前提（資料裡要有某種樣本）不成立時明確失敗，不靜默跳過。
  · 同一份 HTML 查到的是同一批假元素（狀態與監聽器會留著），元素內的 querySelector 真的去比對該節的 HTML；
    只驗「沒出錯」或「呼叫過」會放過被停用、選錯元素、算出常數的功能，所以互動一律驗結果。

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
  const els = {}, handlers = {}, missing = new Set(), rafQ = [], queried = {}, appended = [], nsEls = [];
  const stats = { focus: 0, scroll: 0, transform: 0, tvals: new Set(), scrolled: [], focused: [], back: 0, cardFocus: null };   // 實際發生的動作——只驗「沒出錯」會放過被停用的功能
  const selCache = {};
  let lastScript = null;
  function makeEl() {
    const cls = new Set();                              // 真的會記住 class：選取、展開這類狀態才驗得到
    return { innerHTML: "", textContent: "", value: "", checked: false, open: false, src: "", dataset: {}, style: {}, _l: {}, _attrs: {}, _cls: cls, firstChild: null,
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
      focus() { stats.focus++; if (this.dataset.card) stats.cardFocus = this.dataset.card; },
      scrollIntoView() { stats.scroll++; stats.scrolled.push(this._id || null); }, getBoundingClientRect() { return Object.assign({ left: 0, top: 0, width: 900, height: 600 }, opts.rect || {}); },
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
      : sel === "a.card" ? mk(/<a class="card [^"]*" href="#\/entity\/([^"]+)"/g, "card") : [];
    selCache[sel] = { markup, list }; queried[sel] = list;
    return list;
  }
  const ctx = {
    console: { log() {}, warn() {}, error() {} }, setTimeout, clearTimeout,
    location: { hash: "", reload() {} },
    requestAnimationFrame(cb) { rafQ.push(cb); return rafQ.length; },
    document: {
      title: "", head: Object.assign(makeEl(), { appendChild(c) { appended.push(c); return c; } }),
      getElementById(id) {
        if (!staticIds.has(id) && !Object.values(els).some(e => e.innerHTML.includes('id="' + id + '"'))) missing.add(id);
        return els[id] || (els[id] = Object.assign(makeEl(), { _id: id }));
      },
      querySelector() { return makeEl(); },
      querySelectorAll(sel) { return bySelector(els.app ? els.app.innerHTML : "", sel); },
      createElement(tag) { const e = makeEl(); if (tag === "script") lastScript = e; return e; },
      createElementNS(ns, tag) { const e = makeEl(); e._tag = tag; nsEls.push(e); return e; },
    },
    scrollTo() {}, addEventListener(t, fn) { handlers[t] = fn; },
    history: { length: 2, back() { stats.back++; } },
    // opts.narrow＝手機寬度；opts.reduced＝系統設定「減少動態效果」
    matchMedia(q) { return { matches: (!!opts.narrow && /max-width/.test(q)) || (!!opts.reduced && /reduced-motion/.test(q)) }; },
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
    // 換頁＝整頁重繪：頁內元素是新的，舊的監聽器、class、屬性都不該留著（#app 與靜態元素除外）
    go(hash) { nsEls.length = 0;
      for (const id in els) if (!staticIds.has(id)) { els[id]._l = {}; els[id]._cls.clear(); els[id]._attrs = {}; }
      ctx.location.hash = hash; handlers.hashchange(); },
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
// 期望值一律由資料推得：頁面該列出的連結，一個都不能少
for (const e of DB.entities) { P.go("#/entity/" + e.id); const h = app.innerHTML;
  ok(!P.isErr() && h.includes("<h1>" + esc(e.name_zh) + "</h1>"), "行為者頁出錯或標題不對：" + e.id);
  ok(P.ctx.document.title.startsWith(e.name_zh + "｜"), "行為者頁分頁標題不對：" + e.id);
  ok((e.event_ids || []).every(id => h.includes('href="#/event/' + id + '"')), "行為者頁應列出它的每個事件：" + e.id);
  ok((e.related || []).every(r => h.includes('href="#/entity/' + r.target_id + '"')), "行為者頁應列出每個關聯實體：" + e.id);
  ok(count(h, /<div class="claim k-/g) === (e.claims || []).length, "行為者頁的宣稱數應等於資料（" + (e.claims || []).length + "）：" + e.id);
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
const t0 = P.stats.transform; P.stats.tvals.clear();
P.go("#/network");
ok(P.stats.transform > t0 && P.pending() > 0, "關聯圖建好就應先畫出初始位置，並排入動畫");
const tInit = P.stats.tvals.size;
P.flush(3);                                         // 跑幾格動畫：tick 丟例外要抓得到
ok(tInit >= 10 && P.stats.tvals.size >= tInit * 2, "動畫每一格都應讓節點移動（初始 " + tInit + " 個位置，三格後 " + P.stats.tvals.size + "）");
ok(!P.isErr() && app.innerHTML.includes("<h1>關聯網絡"), "關聯圖出錯或缺標題");
ok(P.stats.transform > t0, "關聯圖動畫應更新節點位置（tick 沒有在跑）");
const tv = [...P.stats.tvals], NUM = "-?\\d+(?:\\.\\d+)?(?:e[-+]?\\d+)?";
ok(tv.length >= 10 && tv.every(v => new RegExp("^translate\\(" + NUM + "," + NUM + "\\)$").test(v)),
   "關聯圖節點位置應是各不相同的有限座標，實際 " + tv.length + " 種：" + tv.slice(0, 3).join(" "));
{ // 圖與清單用同一份「明確關係」；節點依資料順序建立
  const ENT = Object.create(null); DB.entities.forEach(e => { ENT[e.id] = e; });
  const rels = []; DB.entities.forEach(e => e.related.forEach(r => { if (ENT[r.target_id] && r.target_id !== e.id) rels.push([e.id, r.target_id]); }));
  const inGraph = new Set(rels.flat()), ents = DB.entities.filter(e => inGraph.has(e.id));
  const nodesOf = () => P.ns().filter(e => e._tag === "g" && /(^| )net-node( |$)/.test(e.getAttribute("class") || ""));
  let gs = nodesOf();
  const svg = els["net-svg"], panel = els["net-panel"];
  ok(svg.getAttribute("viewBox") === "0 0 900 600", "畫布應以 svg 的實際大小為座標（假 DOM 回報 900×600），實際：" + svg.getAttribute("viewBox"));
  ok(gs.length === ents.length && gs.every((g, i) => g.getAttribute("class").split(" ").includes(ents[i].role)), "節點數應等於有明確關係的行為者數，且各帶角色 class");
  const hits = P.ns().filter(e => e._tag === "circle" && e.getAttribute("class") === "hit");
  ok(hits.length === ents.length && hits.every(c => +c.getAttribute("r") >= 22), "每個節點應有半徑至少 22px 的觸控範圍（直徑 44px）");
  ok(same([...app.innerHTML.matchAll(/<div class="nl-row"><a href="#\/entity\/([^"]+)">[^<]*<\/a>\s*<span class="rel-label">[^<]*<\/span><a href="#\/entity\/([^"]+)">/g)].map(m => [m[1], m[2]]), rels)
     && app.innerHTML.includes("以清單檢視全部 " + rels.length + " 條明確關係"), "圖下方的清單應列出每一條明確關係（鍵盤與螢幕閱讀器的替代途徑）");
  ok(/<svg id="net-svg" role="img" aria-label="[^"]*\d+ 個行為者[^"]*清單[^"]*"/.test(app.innerHTML), "關聯圖應有文字說明，並指出下方有清單");
  // 選取：點一下只選取並列出關係；點空白處取消；再點一次才開啟檔案
  const k = ents.findIndex(e => e.related.filter(r => ENT[r.target_id] && r.target_id !== e.id).length >= 2), target = ents[k];
  const nOut = target.related.filter(r => ENT[r.target_id] && r.target_id !== target.id).length;
  const nIn = DB.entities.reduce((n, o) => n + (o.id === target.id ? 0 : o.related.filter(r => r.target_id === target.id).length), 0);
  const nbs = new Set(rels.filter(r => r.includes(target.id)).map(r => r[0] === target.id ? r[1] : r[0]));
  ok(k >= 0 && nIn > 0, "測試前提不成立：要有一個同時有去向與來向關係的行為者");
  P.ctx.location.hash = "#/network";
  gs[k]._l.click[0]({ stopPropagation() {} });
  ok(gs[k].classList.contains("sel") && svg.classList.contains("has-sel") && gs.filter(g => g.classList.contains("sel")).length === 1, "點一下節點應選取它");
  ok(gs.filter(g => g.classList.contains("nb")).length === nbs.size && [...nbs].every(id => gs[ents.findIndex(e => e.id === id)].classList.contains("nb")), "選取時應亮出每個有明確關係的鄰居");
  ok(panel.innerHTML.includes('href="#/entity/' + target.id + '"') && panel.innerHTML.includes(">" + esc(target.name_zh) + "<") && count(panel.innerHTML, /<li>/g) === nOut + nIn,
     "選取後面板應有檔案連結，並列出它的每一條關係（去向 " + nOut + "＋來向 " + nIn + "），實際 " + count(panel.innerHTML, /<li>/g));
  ok(P.ctx.location.hash === "#/network", "第一次點節點只選取，不離開關聯圖");
  P.last("net-svg", "click")();
  ok(!gs[k].classList.contains("sel") && !svg.classList.contains("has-sel") && panel.innerHTML.includes("點一下節點"), "點空白處應取消選取");
  gs[k]._l.click[0]({}); gs[k]._l.click[0]({});
  ok(P.ctx.location.hash === "#/entity/" + target.id, "再點一次同一個節點應開啟它的檔案");
  P.go("#/network?focus=" + encodeURIComponent(target.id)); gs = nodesOf();
  ok(panel.innerHTML.includes('href="#/entity/' + target.id + '"') && gs[k].classList.contains("sel"), "#/network?focus=<id> 應直接選取該節點");
  P.go("#/network?focus=no-such-id"); ok(!P.isErr() && panel.innerHTML.includes("點一下節點"), "focus 指向不在圖上的 id 時不應出錯，也不選取");
  P.go("#/network?focus=%E0%A4%A"); ok(!P.isErr(), "focus 參數解不開時不應出錯");
  // 跑到停：不重疊、都在畫布內
  P.go("#/network"); gs = nodesOf(); P.flush(700);
  const pos = gs.map(g => (g.getAttribute("transform") || "").match(/translate\(([-\d.e]+),([-\d.e]+)\)/)).map(m => m && [+m[1], +m[2]]);
  const rad = ents.map(e => 8 + Math.min(10, e.event_ids.length * 2.4));
  let overlap = 0;
  if (pos.every(Boolean)) for (let i = 0; i < pos.length; i++) for (let j = i + 1; j < pos.length; j++)
    if (Math.hypot(pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]) < rad[i] + rad[j]) overlap++;
  ok(P.pending() === 0, "動畫應在有限步數內停止");
  ok(pos.every(Boolean) && overlap === 0 && pos.every((p, i) => p[0] >= rad[i] && p[0] <= 900 - rad[i] && p[1] >= rad[i] && p[1] <= 600 - rad[i]),
     "穩定後節點不應重疊，且整顆都在畫布內（重疊 " + overlap + " 對）");
}
P.go("#/about");
ok(!P.isErr() && app.innerHTML.includes("關於 NetWeaver") && app.innerHTML.includes("如何閱讀本站"), "關於頁出錯或缺圖例");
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
  // 手機大小的畫布（345×560）：節點比桌面擠得多，防重疊在這裡才看得出有沒有作用
  N.go("#/network");
  const gs = N.ns().filter(e => e._tag === "g" && /(^| )net-node( |$)/.test(e.getAttribute("class") || ""));
  const inG = new Set(); DB.entities.forEach(e => e.related.forEach(r => { if (r.target_id !== e.id && DB.entities.some(x => x.id === r.target_id)) { inG.add(e.id); inG.add(r.target_id); } }));
  const rad = DB.entities.filter(e => inG.has(e.id)).map(e => 8 + Math.min(10, e.event_ids.length * 2.4));
  N.flush(700);
  const pos = gs.map(g => (g.getAttribute("transform") || "").match(/translate\(([-\d.e]+),([-\d.e]+)\)/)).map(m => m && [+m[1], +m[2]]);
  let overlap = 0;
  if (pos.every(Boolean)) for (let i = 0; i < pos.length; i++) for (let j = i + 1; j < pos.length; j++)
    if (Math.hypot(pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]) < rad[i] + rad[j]) overlap++;
  ok(!N.isErr() && N.els["net-svg"].getAttribute("viewBox") === "0 0 345 560" && N.pending() === 0, "窄螢幕的關聯圖應以手機畫布大小為座標，並在有限步數內停止");
  ok(gs.length === rad.length && pos.every(Boolean) && overlap === 0 && pos.every((p, i) => p[0] >= rad[i] && p[0] <= 345 - rad[i] && p[1] >= rad[i] && p[1] <= 560 - rad[i]),
     "手機畫布上穩定後節點不應重疊，且整顆都在畫布內（重疊 " + overlap + " 對）"); }
// ================= A3. 系統設定「減少動態效果」：關聯圖不播動畫 =================
{ const RM = makeCtx({ reduced: true }); RM.boot(); RM.stats.tvals.clear(); RM.go("#/network");
  const n = RM.ns().filter(e => e._tag === "g" && /net-node/.test(e.getAttribute("class") || "")).length;
  ok(!RM.isErr() && RM.pending() === 0, "減少動態效果時不應排入任何動畫");
  ok(n > 10 && RM.stats.tvals.size > n * 1.5, "減少動態效果時應直接算到穩定並畫出最後位置（不是停在初始位置）：節點 " + n + "、不同位置 " + RM.stats.tvals.size); }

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
  B.go(h); if (h === "#/network") B.flush(2);
  ok(!B.isErr(), "壞資料下此頁不應出錯：" + h); }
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
