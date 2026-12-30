#!/usr/bin/env python3
"""前端冒煙測試：用真實的 data/db.js 把 index.html 的每一頁都渲染一遍，任何一頁丟例外就失敗。

index.html 是單檔、無 build 的前端，原本沒有任何自動檢查：語法錯誤或某一筆資料讓渲染丟例外，
要等讀者打開頁面才知道。這支測試在 node 裡用極簡的假 DOM 執行整份腳本，走真正的載入路徑
（script.onload → bootNetWeaver → route），逐一走訪：記錄簿、每個行為者、事件清單、每個事件、
敘事清單、每個敘事、來源、關聯圖、關於，以及找不到頁面與資料毀損時的錯誤頁。

它只驗「不丟例外、該出現的名稱有出現、搜尋與篩選的結果合理」，不驗版面。
用法：python3 pipeline/test_frontend_smoke.py（exit 0＝過）
"""
import pathlib, subprocess, tempfile

root = pathlib.Path(__file__).resolve().parent.parent

NODE = r"""
const fs = require("fs"), vm = require("vm");
const [htmlPath, dbPath] = process.argv.slice(2);
const html = fs.readFileSync(htmlPath, "utf8");
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).sort((a, b) => b.length - a.length)[0];

// ---- 極簡假 DOM：只實作前端用到的介面 ----
function makeEl() {
  return { innerHTML: "", textContent: "", value: "", checked: false, open: false, dataset: {}, style: {}, _l: {}, firstChild: null,
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    addEventListener(t, fn) { (this._l[t] = this._l[t] || []).push(fn); }, removeEventListener() {},
    setAttribute() {}, getAttribute() { return null; }, appendChild(c) { return c; }, removeChild() {},
    querySelector() { return makeEl(); }, querySelectorAll() { return []; }, focus() {}, scrollIntoView() {},
    getBoundingClientRect() { return { left: 0, top: 0, width: 900, height: 600 }; }, setPointerCapture() {} };
}
const els = {}, handlers = {}; let lastScript = null;
const ctx = {
  console: { log() {}, warn() {}, error() {} }, setTimeout, clearTimeout,
  location: { hash: "", reload() {} },
  requestAnimationFrame() { return 0; },
  document: {
    title: "", head: makeEl(),
    getElementById(id) { return els[id] || (els[id] = makeEl()); },
    querySelector() { return makeEl(); }, querySelectorAll() { return []; },
    createElement(tag) { const e = makeEl(); if (tag === "script") lastScript = e; return e; },
    createElementNS() { return makeEl(); },
  },
  scrollTo() {}, addEventListener(t, fn) { handlers[t] = fn; },
  matchMedia() { return { matches: false }; },
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(dbPath, "utf8"), ctx);
vm.runInContext(script, ctx);                       // 定義 bootNetWeaver 並跑載入器
const app = els.app, DB = ctx.NETWEAVER_DB;

const fails = []; let checks = 0;
const ok = (cond, msg) => { checks++; if (!cond) fails.push(msg); };
const esc = s => String(s == null ? "" : s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const isErr = () => app.innerHTML.includes('role="alert"');
const go = hash => { ctx.location.hash = hash; handlers.hashchange(); };

// 1. 載入中 → 開機
ok(app.innerHTML.includes("載入資料中"), "載入器應先放上「載入資料中…」");
ok(lastScript && typeof lastScript.onload === "function", "載入器應建立 script 並掛 onload");
lastScript.onload();
ok(!isErr() && app.innerHTML.includes("行為者記錄簿"), "開機後應顯示記錄簿");
ok(typeof handlers.hashchange === "function", "應註冊 hashchange");

// 2. 每個行為者／事件／敘事
for (const e of DB.entities) { go("#/entity/" + e.id);
  ok(!isErr() && app.innerHTML.includes(esc(e.name_zh)), "行為者頁出錯或缺名稱：" + e.id);
  ok(ctx.document.title.startsWith(e.name_zh + "｜"), "行為者頁分頁標題不對：" + e.id); }
for (const ev of DB.events) { go("#/event/" + ev.id);
  ok(!isErr() && app.innerHTML.includes(esc(ev.name_zh)), "事件頁出錯或缺名稱：" + ev.id); }
for (const n of DB.narratives) { go("#/narrative/" + n.id);
  ok(!isErr() && app.innerHTML.includes(esc(n.name_zh)), "敘事頁出錯或缺名稱：" + n.id); }

// 3. 清單頁
go("#/gallery"); ok(!isErr(), "記錄簿出錯");
ok((els.grid.innerHTML.match(/class="card /g) || []).length === DB.entities.length, "記錄簿卡片數應等於行為者數");
ok(!els.grid.innerHTML.includes("宣稱中提到"), "沒有搜尋時卡片不應出現命中片段");
go("#/events"); ok(!isErr(), "事件清單出錯");
ok((els["ev-list"].innerHTML.match(/class="link-row"/g) || []).length === DB.events.length, "事件清單列數應等於事件數");
go("#/narratives"); ok(!isErr(), "敘事清單出錯");
ok((app.innerHTML.match(/href="#\/narrative\//g) || []).length === DB.narratives.length, "敘事清單應列出每個敘事恰一次");
go("#/sources"); ok(!isErr(), "來源清單出錯");
ok((els["src-list"].innerHTML.match(/<details class="src-block"/g) || []).length === DB.sources.length, "來源清單列數應等於來源數");
go("#/network"); ok(!isErr(), "關聯圖出錯");
go("#/about"); ok(!isErr() && app.innerHTML.includes("如何閱讀本站"), "關於頁出錯或缺圖例");
ok(ctx.document.title.startsWith("關於｜"), "關於頁分頁標題不對");

// 4. 搜尋與篩選（用資料自己推期望值，不寫死數字）
const last = (id, t) => els[id]._l[t][els[id]._l[t].length - 1];
const withClaim = DB.entities.find(e => (e.claims || []).some(c => /GNews\.cz/.test(c.text || "")));
go("#/gallery");
if (withClaim) {
  last("f-q", "input")({ target: { value: "GNews.cz" } });
  ok(els.grid.innerHTML.includes('href="#/entity/' + withClaim.id + '"'), "搜尋只在宣稱裡的詞應找得到該行為者");
  ok(els.grid.innerHTML.includes("宣稱中提到") && els.grid.innerHTML.includes("<mark>"), "只在宣稱命中時應顯示命中片段");
}
last("f-q", "input")({ target: { value: "zzz-no-such-term" } });
ok(els.grid.innerHTML.includes("沒有符合條件的行為者") && els["f-count"].textContent.startsWith("0 /"), "查無結果應顯示空狀態");
const evHit = DB.events.find(ev => /Taiwan Gossip Net/.test(ev.summary_zh || ""));
if (evHit) {
  last("f-q", "input")({ target: { value: "Taiwan Gossip Net" } });
  ok(els["f-also"].innerHTML.includes("個事件符合"), "事件裡有結果時應指路到事件清單");
  go("#/events"); last("ev-q", "input")({ target: { value: "Taiwan Gossip Net" } });
  ok(els["ev-list"].innerHTML.includes('href="#/event/' + evHit.id + '"'), "事件搜尋應找得到該事件");
  last("ev-q", "input")({ target: { value: "" } });
}
go("#/gallery"); last("f-q", "input")({ target: { value: "" } });
go("#/events");
const y = String(DB.events[0].date || "").slice(0, 4);
last("ev-year", "change")({ target: { value: y } });
ok((els["ev-list"].innerHTML.match(/class="link-row"/g) || []).length === DB.events.filter(ev => String(ev.date || "").startsWith(y)).length, "年份篩選的列數不對");
last("ev-year", "change")({ target: { value: "all" } });

// 5. 找不到頁面／資料毀損
go("#/nope"); ok(app.innerHTML.includes("找不到頁面"), "未知路由應顯示找不到頁面");
go("#/entity/does-not-exist"); ok(app.innerHTML.includes("找不到此行為者"), "未知行為者應顯示找不到");
const victim = DB.entities[0], keep = victim.claims;
go("#/entity/" + DB.entities[1].id);
victim.claims = "oops"; go("#/entity/" + victim.id);
ok(isErr() && !app.innerHTML.includes(esc(DB.entities[1].name_zh)), "渲染丟例外時應顯示錯誤頁，且不殘留上一頁內容");
victim.claims = [{ source_id: "x" }]; go("#/entity/" + victim.id);
ok(!isErr() && app.innerHTML.includes(esc(victim.name_zh)), "宣稱缺 text 不應讓頁面出錯");
victim.claims = keep;

console.log(JSON.stringify({ checks, fails: fails.slice(0, 12), nFails: fails.length,
  pages: DB.entities.length + DB.events.length + DB.narratives.length }));
"""

tmp = pathlib.Path(tempfile.mkdtemp()) / "smoke.js"
tmp.write_text(NODE, encoding="utf-8")
out = subprocess.run(["node", str(tmp), str(root / "index.html"), str(root / "data" / "db.js")],
                     capture_output=True, text=True)
print("前端冒煙測試（真實資料逐頁渲染）")
if out.returncode != 0:
    print("✗ node 執行失敗：", (out.stderr or out.stdout)[-900:]); raise SystemExit(1)
import json
res = json.loads(out.stdout.strip().splitlines()[-1])
print(f"  走訪 {res['pages']} 個詳細頁＋清單頁，共 {res['checks']} 項檢查")
if res["nFails"]:
    print(f"✗ {res['nFails']} 項失敗："); [print("   -", f) for f in res["fails"]]; raise SystemExit(1)
print("✓ 通過")
