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
 # --- 關聯全貌圖：圖上有誰、排在哪 ---
 "關聯全貌圖頁不渲染": ('        case "network": return renderNetwork(qs);', '        case "network": return;'),
 "圖上漏掉沒有關係的行為者": ('const list = M.ordered(DB.entities.filter(e => catOf(e) === c)); if (!list.length) return "";', 'const list = M.ordered(DB.entities.filter(e => catOf(e) === c && M.deg(e.id))); if (!list.length) return "";'),
 "行為者被排到別的類別區塊": ('catOf = e => (known.has(e.category) ? e.category : "other");', 'catOf = e => (known.has(e.category) && e.role !== "amplifier" ? e.category : "other");'),
 "不認得的類別從圖上消失": ('const rows = NM_ROWS.concat(DB.entities.some(e => catOf(e) === "other") ? [["other"]] : []);', 'const rows = NM_ROWS;'),
 "沒有關係的不標 iso": ('class="nm-pill${M.deg(e.id) ? "" : " iso"}"', 'class="nm-pill"'),
 "有關係的也標成 iso": ('class="nm-pill${M.deg(e.id) ? "" : " iso"}"', 'class="nm-pill iso"'),
 "名稱標籤的事件數寫死": ('const pillHtml = e => { const n = M.evsOf[e.id].length;', 'const pillHtml = e => { const n = 1;'),
 "名稱標籤沒有角色記號": ('+ `${nmMark(e.role)}<span class="nm-nm">${esc(e.name_zh)}</span><span class="nm-vh">', '+ `<span class="nm-nm">${esc(e.name_zh)}</span><span class="nm-vh">'),
 "統計數字算錯": ('<div class="s"><b>${nLinked}</b>', '<div class="s"><b>${nLinked + 1}</b>'),
 "「兩者皆無」的數字算錯": ('<b>${DB.entities.length - nLinked - nEvOnly}</b>', '<b>${DB.entities.length - nLinked}</b>'),
 "時間軸圖例說成來源未指認": ('虛線＝沒有名冊內的行為者', '虛線＝來源未指認'),
 "沒有年份的事件從時間軸消失": ('if (M.evs.some(v => !yearOf(v))) years.push("");', ''),
 "區塊的有關係數量算錯": ('const linked = list.filter(e => M.deg(e.id)).length;', 'const linked = list.length;'),
 "區塊標題全寫成其他": ('<h2><span class="t">${esc(CAT[c] || c)}</span>', '<h2><span class="t">其他</span>'),
 "關係最多的行為者數字寫死": ('<span class="nm-n">${M.deg(e.id)} 個對象</span>', '<span class="nm-n">0 個對象</span>'),
 "關係最多的行為者沒說數字是什麼": ('<span class="nm-n">${M.deg(e.id)} 個對象</span>', '<span class="nm-n">${M.deg(e.id)}</span>'),
 "行為者最多的事件排錯": ('.sort((a, b) => M.psOf[b.id].length - M.psOf[a.id].length).slice(0, 4);', '.slice(0, 4);'),
 # --- 關聯全貌圖：時間軸 ---
 "時間軸每年少一個事件": ('evs.length ? evs.map(evBtn).join("")', 'evs.length ? evs.slice(1).map(evBtn).join("")'),
 "時間軸同一年內順序反了": ('const a = String(x.date || ""), b = String(y.date || ""); return a < b ? -1 : a > b ? 1 : 0; });', 'const a = String(x.date || ""), b = String(y.date || ""); return a < b ? 1 : a > b ? -1 : 0; });'),
 "時間軸數字寫死": ('個被記錄的行為者">${n || "·"}</button>`; };', '個被記錄的行為者">${n ? 1 : "·"}</button>`; };'),
 "時間軸格子的報讀文字沒有事件名": ('aria-label="${esc(v.name_zh)}，${esc(v.date || "日期不明")}，${n} 個被記錄的行為者"', 'aria-label="事件，${esc(v.date || "日期不明")}，${n} 個被記錄的行為者"'),
 "時間軸沒有參與者的不用虛線格": ('class="nm-ev${n ? "" : " none"}"', 'class="nm-ev"'),
 "時間軸不列沒有事件的年份": ('for (let y = Math.min(...ys); y <= Math.max(...ys); y++) years.push(String(y));', 'new Set(ys).forEach(y => years.push(String(y)));'),
 "事件的參與者不濾掉名冊外的": ('const ps = [...new Set(asArr(v.participant_ids).filter(id => typeof id === "string" && E[id]))];', 'const ps = [...new Set(asArr(v.participant_ids))];'),
 "窄螢幕時時間軸預設展開": ('<details class="nm-tl" id="nm-tl"${narrow ? "" : " open"}>', '<details class="nm-tl" id="nm-tl" open>'),
 "桌面時圖例預設收合": ('<details class="nm-opts" id="nm-opts"${narrow ? "" : " open"}>', '<details class="nm-opts" id="nm-opts">'),
 # --- 關聯全貌圖：線 ---
 "線少一條": ('PAIRS.forEach(p => { const A = R[p.a], B = R[p.b]; if (!A || !B) return;', 'PAIRS.slice(1).forEach(p => { const A = R[p.a], B = R[p.b]; if (!A || !B) return;'),
 "同一對的多筆關係各畫一條": (r'k = a + "\u0000" + b;', r'k = a + "\u0000" + b + r.relation;'),
 "線型一律當成關聯": ('pairs.forEach(p => { p.fam = NM_FAM_ORDER.find(f => p.recs.some(x => (NM_FAM[x.rel] || "link") === f)) || "link"; });', 'pairs.forEach(p => { p.fam = "link"; });'),
 "線型取最弱的一種": ('const NM_FAM_ORDER = ["attr", "op", "tech", "link"];', 'const NM_FAM_ORDER = ["link", "tech", "op", "attr"];'),
 "線從上緣出發": ('x1 = g.x[g.up], y1 = U.y + U.h,', 'x1 = g.x[g.up], y1 = U.y,'),
 "線的上下端接反": ('g.up = A.y < B.y ? p.a : p.b;', 'g.up = A.y < B.y ? p.b : p.a;'),
 "同列的線接在上緣": ('ya = R[p.a].y + R[p.a].h, yb = R[p.b].y + R[p.b].h, d = 13', 'ya = R[p.a].y, yb = R[p.b].y, d = 13'),
 "接點全擠在中點": ('const span = Math.min(r.w * 0.62, (n - 1) * 9);', 'const span = 0;'),
 "接點跑出名稱標籤外": ('const span = Math.min(r.w * 0.62, (n - 1) * 9);', 'const span = (n - 1) * 90;'),
 "線的座標沒有扣掉圖的位置": ('R[el.dataset.ent] = { x: r.left - mr.left, y: r.top - mr.top,', 'R[el.dataset.ent] = { x: r.left - mr.left, y: r.top,'),
 "線的畫布大小沒設": ('s.setAttribute("viewBox", `0 0 ${W} ${H}`); });', '});'),
 "曲線的控制點跑到原點": ('<path d="M${P[0]},${P[1]} C${P[2]},${P[3]} ${P[4]},${P[5]} ${P[6]},${P[7]}"/>', '<path d="M${P[0]},${P[1]} C0,0 0,0 ${P[6]},${P[7]}"/>'),
 "大小監聽觀察錯元素": ('catch (err) { renderError(err); } }).observe(map);', 'catch (err) { renderError(err); } }).observe(cbLinked);'),
 "滑過預覽不重新量位置": ('|| (!h && !hov)) return; hov = h; layout(); };', '|| (!h && !hov)) return; hov = h; paint(); };'),
 "關線樣式失效": ('.nm-map.no-lines .nm-eg:not(.is-on) { display: none; }', '.nm-map.no-linesX .nm-eg:not(.is-on) { display: none; }'),
 "關線後選取事件時線又冒出來": ('.nm-map.no-lines .nm-eg:not(.is-on) { display: none; }', '.nm-map.no-lines:not(.has-focus) .nm-eg { display: none; }'),
 "視窗大小改變後線不重算": ('      try { layout(); } catch (err) { renderError(err); } }).observe(map);', '      try { } catch (err) { renderError(err); } }).observe(map);'),
 "沒有真的觀察圖的大小": ('catch (err) { renderError(err); } }).observe(map);', 'catch (err) { renderError(err); } }).disconnect();'),
 "離開這一頁後大小監聽仍重算": ('new window.ResizeObserver(() => { if (!map.isConnected) return;', 'new window.ResizeObserver(() => {'),
 "選取時不重新量位置": ('showPanel(); layout();                                 //', 'showPanel(); paint();                                 //'),
 "線上的字不避開區塊標題": ('document.querySelectorAll(".nm-grp h2 > span")', 'document.querySelectorAll(".nm-grp h9 > span")'),
 "同列的線兩端都用第一個的下緣": ('yb = R[p.b].y + R[p.b].h, d = 13', 'yb = R[p.a].y + R[p.a].h, d = 13'),
 "線上的字不避開名稱標籤": ('return OBST.some(o => hit(o, 2)) || placed.some(o => hit(o, 0)) ? null : b; };', 'return placed.some(o => hit(o, 0)) ? null : b; };'),
 "線上的字互相重疊": ('return OBST.some(o => hit(o, 2)) || placed.some(o => hit(o, 0)) ? null : b; };', 'return OBST.some(o => hit(o, 2)) ? null : b; };'),
 "選取後線上不標關係種類": ('        if (!on) return;                                     //', '        return;                                     //'),
 "線上標錯關係種類": ('txt = NM_FAM_LABEL[g.p.fam], w = txt.length * 12.5;', 'txt = "其他", w = txt.length * 12.5;'),
 # --- 關聯全貌圖：選取行為者 ---
 "選取不亮出對象": ('return { main: s.id, ents: new Set([s.id, ...M.nb[s.id]]),', 'return { main: s.id, ents: new Set([s.id]),'),
 "選取不亮出事件": ('evs: new Set(M.evsOf[s.id].map(v => v.id)), edge: p => p.a === s.id || p.b === s.id };', 'evs: new Set(), edge: p => p.a === s.id || p.b === s.id };'),
 "選取不亮出相連的線": ('evs: new Set(M.evsOf[s.id].map(v => v.id)), edge: p => p.a === s.id || p.b === s.id };', 'evs: new Set(M.evsOf[s.id].map(v => v.id)), edge: () => false };'),
 "選取只亮一半的線": ('evs: new Set(M.evsOf[s.id].map(v => v.id)), edge: p => p.a === s.id || p.b === s.id };', 'evs: new Set(M.evsOf[s.id].map(v => v.id)), edge: p => p.a === s.id };'),
 "選取不標成已按下": ('el.setAttribute("aria-pressed", sel && sel.kind === "ent" && sel.id === id ? "true" : "false"); });', '});'),
 "選取後右欄不更新": ('showPanel(); layout();                                 //', 'layout();                                 //'),
 "選取後圖上不標示": ('showPanel(); layout();                                 //', 'showPanel();                                 //'),
 "右欄漏掉來向的關係": ('<ul class="nm-recs">${p.recs.map(r => `<li class="nm-rec">', '<ul class="nm-recs">${p.recs.filter(r => r.from === e.id).map(r => `<li class="nm-rec">'),
 "右欄漏掉一個對象": ('mine = PAIRS.filter(p => p.a === e.id || p.b === e.id), evs = M.evsOf[e.id];', 'mine = PAIRS.filter(p => p.a === e.id), evs = M.evsOf[e.id];'),
 "右欄句子主受詞顛倒": ('(esc(E[r.from].name_zh), esc(E[r.to].name_zh));', '(esc(E[r.to].name_zh), esc(E[r.from].name_zh));'),
 "右欄「受其操作」沒排成句子": ('"operated-by": (a, b) => `${a}<span class="nm-rl">受</span>${b}<span class="nm-rl">操作</span>`,', '"operated-by": (a, b) => `${a}<span class="nm-rl">受其操作</span>${b}`,'),
 "右欄不寫依據": ('${r.note ? `<span class="nm-note">登錄備註：${esc(r.note)}</span>` : ""}</li>`', '</li>`'),
 "備註被標成依據": ('登錄備註：${esc(r.note)}', '依據：${esc(r.note)}'),
 "備註掛到別筆關係底下": ('<ul class="nm-recs">${p.recs.map(r => `<li class="nm-rec">', '<ul class="nm-recs">${p.recs.map((r, i, arr) => ({ from: r.from, to: r.to, rel: r.rel, note: arr[arr.length - 1 - i].note })).map(r => `<li class="nm-rec">'),
 "右欄的對象順序或關係種類標錯": ('<span class="fam">${esc(NM_FAM_LABEL[p.fam])}</span>', '<span class="fam">${esc(NM_FAM_LABEL.link)}</span>'),
 "怪角色印出內建屬性": ('${esc(labelIn(ROLE, e.role) || "未分類")}（本站分類）· ', '${esc(ROLE[e.role] || "未分類")}（本站分類）· '),
 "怪類別印出內建屬性": ('esc(labelIn(CAT, e.category) || String(e.category || ""))', 'esc(CAT[e.category] || String(e.category || ""))'),
 "怪事件類型印出內建屬性": ('esc(labelIn(EVTYPE, v.type) || String(v.type || ""))', 'esc(EVTYPE[v.type] || String(v.type || ""))'),
 "角色不在三種之內的參與者從名單消失": ('const rest = ps.filter(id => !["attacker", "collaborator", "amplifier"].includes(E[id].role));', 'const rest = ps.filter(id => !ROLE[E[id].role]);'),
 "右欄沒有檔案連結": ('<a class="nm-open" href="#/entity/${esc(e.id)}">查看檔案 →</a>', ''),
 "右欄不列現身的事件": ('${evs.length ? `<ul class="nm-list">${evs.map(v => `<li class="nm-evrow">', '${false ? `<ul class="nm-list">${evs.map(v => `<li class="nm-evrow">'),
 "沒有關係的行為者不說明": ('`<p class="nm-empty">本站沒有登錄它與其他行為者的關係。</p>`}</div>', '""}</div>'),
 "不認得的關係種類取到內建屬性": ('const relLabel = rel => labelIn(REL, rel) || String(rel || "");', 'const relLabel = rel => (REL[rel] || String(rel || ""));'),
 # --- 關聯全貌圖：取消選取、捲動 ---
 "再點一次不取消選取": ('sel = s && sel && s.kind === sel.kind && s.id === sel.id ? null : s; hov = null;', 'sel = s; hov = null;'),
 "點空白處不取消選取": ('map.addEventListener("click", ev => { if (!pick(ev, false) && sel) { sel = null; showPanel(); layout(); } });', 'map.addEventListener("click", ev => { pick(ev, false); });'),
 "Esc 不取消選取": ('pageKeydown = ev => { if (!(ev && ev.key === "Escape" && sel)) return;', 'pageKeydown = ev => { return;'),
 "換頁後按鍵處理沒清掉": ('  function route() {\n    pageKeydown = null;', '  function route() {'),
 "全站沒掛按鍵監聽": ('window.addEventListener("keydown", ev => { if (pageKeydown) {', 'void (ev => { if (pageKeydown) {'),
 "任何按鍵都取消選取": ('if (!(ev && ev.key === "Escape" && sel)) return;', 'if (!(ev && ev.key && sel)) return;'),
 "清除選取鈕沒作用": ('if (hitOf(ev, "[data-clear]")) { const was = sel; sel = null; showPanel(); layout(); handOff(was); return; }', ''),
 "清除選取後焦點沒交接": ('layout(); handOff(was); return; }', 'layout(); return; }'),
 "Esc 後焦點沒交接": ('sel = null; showPanel(); layout(); if (inPanel) handOff(was); };', 'sel = null; showPanel(); layout(); };'),
 "焦點不在右欄時 Esc 也搬動焦點": ('sel = null; showPanel(); layout(); if (inPanel) handOff(was); };', 'sel = null; showPanel(); layout(); handOff(was); };'),
 "右欄拿掉 tabindex": (' aria-live="polite" tabindex="-1"></aside>', ' aria-live="polite"></aside>'),
 "交接焦點時捲動畫面": ('const focusOn = el => { if (el && el.focus) el.focus({ preventScroll: true }); };', 'const focusOn = el => { if (el && el.focus) el.focus(); };'),
 "從右欄操作後焦點沒交接": ('      if (fromPanel) handOff(sel);', ''),
 "時間軸收合時仍把焦點交給看不見的格子": ('s.kind === "ev" && tl.open ? markOf[s.id] : null;', 's.kind === "ev" ? markOf[s.id] : null;'),
 "捲到名稱時對齊到畫面底部": ('el.scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "start" }); }', 'el.scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "end" }); }'),
 "取消選取後右欄仍顯示舊內容": ('const showPanel = () => { panel.innerHTML = panelHtml(); panel.classList.toggle("idle", !sel);', 'const showPanel = () => { if (sel) panel.innerHTML = panelHtml(); panel.classList.toggle("idle", !sel);'),
 "從右欄點對象不捲動": ('      if (fromPanel && sel && sel.kind === "ent") reveal(sel.id);', ''),
 "在圖上點名稱也捲動": ('      if (fromPanel && sel && sel.kind === "ent") reveal(sel.id);', '      if (sel && sel.kind === "ent") reveal(sel.id);'),
 "減少動態時捲到名稱仍用平滑捲動": ('el.scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "start" }); }', 'el.scrollIntoView({ behavior: "smooth", block: "start" }); }'),
 "滑過蓋過選取": ('let f = focusOf(sel) || focusOf(hov);', 'let f = focusOf(hov || sel);'),
 "滑過沒有預覽": ('let f = focusOf(sel) || focusOf(hov);', 'let f = focusOf(sel);'),
 "滑鼠離開後預覽不消失": ('const out = () => { if (hov) { hov = null; layout(); } };', 'const out = () => { };'),
 "滑過會改動右欄": ('|| (!h && !hov)) return; hov = h; layout(); };', '|| (!h && !hov)) return; hov = h; sel = h; showPanel(); layout(); };'),
 "觸控裝置也掛滑過監聽": ('if (window.matchMedia && window.matchMedia("(hover: hover)").matches) {', 'if (true) {'),
 # --- 關聯全貌圖：選取事件 ---
 "選事件不亮出行為者": ('return { mainEv: s.id, ents: ps, evs: new Set([s.id]),', 'return { mainEv: s.id, ents: new Set(), evs: new Set([s.id]),'),
 "選事件時亮出所有相連的線": ('edge: () => false }; }   // 選事件只標行為者', 'edge: p => ps.has(p.a) && ps.has(p.b) }; }   // 選事件只標行為者'),
 "事件右欄拿掉線的說明": ('圖上只標出這些行為者，不標它們之間的關係線：那些關係是另外登錄的，本站沒有記錄它們是否與這起事件有關。</p>`', '</p>`'),
 "事件右欄拿掉分工說明": ('分組依各行為者在本站的角色分類，不代表它們在這起事件中的分工或責任。圖上只標出', '圖上只標出'),
 "事件右欄不分角色": ('.map(role => ({ role, list: ps.filter(id => E[id].role === role) })).filter(x => x.list.length);', '.map(role => ({ role, list: role === "attacker" ? ps : [] })).filter(x => x.list.length);'),
 "事件右欄沒有事件連結": ('<a class="nm-open" href="#/event/${esc(v.id)}">查看事件 →</a>', ''),
 "沒有參與者的事件不說明": ('`<p class="nm-empty">本站沒有為這起事件登錄名冊內的行為者。</p>`}</div>`; }', '""}</div>`; }'),
 "事件說明又斷言關係與事件無關": ('本站沒有記錄它們是否與這起事件有關', '不是這起事件裡的往來'),
 "沒有參與者的事件又寫成來源未指認": ('本站沒有為這起事件登錄名冊內的行為者。', '來源未指認操作者，或所涉對象未列入名冊。'),
 "事件名單的角色標題全標成攻擊者": ('${nmMark(x.role)}${esc(ROLE[x.role])}（本站分類）</div>', '${nmMark(x.role)}${esc(ROLE.attacker)}（本站分類）</div>'),
 "事件名單的角色記號全用攻擊者的": ('${nmMark(x.role)}${esc(ROLE[x.role])}（本站分類）</div>', '${nmMark("attacker")}${esc(ROLE[x.role])}（本站分類）</div>'),
 "事件右欄的日期不見": ('${esc(v.period || v.date || "日期不明")} · ', '${esc("日期不明")} · '),
 "事件右欄的類型標錯": ('esc(labelIn(EVTYPE, v.type) || String(v.type || ""))', 'esc(EVTYPE.exposure)'),
 "選取的事件不標成已按下": ('el.setAttribute("aria-pressed", sel && sel.kind === "ev" && sel.id === id ? "true" : "false"); });', 'el.setAttribute("aria-pressed", "false"); });'),
 "選到有參與者被收起的事件不放回圖上": ('(M.psOf[s.id] || []).some(id => !M.deg(id)));', 'false);'),
 # --- 關聯全貌圖：找、顯示選項、focus ---
 "在圖上找沒作用": ('query = String(ev.target.value || "").trim(); layout(); });', 'layout(); });'),
 "在圖上找不去掉前後空白": ('query = String(ev.target.value || "").trim(); layout(); });', 'query = String(ev.target.value || ""); layout(); });'),
 "在圖上找不比對別名": ('[e.name_zh, e.name_en].concat(asArr(e.aliases)).some(', '[e.name_zh, e.name_en].some('),
 "搜尋蓋過選取": ('      if (!f && query) { const q', '      if (query) { const q'),
 "搜尋時時間軸也變淡": ('tl.classList.toggle("has-focus", !!f && !f.search);', 'tl.classList.toggle("has-focus", !!f);'),
 "關線開關沒作用": ('map.classList.toggle("no-lines", !ev.target.checked); });', '});'),
 "只看有關係的開關沒作用": ('cbLinked.checked = onlyLinked; map.classList.toggle("only-linked", onlyLinked); };', 'cbLinked.checked = onlyLinked; };'),
 "只看有關係的樣式失效": ('.nm-map.only-linked .nm-pill.iso, .nm-map.only-linked .nm-grp.empty { display: none; }', '.nm-map.only-linked .nm-pill.isoX, .nm-map.only-linked .nm-grp.empty { display: none; }'),
 "選到被收起來的名稱不放回圖上": ('if (sel && onlyLinked && hiddenBy(sel)) setOnlyLinked(false);', ''),
 "收起名稱時留著看不見的選取": ('if (onlyLinked && hiddenBy(sel)) { sel = null; showPanel(); }', ''),
 "勾選狀態與實際不同步": ('const setOnlyLinked = on => { onlyLinked = !!on; cbLinked.checked = onlyLinked;', 'const setOnlyLinked = on => { onlyLinked = !!on;'),
 "focus 參數被忽略": ('      if (E[id] && pillOf[id]) { sel = { kind: "ent", id }; showPanel(); layout(); reveal(id); } }', '      }'),
 "focus 後不捲到該名稱": ('showPanel(); layout(); reveal(id); } }', 'showPanel(); layout(); } }'),
 "focus 不檢查 id 是否存在": ('      if (E[id] && pillOf[id]) { sel = { kind: "ent", id };', '      if (id) { sel = { kind: "ent", id };'),
 "關係清單少一條": ('${RELS.map(r => `<div class="nl-row">', '${RELS.slice(1).map(r => `<div class="nl-row">'),
 "關係清單的動詞全寫成操作": ('<span class="rel-label">${esc(relLabel(r.relation))} →</span>', '<span class="rel-label">操作 →</span>'),
 "關係清單的兩端對調": ('<a href="#/entity/${esc(r.b.id)}">${esc(r.b.name_zh)}</a></div>`).join("")}</div>', '<a href="#/entity/${esc(r.b.id)}">${esc(r.a.name_zh)}</a></div>`).join("")}</div>'),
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
