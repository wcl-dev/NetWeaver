#!/usr/bin/env python3
"""檢查「前端冒煙測試」本身有沒有效：故意把 index.html 改壞，確認 pipeline/test_frontend_smoke.py 會失敗。

冒煙測試跑在假 DOM 上，很容易寫出「功能壞了也會過」的檢查（只驗沒出錯、只驗呼叫過、拿到全新的假元素…）。
這支腳本把一批已知會傷到讀者的改壞方式（MUT）逐一套到 index.html 的暫存副本上，各跑一次冒煙測試：
每一種都必須讓測試失敗。**不改動 repo 裡的任何檔案**，暫存副本用完即刪。

何時跑：改了 pipeline/test_frontend_smoke.py，或改了 index.html 裡 MUT 引用到的程式碼之後。手動執行，CI 不跑
（約一分鐘；而且 MUT 用字串替換，前端改寫後要跟著更新——找不到要替換的字串會算失敗，提醒你更新）。
新增前端功能時，在 MUT 加一條「把它改壞」的替換，先確認冒煙測試抓得到。

用法：python3 scripts/mutate_frontend_smoke.py（exit 0＝每一種都被抓到）
"""
import pathlib, shutil, subprocess, sys, tempfile
REPO = pathlib.Path(__file__).resolve().parent.parent; src = (REPO / "index.html").read_text(encoding="utf-8")
T = 'setAttribute("transform", `translate(${n.x},${n.y})`)'
MUT = {
 # --- 載入與開機 ---
 "沒把 script 掛上頁面": ('  document.head.appendChild(s);', '  /* removed */'),
 "載入網址寫錯": ('s.src = "data/db.js?t=" + Date.now();', 's.src = "missing.js?t=" + Date.now();'),
 "拿掉空清單檢查": ('  if (!DB.entities.length) throw new Error("NETWEAVER_DB.entities 不存在或沒有任何有效的行為者");', '  /* no check */'),
 "拿掉名稱備援": ('x.name_zh = (x.name_en && x.name_en.trim()) ? x.name_en : x.id; nFixed++; });', 'nFixed++; });'),
 "字串欄位不整理": ('S.str.forEach(f => fixStr(x, f));', ''),
 "警告不檢查 console.warn 是不是函式": ('typeof window.console.warn === "function"', 'window.console.warn'),
 "整理後不留警告": ('window.console.warn("NetWeaver：資料裡有 "', 'void ("NetWeaver：資料裡有 "'),
 "字串陣列不整理": ('x[f] = Array.isArray(v) ? v.filter(isScalar).map(String) : []; });', '});'),
 # --- 關聯圖 ---
 "動畫被停用": ('    function tickBody() {', '    function tickBody() { return;'),
 "動畫 tick 丟例外": ('    function tickBody() {', '    function tickBody() { undefinedFn();'),
 "節點位置全是 (0,0)": (T, 'setAttribute("transform", `translate(0,0)`)'),
 "節點位置是 NaN": (T, 'setAttribute("transform", `translate(${n.x / 0 * 0},${n.y})`)'),
 "關聯圖頁不渲染": ('        case "network": return renderNetwork(qs);', '        case "network": return;'),
 # --- 檔案頁 ---
 "展開收合完全沒作用": ('forEach(d => { d.open = open; });', 'forEach(d => { });'),
 "只會展開不會收合": ('forEach(d => { d.open = open; });', 'forEach(d => { if (open) d.open = true; });'),
 "只會收合不會展開": ('forEach(d => { d.open = open; });', 'forEach(d => { if (!open) d.open = false; });'),
 "跳轉後焦點沒移動": ('if (h) h.focus({ preventScroll: true });', 'if (h) void 0;'),
 "跳轉找錯標題（h6）": ('const h = sec.querySelector("h2");', 'const h = sec.querySelector("h6");'),
 "標題拿掉 tabindex": ('<h2 tabindex="-1"', '<h2'),
 "跳轉不捲動": ('      sec.scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "start" });', '      void 0;'),
 "目錄全部跳到同一節": ('document.getElementById(b.dataset.goto)', 'document.getElementById("sec-summary")'),
 "檔案頁不列事件": ('const events = (e.event_ids || [])', 'const events = ([])'),
 "檔案頁少一條宣稱": ('const rows = b.cs.map(c =>', 'const rows = b.cs.slice(1).map(c =>'),
 # --- 搜尋 ---
 "片段比對改回舊寫法": ('re.lastIndex = m.index + 1; }', 'if (!m[0].length) re.lastIndex++; }'),
 "片段不檢查大小寫等價": ('if (m[0].toLowerCase() === t) break;', 'break;'),
 "指路的事件數算錯": ('另有 <b>${nEv}</b>', '另有 <b>${nEv + 1}</b>'),
 "卡片事件數寫死": ('⊙ ${evN} 事件', '⊙ 0 事件'),
 # --- 事件 ---
 "事件清單容器 id 改名": ('<div id="ev-list"></div>`;', '<div id="ev-listX"></div>`;'),
 "年份選單沒有選項": ('evYearOptions().map', '[].map'),
 "事件類型篩選失效": ('(evState.type === "all" || ev.type === evState.type) &&', ''),
 "事件年份篩選失效": ('(evState.year === "all" || (s => !!s && s[0] <= +evState.year && +evState.year <= s[1])(evSpan(ev))) &&', ''),
 "事件頁不列參與者": ("const parts = (ev.participant_ids||[]).map(i=>E[i]).filter(Boolean);", "const parts = [];"),
 "事件頁不列敘事": ("const narrs = (ev.narratives||[]).map(n => NARR[n] || { name_zh: n });", "const narrs = [];"),
 "來源連結消失": ('if (!ss.length) return "";', 'return "";'),
 # --- 敘事 ---
 "敘事頁不列事件": ('(NARR_EVENTS[id] || []).slice()', '[].slice()'),
 "敘事頁不列子分類與上層": ('const kids = narrChildren(id), parent = n.parent && NARR[n.parent];', 'const kids = [], parent = null;'),
 # --- 來源 ---
 "來源頁不列引用的行為者": ('asArr(e.source_ids).forEach(s => srcUse(s).ents.add(e.id));', ''),
 "來源頁不列引用的事件": ('DB.events.forEach(ev => asArr(ev.source_ids).forEach(s => srcUse(s).evs.push(ev)));', ''),
 "來源頁不列引用的敘事": ('asArr(DB.narratives).forEach(n => asArr(n.source_ids).forEach(s => srcUse(s).narrs.push(n)));', ''),
 "來源年份篩選失效": ('String(s.date || "").startsWith(srcState.year)', 'true'),
 "來源類型篩選失效": ('(srcState.type === "all" || s.type === srcState.type) &&', ''),
 # --- 第三階段：記錄簿的排序／分批／卡片 ---
 "窄螢幕不分批": ('const page = isNarrow() ? G_PAGE : Infinity;', 'const page = Infinity;'),
 "桌面也分批": ('const page = isNarrow() ? G_PAGE : Infinity;', 'const page = G_PAGE;'),
 "再顯示沒作用": ('gState.shown = from + G_PAGE; draw();', 'draw();'),
 "再顯示後焦點沒移動": ('if (cards[from] && cards[from].focus) cards[from].focus({ preventScroll: true });', ''),
 "條件改變後沿用展開的數量": ('const redraw = () => { gState.shown = 0; draw(); };', 'const redraw = () => { draw(); };'),
 "排序失效": ('const sorted = by ? list.slice().sort(by) : list;', 'const sorted = list;'),
 "最近登錄的排序方向反了": ('recent: (a, b) => ORD[b.id] - ORD[a.id],', 'recent: (a, b) => ORD[a.id] - ORD[b.id],'),
 "更多篩選按了沒反應": ('box.classList.toggle("open", open);', ''),
 "更多篩選不標出套用數": ('nExtra ? `（已套用 ${nExtra}）` : ""', '""'),
 "卡片仍顯示 0 事件": ('${evN ? `<span class="m" title="被記錄涉入的事件數">', '${true ? `<span class="m" title="被記錄涉入的事件數">'),
 "卡片宣稱數寫死": ('❝ ${clN} 條宣稱', '❝ 1 條宣稱'),
 "用詞改回來源地": ('所在地：${esc(ORIGIN', '來源地：${esc(ORIGIN'),
 "標籤改回待審": ('從嚴處理">在地具名</span>', '從嚴處理">在地具名 · 待審</span>'),
 "抬頭又顯示檔案代號": ('<div class="file-meta">行為者檔案 · ${esc(CAT[e.category]||e.category)}</div>', '<div class="file-meta">檔案 · ${esc(e.id)}</div>'),
 "拿掉網站圖示": ('<link rel="icon" href="data:image/svg+xml,', '<link rel="alternate" href="data:image/svg+xml,'),
 # --- 第三階段：關聯圖 ---
 "點節點直接跳頁": ('if (sel === ni) location.hash = "#/entity/" + n.id; else select(n.id);', 'location.hash = "#/entity/" + n.id;'),
 "再點一次不開檔案": ('if (sel === ni) location.hash = "#/entity/" + n.id; else select(n.id);', 'select(n.id);'),
 "選取後面板不更新": ('if (panel) panel.innerHTML = i >= 0 ? netPanelHtml(E[nodes[i].id]) : "點一下節點，這裡會列出它的關係。";', ''),
 "面板漏掉來向關係": ('const rows = [...out, ...inc];', 'const rows = [...out];'),
 "面板沒有檔案連結": ('<a class="np-open" href="#/entity/${esc(e.id)}">查看檔案 →</a>', ''),
 "選取不亮出鄰居": ('g.classList.toggle("nb", nb.has(k));', ''),
 "點空白處不取消選取": ('svg.addEventListener("click", () => { if (sel >= 0) select(null); });', ''),
 "focus 參數被忽略": ('catch (e) { id = ""; } graph.select(id); }', 'catch (e) { id = ""; } }'),
 "關係清單少一條": ('${RELS.map(r => `<div class="nl-row">', '${RELS.slice(1).map(r => `<div class="nl-row">'),
 "減少動態時仍播動畫": ('    if (REDUCED) settle(); else requestAnimationFrame(tick);\n    svg._reheat', '    requestAnimationFrame(tick);\n    svg._reheat'),
 "減少動態時停在初始位置": ('const settle = () => { try { while (alpha > 0.02 && ticks < 600) step(); paint(); }', 'const settle = () => { try { paint(); }'),
 "建圖後不先畫初始位置": ('    paint();                                                // 先畫出初始位置', '    //'),
 "拿掉防重疊": ('        if (gap <= 0) continue;', '        continue;'),
 "觸控範圍太小": ('r: Math.max(n.r, 22) });', 'r: n.r });'),
 "畫布仍用固定大小縮放": ('svg.setAttribute("viewBox", `0 0 ${W} ${H}`);', ''),
 "檔案頁沒有關聯圖連結": ('<div class="sec-tools"><a href="#/network?focus=${esc(encodeURIComponent(e.id))}">在關聯圖中看這些關係 →</a></div>', ''),
 # --- 第三階段：返回連結 ---
 "返回一律用瀏覽器返回": ('NAV.prev !== null && normHash(NAV.prev) === a.getAttribute("href") && window.history', 'window.history'),
 "返回永遠照連結走": ('ev.preventDefault(); window.history.back(); }', '}'),
 "返回不理會修飾鍵": ('ev.button || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;', 'false) return;'),
 # --- 關於 ---
 "歸因筆數算錯": ('（目前 ${N_ATTR} 筆）', '（目前 ${N_ATTR + 1} 筆）'),
}
base = pathlib.Path(tempfile.mkdtemp()); missed = []
for k, (name, (old, new)) in enumerate(MUT.items()):
    n = src.count(old)
    if n < 1: print(f"? 找不到要替換的字串｜{name}"); missed.append(name); continue
    d = base / f"m{k}"; (d / "pipeline").mkdir(parents=True); (d / "data").mkdir()
    shutil.copy(REPO / "data/db.js", d / "data/db.js"); shutil.copy(REPO / "pipeline/test_frontend_smoke.py", d / "pipeline/")
    (d / "index.html").write_text(src.replace(old, new), encoding="utf-8")
    r = subprocess.run(["python3", str(d / "pipeline/test_frontend_smoke.py")], capture_output=True, text=True)
    lines = [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("-")]
    first = lines[0] if lines else (r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "")
    if r.returncode == 0: missed.append(name)
    print(f"{'✓' if r.returncode else '✗ 沒抓到'}｜{name}｜{first[:66]}")
shutil.rmtree(base, ignore_errors=True)
print(f"\n{len(MUT)} 種：" + ("全部抓到" if not missed else f"漏了 {missed}"))
sys.exit(1 if missed else 0)
