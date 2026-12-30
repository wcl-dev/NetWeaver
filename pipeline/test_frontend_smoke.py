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
  const els = {}, handlers = {}, missing = new Set(), rafQ = [], queried = {}, appended = [];
  const stats = { focus: 0, scroll: 0, transform: 0, tvals: new Set(), scrolled: [], focused: [] };   // 實際發生的動作——只驗「沒出錯」會放過被停用的功能
  const selCache = {};
  let lastScript = null;
  function makeEl() {
    return { innerHTML: "", textContent: "", value: "", checked: false, open: false, src: "", dataset: {}, style: {}, _l: {}, firstChild: null,
      classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
      addEventListener(t, fn) { (this._l[t] = this._l[t] || []).push(fn); }, removeEventListener() {},
      setAttribute(k, v) { if (k === "transform") { stats.transform++; stats.tvals.add(String(v)); } }, getAttribute() { return null; },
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
      focus() { stats.focus++; }, scrollIntoView() { stats.scroll++; stats.scrolled.push(this._id || null); }, getBoundingClientRect() { return { left: 0, top: 0, width: 900, height: 600 }; },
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
      : sel === "#f-role button" ? mk(/data-role="([^"]+)"/g, "role") : [];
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
      createElementNS() { return makeEl(); },
    },
    scrollTo() {}, addEventListener(t, fn) { handlers[t] = fn; },
    matchMedia() { return { matches: false }; },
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
    go(hash) { ctx.location.hash = hash; handlers.hashchange(); },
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
  ok(same(secs, toc), "頁內目錄的項目應與頁面上的各節一一對應：" + e.id + "｜節 " + secs + "｜目錄 " + toc); }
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
ok(DB.entities.every(e => cardOf[e.id] && cardOf[e.id].includes(">" + esc(e.name_zh) + "<") && cardOf[e.id].includes("⊙ " + (e.event_ids || []).length + " 事件")),
   "每張卡片應顯示該行為者的名稱與事件數");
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
P.go("#/network"); P.flush(3);                      // 跑幾格動畫：tick 丟例外要抓得到
ok(!P.isErr() && app.innerHTML.includes("<h1>關聯網絡"), "關聯圖出錯或缺標題");
ok(P.stats.transform > t0, "關聯圖動畫應更新節點位置（tick 沒有在跑）");
const tv = [...P.stats.tvals], NUM = "-?\\d+(?:\\.\\d+)?(?:e[-+]?\\d+)?";
ok(tv.length >= 10 && tv.every(v => new RegExp("^translate\\(" + NUM + "," + NUM + "\\)$").test(v)),
   "關聯圖節點位置應是各不相同的有限座標，實際 " + tv.length + " 種：" + tv.slice(0, 3).join(" "));
P.go("#/about");
ok(!P.isErr() && app.innerHTML.includes("關於 NetWeaver") && app.innerHTML.includes("如何閱讀本站"), "關於頁出錯或缺圖例");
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
print(f"  走訪 {res['pages']} 個詳細頁＋清單頁與三份壞資料，共 {res['checks']} 項檢查")
if res["nFails"]:
    print(f"✗ {res['nFails']} 項失敗："); [print("   -", f) for f in res["fails"]]; raise SystemExit(1)
print("✓ 通過")
