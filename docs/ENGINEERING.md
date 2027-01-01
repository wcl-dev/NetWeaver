# NetWeaver 工程指引（ENGINEERING）

> 給要動這份程式碼的人。從模組邊界、資料流、到不變量講清楚「為什麼這樣寫」。
> 產品面與免責見根 [README.md](../README.md)；設計決策與路線見 [ARCHITECTURE.md](ARCHITECTURE.md)；
> 對外交接敘事見 [HANDOVER.html](HANDOVER.html)；資料模型見 [SCHEMA.md](SCHEMA.md)；
> 中介格式規格見 [STIX-PROFILE.md](STIX-PROFILE.md)。

---

## 0. 一句話架構

一條**單向管線**把「一份報告的原文」變成「合法 STIX 2.1 bundle」，再投影成前端吃的 `data/db.js`。
每一段的職責是**硬邊界**：LLM 只在 extract 那一段、且只做逐字抽取；其餘全是可測試的純函式。
三條紅線（span-check、名冊閘、歸因人工核可）都實作成**不變量**，不是慣例。

核心心法一句話：**模型抽取、碼判斷、人決定。** 換模型不該改變任何判斷；判斷改了必須附測試。

---

## 1. 資料流與模組邊界

一篇文件的生命週期，主幹在 `pipeline/run_loop.py:244`：

```
ingest → filter → ex.extract() → pipe.stix_from_extraction() → pipe.validate() → pipe.project() → write_bundle() + queue
(抓存證) (詞表閘)  (LLM，唯一)     (derive 碼判斷 → STIX-lite → serialize)  (不變量)   (呈現層擴張＋宣稱閘)  (STIX檔＋策展佇列)
```

發布是**另一條**、由人觸發的路徑：`curate.py`（審核佇列 → upsert 進 db.js）。

| 模組 | 行數 | 職責 | 可否碰模型 |
|---|---|---|---|
| `pipeline/ingest.py` | 169 | 抓 URL、存快照、`textextract` 抽正文、fail-closed 落地 manifest | 否 |
| `pipeline/filter.py` | 141 | 詞表相關性閘（版本化 policy table，改動須附 golden）；拉丁弱名（短縮寫）整詞比對，與前端 nameHits 一致 | 否 |
| `pipeline/extract.py` | 991 | **對 LLM 的所有交涉**：兩階段抽取、schema 強制、span-check、快取、重試、budget | **是（唯一）** |
| `pipeline/derive.py` | 180 | **所有判斷**：述詞→關係、信心、歸因方向、category→kind。純函式、無 I/O | 否 |
| `pipeline/pipeline.py` | 280 | `serialize`／`validate`／`project`／`stix_from_extraction` | 否 |
| `pipeline/claim_judge.py` | 106 | 宣稱**可讀性**的語意裁決（碼判不準時）。第二個、唯一另一個模型用途 | 是（僅呈現層） |
| `pipeline/curate.py` | 527 | 策展狀態機：approve/reject/defer/compile/auto/judge；upsert 進 db.js | 否 |
| `pipeline/register.py` | 539 | 名冊那一側：roster、忽略清單、簡繁對應、add-actor/alias/relation | 否 |
| `pipeline/dbmeta.py` | 29 | 寫入 db.js 時自動更新 `meta.updated`（寫入當日）與 `meta.counts`；兩個寫入點（register／curate 的 `save_db`）都呼叫 | 否 |
| `scripts/mutate_frontend_smoke.py` | 260 | 檢查前端冒煙測試本身有沒有效：把 index.html 的暫存副本逐一改壞（約 200 種），每一種都必須讓冒煙測試失敗；不動 repo 檔案；手動執行、CI 不跑 | 否 |
| `pipeline/export_stix.py` | 186 | 整本 db.js → 單一 STIX bundle | 否 |
| `pipeline/urlnorm.py` | 52 | URL 正規化比對鍵（去追蹤參數）——來源去重的權威 | 否 |
| `index.html` | 單檔 | 前端 app（渲染、名稱比對、關聯全貌圖）；讀 db.js | 否 |

---

## 2. 資料模型：單一真相 + 三個策展來源

- **`data/db.js`** — **唯一真相**。一個 `window.NETWEAVER_DB = {entities, events, sources, narratives, meta}` 的 JS 賦值，前端與管線都直接讀寫。**沒有資料庫**，就是一個檔案。schema 見 [SCHEMA.md](SCHEMA.md)。
- **`data/registry.yaml`** — 人工核可的**來源 allowlist**（信任落點）。tier A（一級：政府/平台/主力研究）/ B（佐證）/ C（對手方原始素材，僅存證）；mode = feed/manual/special。
- **`pipeline/feeds.json`** — 有 RSS 的來源子集（機器可讀的抓取設定），對應 registry 的一部分。
- **`data/roster_ignore.json`** — 「這個名字不是行為者」的忽略清單（平台、政黨、標的人物）。**刻意不進 db.js**——它是策展工具的狀態，不是記錄簿內容。
- **`data/claim_verdicts.json`** — 宣稱可讀性的語意裁決（見 §6），可人工覆寫。

`entity` 核心欄位：`id`（kebab-case）、`category`（8 種，決定 STIX 型別）、`role`（attacker/collaborator/amplifier）、`origin`（PRC/TW/HK/other）、`claims[]`（`{text, source_id, about}`）、`related[]`（`{target_id, relation, note}`）、`sensitivity`（選填 `domestic-named` ＝紅線）。

8 種 category：`state-organ`｜`tech-vendor`｜`pr-firm`｜`content-farm`｜`cib-network`｜`state-media`｜`domestic-amplifier`｜`commentator`。

---

## 3. Extract：LLM 的契約與 fail-closed 閘

`extract(report_meta, text)` 在 `extract.py:949`。這是**唯一**讓 LLM 做主的地方。

1. **兩階段抽取**。先 mentions pass（抽名字＋粗類型 `coarse_type`），再對切窗文本跑 assertions pass（抽「主詞—述詞—受詞」三元組）。OpenAI-compatible endpoint，`response_format: json_schema` 強制結構化輸出（`extract.py:288`）。
2. **span-check（紅線一，fail-closed）** — `span_check(raw, text)`：模型回的每個 `quote` **必須是原文的精確子字串**，對不上就整筆丟進 `dropped`。擋掉幻覺。
3. **成本控制** — `NW_LLM_CACHE_DIR` 開啟後，request 按內容雜湊快取（`extract.py:525`）；`ExtractionRun` 記 cold-call 數與 token；`--doc-timeout`／`--max-cold-calls`／`--max-assertion-windows` 壓 fan-out。快取命中＝0 token，重跑免費。
4. **輸出**：`({report, mentions, assertions}, dropped)`。模型到此為止——**不分類、不判關係、不決定歸因**。

> provider-agnostic：`NW_LLM_PROVIDER`（`ollama` 地端 / `openai` 相容）＋ `NW_LLM_BASE_URL` ＋ `NW_LLM_MODEL` 切換。完整變數表見 [pipeline/README.md](../pipeline/README.md)。

---

## 4. Derive：所有判斷、且與模型無關

`derive(extr, reg)` 在 `derive.py:76`。這層是「碼判斷」的全部。

- **述詞階梯 `LADDER`**（`derive.py:9`）— 一組 regex，把逐字述詞映到關係型別，取「最弱一致」。
  - **主動與被動方向相反**（曾是 bug）：`operated by`（被動）→ `operated-by`，控制方是 target；`運用`（主動）→ `runs`，控制方是 source。同桶會讓中文歸因整個反過來。
- **信心評分** — `conf = TIER(來源型別) + 1 − (有 hedge 詞 ? 1 : 0)`，`≥4 → high`、`≥2 → medium`、否則 `low`。
  - `TIER`：gov-report/platform-report/academic = 3、ngo-report = 2、news = 1。
  - `HEDGE = [疑似, 可能, 研判, 評估, likely, alleged, appears, suspected…]` 降一級。
- **歸因（紅線三）** — 只有 `CONTROL = {operated-by, runs}` 且信心 ≥medium 才建 `attributed-to`，方向依語態決定，控制方升 `threat-actor`。其餘一律停在 IMS，不升級。端點必須是「叫得出名字的行為者」——地點（只有 country）或指向不存在 tmp_id 的一端，一律降為 related-to。
- **category → STIX kind 覆蓋** — 已登錄實體用**人的 category**（`CATEGORY_KIND`, `derive.py:35`）決定 STIX 型別，不用模型每次猜的 coarse_type。這是為了 **id 穩定**（見 §5）。

> **核心保證**：換模型，derive 的輸出不變——它只吃模型的 verbatim span，判斷全在這層規則，每條規則有 golden test。

---

## 5. serialize → validate → project

- **`serialize(lite, attribution_approved=None)`**（`pipeline.py:44`）— STIX-lite → 合法 STIX 2.1。
  - id 走 `sid(typ, key) = f"{typ}--{uuid5(NS, typ+':'+key)}"`（`pipeline.py:30`），**決定性**：同一 key 永遠同 id。key 是記錄的 `canonical_key`，沒填就用 `name_zh`（`canonical_key()`）；逐篇 bundle 用報告原文的寫法，寫法等於某記錄現行 `name_zh` 時由 `derive` 帶上它的 `canonical_key`。所以改顯示名稱不會換 id。適用範圍與例外見 [STIX-PROFILE.md §10](STIX-PROFILE.md)。
  - `attributed-to` 蓋 `x_netweaver_review` 狀態章：預設 `pending-human-approval`。`compile --yes` 通過後重寫逐篇 bundle 時**逐邊**判斷：只有 db.js 內確實存在的核可歸因（`curate.attribution_stamps`，須在 `apply_attributions` 之後算）才蓋 `approved`＋**原核可日期**（取自 db 的 note，早已核可的邊不被改成今天）；被保留（端點未登錄、從未落地）的邊維持 `pending-human-approval`。`attribution_approved` 參數可傳 `None`（全 pending）、日期字串（全蓋，舊行為）或逐邊 dict `{(來源 tmp_id, 目標 tmp_id): 日期|None}`。逐篇 bundle 設計上可直接交換，蓋錯章等於對外謊報核可狀態。未核可的歸因即使流出去也帶著狀態。核可日期的欄位名在逐篇與整本 bundle 都是 `x_netweaver_review_date`（整本取自 db note 的日期；曾經整本叫 `x_netweaver_reviewed`，已改名統一，兩邊的測試各自鎖住）。
- **`validate(bundle, require_evidence=True)`**（`pipeline.py:134`）— profile 不變量：id 必須 UUIDv5、SRO 無懸空 ref、抽取物件必須掛 evidence（grounding）。回傳 `(fails, attributed_to_list)`。
- **`project(bundle, text)`**（`pipeline.py:176`）— STIX → operator 三層視圖，**只在呈現層**：`snap_quote` 把模型的子句沿句界擴張成完整句、宣稱閘濾非宣稱、`_claim_about` 決定 claim 掛誰。
  - 刻意排在 derive **之後**，才不會讓句子擴張回頭改動 hedge 判斷 → 信心 → 歸因。

---

## 6. 宣稱閘：三分 + 語意裁決

判準是「這段文字有沒有說出關於某行為者的事」，**不是**「它文法完整嗎」。語法 proxy 兩邊都會判錯。

`claim_verdict(span)`（`extract.py:780`）回傳 `reject / accept / review`：

- **reject**（碼百分百確定不是宣稱）：句首接續標點、去標點後 <8 字、引號未配對、以 `？`/`：` 收尾。
- **accept**：句首正常、句尾有終止符。
- **review**（碼判不準）：無終止符、或英文小寫開頭——可能是斷句，也可能是「龍橋為公安部僱用的網路水軍」這種無句號但完整的陳述。

review 丟給 `claim_judge.judge()`（`claim_judge.py:83`）——**第二個、也是唯一另一個模型用途**：

- 只判「這段文字能不能獨立讀懂它在說關於 X 的什麼事」，schema 就 `{readable, reason}`。
- **不碰**分類/關係/信心/歸因。
- 裁決連理由、模型、日期寫進 `data/claim_verdicts.json`（可人工覆寫，稽核用）。
- `project()` 只**讀**裁決檔、**不打網路**（它會被測試與離線流程大量呼叫）；補判走 `curate.py judge`。
- 未裁決預設**保留**——寧留可疑，不靜靜刪有效的。

實測：某次全庫約 800 條宣稱中，逾九成由碼直接定案，只有少數邊界案例送模型。

---

## 7. Curation：狀態機 + digest 鎖 + source-scoped upsert

佇列 `pipeline/extractions/curation_queue.json`，狀態 `pending → approved / rejected / deferred → compiled`。

- **`publication_digest(extr, claims)`**（`run_loop.py:167`）— 鎖住「已核可的內容」。重抽後 digest 變了 → 核可作廢、重審；沒變 → 沿用決定。防 TOCTOU。
- **`auto` 的四道閘**（`curate.py` `auto_gate`）：`valid` / 無 `attributed-to` / 出版方已核可 / 掛得上名冊且非 `domestic-named`。全過才自動發布。
- **`compile` 的 upsert 以 source_id 為單位**：同來源舊 claims 整批清掉再寫入，其他來源與人工 claims 原樣保留。不做 partial（任一 claim 來源未策展 → 整篇跳過）。→ **發布可逆、以來源為粒度**。
- **發布後自動體檢（只警告、由人決定）**：`compile` 寫入 db.js 後呼叫 `check_quote_coverage.audit()`，對**本次寫入的來源**出警告——① claim 不是原文的精確子字串（span-check 事後複查，抓得到繞過 span_check 混進來的改寫）；② 單篇「逐字聯集覆蓋率」> 25%（**內部風險門檻、非法律安全線**——著作權法 §52 須在合理範圍內、§65 逐案審酌，沒有固定百分比可保證合法）；③ 查不到原文的來源明講「未驗證」（不當作通過；`check_quote_coverage.py --strict` 視為失敗），claim 指向未登錄來源也會報。發布的是 `project()` 擴張成**整句**後的文字，量體以此為準。claim 佐證的原文不進 repo，故此檢查只在本機跑、不在 CI。超標時的處理原則：**每個實體至少留一則證據**，同一句可掛多個實體（不增加覆蓋），優先留點名台灣、點名中國、資訊不重複的句子。
- **歸因出口**：`compile --yes` 通過後 `apply_attributions()` 把核可的 `attributed-to` 寫進 source 實體的 `related`（附來源機構＋核可日期），並重寫 bundle 蓋 `approved` 章。端點用 `_resolve_actor()` 解析：精確比對優先，片語型 surface（`the company named "WUBIANJIE" [無邊界公司]`）取括號片段，全部命中須指向同一實體，歧義寧可 held。

---

## 8. 名冊那一側（register.py）

名冊是**自動發布模式下唯一的人工閘**（紅線二）：模型只能在已登錄實體上填內容。

- **`roster`** — 掃佇列彙總「未登錄的行為者候選」，分三組（管道/機構/人名）依出現篇數排序，limit 按組計。
- **`tracked_publishers()`** — 觀察者集合 = feeds.json ＋ registry tier **A/B**（刻意排除 tier C，否則環球時報這種「既是行為者又是佐證來源」的會永遠進不了名冊）。
- **`st-suggest`** — 簡繁對應。`fold_st()` 用保守 1:1 字表把簡體折成正體再比對；**刻意不放進 `norm()`**（那是 derive 查名冊的比對鍵，`后→後` 會毀「皇后」）。只產生建議，人核可後 `--apply` 才寫別名。
- **`strict_match`** — 短又通用的名（官媒粉專「知行」）標記後，前端比對要求前後非 CJK，否則「知行合一」誤中。
- **`add-relation`** — 人工登錄實體間關係，詞彙限六種（linked-to/affiliated-with/supplies-tech-to/runs/operated-by/subsidiary-of），`attributed-to` **不在其中**（那只能走歸因核可）。
- **`add-actor` / `add-alias`** — 登錄新實體 / 補既有實體的別名。中英同名（品牌無中文名）是合法的；別名之間重複才擋。

---

## 9. 前端（index.html，單檔、無 build）

- 動態載入 `data/db.js?t=<timestamp>` **破快取**——`http.server` 只送 Last-Modified，瀏覽器啟發式快取會顯示舊資料（發布後畫面對不上，最難查）。載不到就顯示錯誤，不靜靜渲染空記錄簿。
- `nameIndex()/nameHits()` — CJK 子字串、純 ASCII 詞界（`TAO` 不誤中 `TAOYUAN`）、`strict_match` 前後非 CJK。結果快取。
- `claimKind()` — regex 分類 claim 的敘述角色（引為消息來源/列為網絡成員/描述其行為/研究說明）。以拉丁字母為主、且不含頓號的句子（`isLatinText()`）不套「名字後接逗號＝清單列名」——英文逗號是文法停頓。英文只認例示詞（such as／including／e.g.／namely）帶出的列舉中的一項，名字須為完整的詞，且必須在列舉裡收尾（後面只能是逗號／分號／句號／右括號或 and／or）；名字後接動作、夾在逗號間的同位語、跨子句、無例示詞的並列一律視為描述（標成列名會被排後、變淡，寧可不降級）。頓號緊鄰名字時照中文式列舉。2026-12-30 以全庫 370 條英文 claim 實測：367 描述／2 引述／1 列名。中文句另有一條例外：名字所在的並列清單後面接一小組「對別人做事」的動詞（指導、透由、運用、設立、委託、扶植…）時標描述——國安局報告的句型是「甲、乙等單位，指導…」，標成列名會把對機關最關鍵的一句排到後面（2027-01-01 實測全庫只有 8 條因此改標，都是這種句子）；「亦跟進報導」「共同轉分享」這類擴散清單照舊是列名。
- `cjkJoin(text, src)` — 宣稱文字裡的換行怎麼呈現，要看來源（資料本身維持逐字，只改呈現）。來源網址是 PDF 的（`hardWrapped()`，目前是國安局兩份報告）按版面硬換行、句子會被切開，所以把兩個中日韓字元之間的換行直接接起來；其餘來源的換行是網頁的區塊／表格欄位界線（例：IORG 週報附錄裡「某某發言」與發言內容分在兩行），一律折成一個空格——接起來會變成「邱毅發言就兩邊的兵力來比…」，讀不出界線。宣稱卡、引文共現、搜尋命中片段三處都要把來源傳進去；冒煙測試對每一條含換行的宣稱驗「該出現的那一種有出現、另一種沒出現」。已知限制：命中詞緊接在 PDF 換行之後時，片段在換行處被切開，那一處仍會顯示成空格。之後若有 PDF 來源登記的是登陸頁網址（非 .pdf 結尾）而原文是中文，需要另外標記。
- **卡片、事件列、參與者 chip 都是 `<a href>`**（不是掛 click 的 div）：鍵盤可達、可開新分頁、可複製連結。新增可點項目時照做，不要再用 `data-href`。
- **三態**：`#app` 內建「載入資料中…」；db.js 載不到 → `showFatal()`（給讀者的訊息＋重新載入鈕）；任何一頁渲染丟例外 → `route()` 的 try/catch 呼叫 `renderError()` **清空舊內容**（否則網址已換、畫面停在上一個行為者）。`nameHits()`／`claimKind()` 對缺欄位取空字串。
- **事件頁的參與者只依本站角色分類分組**（攻擊者／協力者／放大者＋「本站分類」小標與說明），不推論誰是該事件的主導者；檔案頁對攻擊者用「被記錄涉入的事件與行動」。
- **路由**：`#/gallery`、`#/entity/<id>`、`#/events`、`#/event/<id>`、`#/narratives`、`#/narrative/<id>`、`#/sources`、`#/network`、`#/about`；`route()` 同時設定各頁的 `document.title`。
- **搜尋**：`entityHay()` 把名稱／摘要／指標（base）與逐字宣稱（claims）分開存——只在宣稱命中時 `claimSnippet()` 回傳加 `<mark>` 的片段（已 escape）顯示在卡片上；`eventHay()` 涵蓋事件名稱、說明、參與者、敘事、來源。記錄簿搜尋時若事件也有結果，會指路到事件清單並帶入同一查詢。三個清單頁（事件／來源／記錄簿）的篩選狀態各自保存在 `evState`／`srcState`／`gState`。
- **檔案頁**：頁內目錄（`.toc`，按鈕以 `scrollIntoView` 跳轉並把焦點移到該節標題——用 hash 會和路由衝突）；有宣稱的來源塊只展開前三份（`renderSrcBlock(b, open)`），附全部展開／收合。
- **敘事與來源頁**：`NARR_EVENTS`（敘事→事件）與 `SRC_USE`（來源→行為者／事件／敘事／宣稱數）在開機時建好。敘事頁只列「標記了它的事件」，**不**由事件參與者推論「誰在傳播這個敘事」。
- **開機時整理資料**：`bootNetWeaver()` 先把 entities／events／sources／narratives 整理成「有 id 的物件的陣列」，**先過濾、再判斷是否為空**：行為者清單沒有任何有效項目則丟例外，由載入器顯示錯誤（不靜靜顯示一本空記錄簿）。接著照**欄位型別表 `SCHEMA`** 整理每筆記錄：字串欄位若是數字／布林轉成字串、其他型別變空字串；字串陣列與物件陣列不是陣列→空陣列、項目型別不對→濾掉；沒有名稱的記錄以英文名或 id 顯示；有整理就在主控台留一筆警告。之後各頁可以放心把字串當字串、陣列當陣列用。**這只是不讓讀者看到壞頁，不是把關**：整理過的欄位和「本來就沒有」看起來一樣，所以資料形狀由 `pipeline/test_db_invariants.py` ⑧ 在 CI 擋下——那裡有同一張表（外加必填、值域、id 必須是可放進網址的代號、**未知欄位視為違規**）。**新增欄位時兩張表都要加。** **以 id 為鍵的查表一律用無原型物件**（`byId()`、`NARR_EVENTS`、`SRC_USE`、`byS`、`qco`…）——一般物件會把 `constructor`、`toString` 這類 id 當成已存在。
- **布林查詢**：`queryGroups()` 把查詢拆成 OR 群組、`groupOk()` 判單一群組；`claimSnippet()` 只在「名稱／摘要本身不符合、靠宣稱才符合」時回傳片段，且以真正成立的那一組為準，命中位置用 `RegExp(…, "i")` 在原文上找（`toLowerCase()` 可能改變字串長度）。
- **事件年份篩選**以 `evSpan()`（date 與 period 內年份的最小～最大）判斷，不是只看 `date`；記錄簿→事件的指路連結把查詢放在網址（`#/events?q=…`），`route()` 解析後寫入 `evState`。
- **樣式的規則（`pipeline/test_frontend_style.py` 在 CI 守門）**：顏色與圓角一律用 `:root` 的變數——`<style>` 的規則區與 `<script>` 裡不得有寫死的色碼，圓角只用級距 `--r-xs／--r-sm／--r-md／--radius／--r-pill`（目前 6／10／12／16／999px：標記／輸入與按鈕／列與區塊／卡片與面板／膠囊；2026-12 使用者選定「深色不變、圓角加大」）。**有彩色左邊條的區塊（宣稱、證據指標、引文）圓角一律「左邊平、右邊圓」**，整圈圓角會讓邊條彎成括號；鍵盤焦點框不設圓角，外框順著元素自己的形狀畫（設了會讓膠囊鈕在聚焦時變形）。`:root` 設 `color-scheme: dark`，原生控制項與捲軸跟著用深色。**文字色只用 `--text／--text-2／--muted／--label／--accent`**（在各底色上 ≥4.5:1）；`--muted-2`、`--accent-dim` 對比不足，只給邊框、色條、箭頭用（2026-12 體檢的頁尾 3.72:1、搜尋提示字 3.1:1 就是拿它們當文字色）。字級不小於 12px。觸控裝置與窄螢幕上主要控制項 ≥44px（`@media (pointer: coarse), (max-width: 620px)`）。換配色＝改 `:root` 的值，測試會用同一套規則檢查新值。
- **手機（≤620px）**：標題列不置頂；記錄簿開頭的說明只留第一句（`.lead-more` 隱藏）、進階篩選收進「更多篩選」（按鈕會標出已套用幾項）；卡片摘要限兩行，**每批顯示 `G_PAGE`＝24 張**（`isNarrow()` 判斷，按「再顯示」加一批、焦點移到新出現的第一張；條件一變回到第一批）。桌面一次顯示全部，瀏覽器的頁內搜尋才找得到每一張。
- **關聯全貌圖**（`#/network`；`netModel()`／`renderNetwork()`，樣式一律 `nm-` 開頭）：2026-12-31 由力導向圖改成**依類別分區的地圖**。原因是資料的形狀：117 個行為者裡有登錄關係的不到一半（改版當時 47 個），力導向圖只畫得出那一塊，而且位置沒有意義、名稱會互相重疊、線上看不出是什麼關係。
  - **名冊裡每個行為者都在圖上**，是真的 `<button>`（文字不會重疊、鍵盤走得到），排在所屬類別的區塊（`NM_ROWS`；不認得的類別歸「其他」）。**列的順序只是排版，不代表指揮或上下游**，頁首明講。區塊內有關係的在前、連在一起的排在一起；沒有登錄關係的標 `iso`，照樣顯示。角色記號不只靠顏色（實心圓／菱形／空心圓）。
  - **線＝人工登錄的明確關係**：同一對行為者不論登錄幾筆只畫一條，線型依其中最強的種類（歸因＞操作／隸屬＞技術供應＞關聯，`NM_FAM`）。位置取自名稱標籤實際排到的地方（`getBoundingClientRect`），線跟著實際排版走。重新量的時機：`ResizeObserver` 看到**圖本身的大小**改變時，以及**每次重畫**時（選取、取消、滑過、搜尋都經過 `layout()`；位置可能在圖的大小不變的情況下變動，那時不會有通知）。兩次重畫之間若只有位置變了，線會暫時留在舊位置。讀者已離開這一頁（`map.isConnected` 為 false）就不算。不同列由上者下緣接到下者上緣，同列各從自己的下緣繞淺弧；同一個標籤同一邊的多條線，接點沿邊緣攤開。「顯示全部關係線」關掉時只留選取中行為者的那幾條。
  - **事件時間軸**在右欄：一年一列、每格一個事件，格內數字＝被記錄的行為者數（虛線格＝沒有）；沒有事件的年份也列出來。
  - **選取行為者**（再點一次、點空白處、Esc、「清除選取」都能取消）：亮出對象、相連的線、現身的事件；右欄逐個對象、逐筆把關係寫成一句話（`NM_SENT`，用詞同 `REL`，只是排成句子），後面附該筆的 `note`，標成**「登錄備註」**——它是策展時寫的說明，不是來源引文，不可標成「依據」。`note` 在行為者檔案頁本來就公開顯示，**用詞不可超出來源**（2026-12-31 複審指出：多筆既有的備註與關係種類和所附的來源對不上，尚未逐筆核對）。
  - **選取事件只標出被記錄的行為者，不亮任何線**（滑過預覽也一樣）：資料沒有記錄行為者之間既有的關係是否與這起事件有關，亮起來會被讀成事件層級的關係。右欄的說法也只能到這裡：「本站沒有記錄它們是否與這起事件有關」——**不可反過來斷言無關**；角色分組不代表分工；沒有參與者的事件只說「本站沒有為這起事件登錄名冊內的行為者」，不替它猜原因。
  - **有選取時以選取為準**：滑過預覽只在沒選取時作用。原本「滑過優先」會讓圖上亮的和右欄寫的對不上（游標剛好停在別的名稱上時，由 `?focus=` 進來的選取被蓋掉）。
  - 線上的關係種類標籤只放在不碰到任何名稱、標題與其他標籤的位置，沿線試幾個點都不行就不標（右欄有完整說明）；手機上線短，多數不標。
  - 沒被標出的名稱退成灰字、去掉底色，**不用半透明**（半透明會把對比壓到 3:1 以下，而那些名稱仍可點）。被標出的狀態**不只靠顏色**：框線加粗（內距同時減 1px，大小不變），選取中的名稱另加底線。
  - 「只看有登錄關係的行為者」與選取不互相打架（`hiddenBy()`）：選到被收起來的名稱、或選到的事件有參與者被收起來，會自動取消這個選項；勾選時若目前的選取牽涉到會被收起的名稱，就取消選取。圖上標的和右欄列的永遠是同一批。
  - 右欄重畫後原本被聚焦的按鈕就不存在了，所以從右欄操作（點對象、點事件、清除選取，以及焦點在右欄裡時按 Esc）之後，把鍵盤焦點交給圖上對應的名稱；事件則交給時間軸上那一格（限時間軸展開且在畫面上），否則留在右欄。`focus()` 一律 `preventScroll`。焦點不在右欄時按 Esc 不搬動焦點。
  - 關聯全貌圖裡凡是拿**資料來的值**去查標籤表（角色、類別、所在地、事件類型、關係種類），一律用 `labelIn()`：資料若出現 `constructor`、`__proto__` 這類值，不可取到物件的內建屬性。**站上其他頁（行為者檔案、記錄簿的篩選選單）仍是直接查表**，遇到這類值會印出內建屬性——CI 的值域檢查擋得住正式資料，但前端本身尚未全面改用。
  - 窄螢幕（≤940px）單欄：時間軸與圖例預設收合（摘要列任何寬度都在，載入後才拉寬視窗也打得開），右欄在有選取時從畫面底部浮出，沒選取時不擋住圖。
  - 按鍵走 `pageKeydown`：全站只掛一個 `window` 的 keydown 監聽，各頁登記自己的處理、`route()` 換頁時清掉。掛在 `window` 是因為由連結進來時鍵盤焦點在 `<body>`，掛在頁內容器收不到。
  - 圖下方的 `#net-list` 仍列出同一份明確關係，是鍵盤與螢幕閱讀器的文字途徑；`#/network?focus=<id>` 直接選取並捲到該行為者（行為者頁「關聯實體」一節連過來），沒有任何關係的行為者也選得到。
  - **不再畫共現連結**（同事件／同句被提及）：事件改由時間軸呈現，引文共現留在行為者檔案頁。**已知限制**：兩端離得遠的線很長；鍵盤使用者在圖上選取後，要 Tab 過其餘名稱才到得了右欄裡的按鈕（內容本身會被螢幕閱讀器報讀）；窄螢幕上時間軸在畫面上方、但 Tab 順序在名稱之後。
  - **手機寬度（≤620px）改用清單式**（2027-01-01）：實測 375px 時整頁 6.1 屏、選取後對象全在畫面外、線上沒有任何標示，圖在手機上幾乎不傳達資訊。清單式不量位置也不畫線；類別區塊是原生 `<details id="nm-g-<類別>">`，手機預設收合、寬螢幕一律展開（寬螢幕點標題會被攔下、標題不佔鍵盤停留點）；選取行為者、搜尋命中、或由 `?focus=` 進來時，展開它所在的類別；說明面板照舊從底部浮出。同一個媒體查詢的 `change` 事件即時切換（轉向、拉動視窗），狀態寫在 `#nm-page` 的 `.list` class 上——樣式只認這個 class（`.only-wide`／`.only-list` 切換講「線」的說明與選項），畫面和程式才不會各走各的。整頁縮到約 2.4 屏。
  - **2027-01-01 起放上主導覽**（分頁「關聯」）。頁尾原本的入口拿掉（不留兩個同層級的入口），行為者檔案「關聯實體」一節的連結照舊。當初降級的理由是力導向圖難讀、線的意思不明；畫法改過、關係記錄逐筆核對過之後，這兩點已不成立。
- **「← 返回」**：連結本身不變（另開分頁、複製連結照常）；若上一個站內頁面正是它要回去的清單，改用 `history.back()`，清單會回到原本的捲動位置與篩選（`NAV.prev`／`normHash()`）。
- **冒煙測試**：`pipeline/test_frontend_smoke.py` 在 node 的假 DOM 裡用真實 db.js 走訪每一頁（每個行為者／事件／敘事＋各清單＋錯誤頁），並觸發搜尋、篩選、頁內目錄、展開收合、角色篩選、關聯全貌圖的選取與標示，另以壞資料驗證開機行為。**期望值一律由資料推得，驗內容而不只驗反應**：每一頁該列出的連結一個都不能少（行為者頁的事件／關聯／宣稱數、事件頁的參與者／敘事／來源、敘事頁的事件／上下層、來源頁每份來源的引用處與排序）、選單的選項等於資料裡的值、篩選後的列數等於資料算出的數、目錄的每個按鈕捲到並聚焦自己那一節、展開收合「開→關→開」每一步的狀態、關聯全貌圖上每個行為者恰一次且在自己的類別區塊、每對關係恰一條線且線型正確、選取後亮出的對象／線／事件與右欄逐筆關係（含方向與依據）都等於資料。假 DOM 的紀律：要取的 id 必須真的在渲染出的 HTML 裡、載入器必須指向 data/db.js 且真的掛上文件、同一份 HTML 查到同一批假元素、元素內的 `querySelector` 真的比對該節 HTML、前提不成立時明確失敗。假元素預設都回報同一個方框；要驗「線接在哪個名稱標籤上、線上的字有沒有壓到名稱」時，用 `opts.rectOf` 給每個元素各自的位置（`opts.hover`／`narrow`／`reduced` 則模擬有滑鼠、手機寬度、減少動態）。換頁時頁內的假元素是全新的、舊的標成 `isConnected = false`；`ResizeObserver` 只通知真的有在觀察元素的那幾個（含已離開的頁面註冊的），所以「沒有真的觀察」「離開後仍重算」都驗得到。比對右欄時句子與備註要在**同一筆**裡比（各自在右欄找得到不算數——備註掛到別筆底下就是把話安到別的主張上）。同理，事件名單要比「每個角色標題底下是不是正是該角色的行為者」，文字清單要連動詞一起比；讀者看到的標籤（類別、角色、關係、事件類型）在測試裡另寫一份對照，不向前端借。假元素的 `focus()` 只對可聚焦的元素有效、`<details>` 的展開狀態照 HTML、`resize(el)` 只通知觀察該元素的監聽；`media(on)` 模擬視窗變窄或變寬（媒體查詢的假物件會記住誰在監聽 `change`）。**假 DOM 不套樣式**：純樣式的行為（收起名稱、關掉關係線）只能驗規則在不在，效果要在真實瀏覽器看。互動直接呼叫監聽函式，**驗不到「事件到底送不送得到」**——Esc 掛錯地方就是在真實瀏覽器才發現的，所以新互動仍要實機按一次。**這支測試本身有沒有效，用 `python3 scripts/mutate_frontend_smoke.py` 檢查**：它把一批已知會傷到讀者的改壞方式逐一套到 index.html 的暫存副本上，每一種都必須讓冒煙測試失敗（手動執行、CI 不跑）。改了冒煙測試或新增前端功能時要跑，並替新功能加一條改壞方式。
- **版本資訊不手寫**：數量由前端從陣列算，更新日讀 `meta.updated`（`dbmeta.stamp()` 於寫入時戳記）。
- 引文共現、關聯全貌圖都在這檔算。**共同被提及 ≠ 有關係**：圖說與檔案頁都明講。

---

## 10. STIX 匯出（export_stix.py）

整本 db.js → 單一 bundle。

- id 走**同一個 `pipe.sid`**，key 取自 `pipe.canonical_key()`；改過名的記錄把原名輸出在 `aliases`。
- 關係型別**通透**：`runs / operated-by / subsidiary-of / attributed-to` 各自保留語意，不壓成泛用邊。（曾因讀錯 `target_id` 導致人工關係整批靜默丟失。）
- `_uncited()` 檢查每個物件都被某 report 引用（骨幹的 grounding ＝被引用，不是逐字引文）。
- `attributed-to` **只能來自 db**（即人工核可），匯出不自行建立。

---

## 11. 不變量與紅線（總表）

這些是專案的憲法。碰到判斷邏輯要改，先確認沒有踩到，且**改動必附 golden test**。

| 紅線 | 實作位置 | 保護什麼 |
|---|---|---|
| **span-check** | `extract.py` `span_check` | 模型講不出原文出處的 → 一律丟。擋幻覺。 |
| **名冊閘** | `pipeline.py` `project` 宣稱閘 ＋ curate `auto_gate` | 沒登錄的名字不出現。約 60% 模型產出在此丟棄。 |
| **歸因人工核可** | derive 只建候選；curate `compile --yes` 才落地 | `attributed-to` 是最強主張，永不自動發布。 |
| **模型無關** | derive 只吃 verbatim span | 換模型不改判斷。 |
| **id 決定性** | `pipeline.py` `sid`／`canonical_key` | 改顯示名稱不換公開 bundle 的 id，下游不產生分身。 |
| **domestic-named 從嚴** | `sensitivity` 欄位 ＋ auto_gate | 在地具名個人/媒體一律人工。 |
| **發布可逆** | curate source-scoped upsert | 撤下/重編一個來源不影響其他來源。 |
| **引用量上限** | `check_quote_coverage.py` ＋ curate `compile` 警告 | 同一篇原文被逐字公開的聯集 ≤ 25%（內部風險門檻，非法律安全線；§52／§65）、且每則 claim 須為原文逐字；查不到原文＝未驗證，不算通過。 |

---

## 12. 測試紀律

36 個 `pipeline/test_*.py`，**每條紅線都鎖成回歸測試**：（下列為其中幾支）

- `test_extract_span` — span-check fail-closed
- `test_derive_redline` — 放大/呼應不歸因、不升 threat-actor
- `test_derive_attribution_direction` — 主動/被動歸因方向
- `test_derive_attribution_endpoints` — 端點必須具名
- `test_attribution_publish` — 歸因出口與狀態章
- `test_claim_gate_start` / `test_claim_snap` — 宣稱閘三分
- `test_register_st` / `test_strict_match` — 簡繁只提建議、短名保護
- `test_export_stix` — 型別通透、id parity、grounding
- `test_stix_id_stability` — 改名不換 id（對照 2026-12-31 的 id 基準；整本與逐篇）
- `test_db_invariants` — db.js 的形狀（欄位型別表）與參照完整性
- `test_frontend_smoke` / `test_frontend_style` — 前端逐頁渲染與互動（期望值由資料推得）；樣式規則（對比、字級、色碼、圓角、觸控目標）

一鍵跑：

```bash
for f in pipeline/test_*.py; do python3 "$f" >/dev/null 2>&1 && echo "✅ $(basename $f)" || echo "❌ $(basename $f)"; done
```

---

## 13. Quickstart

**看記錄簿**（no-store 本機伺服器，避免瀏覽器快取舊 db.js）：

```bash
python3 serve.py 8062      # 開 http://localhost:8062/index.html
```

**跑生產迴圈**（抽取 → 佇列）。金鑰是團隊共用、額度有限——跑真實用量前先估算並取得授權：

```bash
NW_LLM_PROVIDER=openai \
NW_LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai \
NW_LLM_MODEL=gemini-3.7-flash \
NW_LLM_OUTPUT_MODE=json \
NW_LLM_TIMEOUT=180 \
NW_LLM_CACHE_DIR=pipeline/.request_cache \
NW_LLM_API_KEY="$(security find-generic-password -a netweaver -s gemini-api-key -w)" \
  python3 pipeline/run_loop.py --no-ingest --doc-timeout 600 --max-assertion-windows 12 --match <raw_id>
```

**審核與發布**：

```bash
python3 pipeline/register.py roster              # 看未登錄的行為者候選
python3 pipeline/register.py add-actor --id ... # 登錄（詳見 register.py -h）
python3 pipeline/curate.py auto --dry-run       # 看哪些能自動發布
python3 pipeline/curate.py auto                 # 執行自動發布
python3 pipeline/curate.py approve <raw_id>     # 人工核可一篇
python3 pipeline/curate.py compile <raw_id>          # 發布（含歸因要加 --yes）
python3 pipeline/curate.py judge                # 補判碼判不準的宣稱可讀性
python3 pipeline/export_stix.py                 # 整本匯出 STIX bundle
```

`run_loop.py`：`--no-ingest`（只處理現有 raw/）｜`--dry-run`（不呼叫 LLM）｜`--limit N`｜`--match <raw_id>`（可重複）｜`--doc-timeout`／`--max-cold-calls`／`--max-assertion-windows`（壓 fan-out）。

---

## 14. 文件地圖

| 想知道 | 看這份 |
|---|---|
| 產品是什麼、免責、怎麼看 | 根 [README.md](../README.md) |
| **程式怎麼運作（本檔）** | `docs/ENGINEERING.md` |
| 設計決策、路線、已定案摘要 | [ARCHITECTURE.md](ARCHITECTURE.md) |
| 資料模型欄位 | [SCHEMA.md](SCHEMA.md) |
| STIX 中介格式規格（抽取的靶） | [STIX-PROFILE.md](STIX-PROFILE.md) |
| 抽取品質評測方法與基線 | [EVAL.md](EVAL.md) ／ gold 契約 [GOLD.md](GOLD.md) |
| 管線指令參考、provider 切換 | [pipeline/README.md](../pipeline/README.md) |
| 對外交接敘事（人機分工） | [HANDOVER.html](HANDOVER.html) |
| production 化待辦 | [LOOP_BACKLOG.md](LOOP_BACKLOG.md) |
