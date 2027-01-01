# NetWeaver — 台灣境外資訊操弄記錄簿

> 一個**概念驗證 (PoC)**：把台灣面對的境外資訊操弄與干預（FIMI, Foreign Information Manipulation and Interference）中、**已被公開研究記錄**的攻擊者與協力者，整理成一本可瀏覽的「記錄簿」。
> 靈感來自歐盟 EEAS 的 FIMI 威脅框架與 EUvsDisinfo 資料庫，但以**實體（行為者）為中心**、輕量呈現給大眾。

## 這是什麼

- **記錄簿（Gallery）**：每個行為者一張卡片，可依角色（攻擊者／協力者／放大者）、類別、所在地篩選，並可排序（登錄順序、最近登錄、事件數、宣稱數）；搜尋涵蓋名稱、摘要與**逐字宣稱**，只在宣稱裡命中時卡片會顯示命中的那一段。手機上分批顯示。
- **檔案頁（Dossier）**：單一行為者的完整檔案——別名、說明、來源與宣稱、證據指標、**現身於哪些事件**、引文共現、關聯實體；頂端有頁內目錄，來源預設只展開宣稱最多的前三份。
- **事件**：事件清單可搜尋並依類型、年份篩選；事件頁列出說明、涉及的敘事、依本站角色分類分組的參與者與來源。
- **敘事**：研究者歸納的論述類型（含上下層分類），以及標記了它的事件。
- **來源**：本站引用的每一份報告，可看它被哪些行為者檔案、事件與敘事引用。
- **關於**：如何閱讀本站（角色、信心、在地具名、宣稱小標的說明）、資料下載（STIX 2.1）與回報錯誤的連結。
- **關聯全貌圖**：名冊裡每個行為者都在圖上，依類別分區（分區只表示類別，不表示指揮或上下游）。線是人工登錄的明確關係，線型分四種（操作／隸屬、技術供應、關聯、人工核可的歸因）；右側是事件時間軸。點一個行為者，會亮出它的對象、相連的線與現身的事件，並逐筆列出關係與登錄時的備註；點一個事件，只標出被記錄的行為者（不亮線）。觸控與鍵盤都可用。圖下方另有全部關係的文字清單（不含備註），供鍵盤與螢幕閱讀器使用。手機寬度改用清單式：不畫線，類別預設收合，點名稱由底部面板列出它的關係與事件。入口在導覽列的「關聯」分頁與行為者檔案。

## ⚠️ 定位與免責

本專案記錄的是「**在公開的境外資訊操弄研究中被點名的行為者**」，**不是法律上的指控或定罪**。
實體間關係屬**描述性**（如「共同現身」「供應技術」），**未做正式歸因（attribution）主張**。
每筆關鍵內容都附上來源，歡迎查證；如有錯誤或爭議，以原始來源為準。最敏感的在地個人／媒體採從嚴收錄、中性框架。

## 怎麼看

直接用瀏覽器打開 `index.html` 即可（純前端、無需後端、可離線）。
資料以動態注入的 `<script>` 標籤載入 `data/db.js`（帶時間戳破快取），避免 `file://` 的 CORS 問題；若偏好用伺服器：

```bash
cd NetWeaver && python3 serve.py 8062
# 開 http://localhost:8062/index.html
```

> 用 `serve.py`（送 `Cache-Control: no-store`）而不是 `python3 -m http.server`：後者只送
> `Last-Modified`，瀏覽器會啟發式快取舊的 `data/db.js`，發布後打開看到的是上一版、且畫面毫無徵兆。

## 檔案結構

```
NetWeaver/
├── index.html        # 單檔前端 app（含 CSS/JS、關聯全貌圖）
├── serve.py          # 本機預覽伺服器（送 no-store，避免快取舊 db.js）
├── data/
│   ├── db.js            # 唯一資料來源：window.NETWEAVER_DB = { entities, events, sources, narratives, meta }
│   ├── registry.yaml    # 人工核可的來源 allowlist（信任落點）
│   ├── roster_ignore.json  # 「不是行為者」的忽略清單
│   └── claim_verdicts.json # 宣稱可讀性的語意裁決（可人工覆寫）
├── pipeline/         # 抓取→篩選→抽取→判斷→審核→發布→匯出 產線（見 docs/ENGINEERING.md、pipeline/README.md）
├── docs/
│   ├── ENGINEERING.md   # 工程指引（程式怎麼運作、模組邊界、紅線、quickstart）
│   ├── ARCHITECTURE.md  # 設計決策與路線
│   ├── SCHEMA.md        # 資料模型 + 與 STIX/DISARM 的對照
│   ├── STIX-PROFILE.md  # 中介格式規格（抽取的靶）
│   └── HANDOVER.html    # 對外交接敘事
└── README.md
```

## 給工程師

這份 README 是產品面。**程式怎麼運作，看 [`docs/ENGINEERING.md`](docs/ENGINEERING.md)**——模組邊界、資料流、三條紅線與不變量、測試紀律、quickstart 全在那。

一句話：一條單向管線把報告原文變成合法 STIX 2.1，再投影成 `data/db.js`；LLM 只在抽取那一段做逐字抽取，其餘全是可測試的純函式。心法是「模型抽取、碼判斷、人決定」。

> 下面「怎麼加資料」講的是**手動編輯 db.js**（PoC 早期的做法）。實際的資料現在多半經 `pipeline/`
> 的抽取→審核→發布流程進來，見 ENGINEERING.md 的 Quickstart 與 [`pipeline/README.md`](pipeline/README.md)。
> 手動編輯仍可用於人工策展的骨幹資料。

## 怎麼加資料（手動策展骨幹）

編輯 `data/db.js`，依 `docs/SCHEMA.md` 的結構新增 `entities` / `events` / `sources` / `narratives`。
要點：
- `entity.event_ids` 與 `event.participant_ids` 要**雙向一致**。
- 每筆關鍵宣稱掛 `source_ids`，且 `sources[].url` 必須真實可查。
- 誠實標記 `confidence`（high / medium / low）。

## 資料來源

每筆行為者、事件、關係的關鍵宣稱都掛 `source_ids`，前端會顯示來源連結供查證（目前 <!-- STATS-A:BEGIN -->**45 個來源機構**、**95 筆報告記錄**、**895 條逐來源宣稱**<!-- STATS-A:END -->——機構是 allowlist 單位，一個機構可產出多份報告）。主要類別如下（完整機構清單見本節末，由 `data/registry.yaml` 自動生成）：

- **政府公開報告**：國家安全局 (NSB)、美國司法部 (DOJ)
- **台灣公民社會研究／數位調查**：
  - IORG 台灣資訊環境研究中心（敘事分類、月報具名放大者）
  - Doublethink Lab 台灣民主實驗室（CIB 網絡、GoLaxy、China Index）
  - **FactLink 數位素養實驗室**（數位調查／OSINT——東部戰區融媒體宣傳網絡、蝴蝶攻擊、中國對日敘事、暗網假文件 hack-and-leak 等案例）
- **國際平台威脅報告**：Meta、Google／Mandiant（GLASSBRIDGE / HaiEnergy / DRAGONBRIDGE）、Microsoft MTAC
- **國際研究機構**：Graphika、ASPI、Citizen Lab（PAPERWALL）、Recorded Future、Global Taiwan Institute、Vanderbilt（GoLaxy 文件）、Jamestown Foundation、Institute for Strategic Dialogue (ISD)、Lowy Institute、ChinaPower (CSIS)、CyberCX
- **新聞媒體佐證**：報導者、自由時報、中央社、CNBC、紐約時報、ProPublica 等

<!-- SOURCES:BEGIN（此區塊由 scripts/gen_source_appendix.py 從 data/registry.yaml 生成，勿手改） -->
<details>
<summary><b>完整來源清單</b>（45 個機構；自動輪詢 (RSS) 13／人工觸發 31／存檔匯入 1）——點開</summary>

> 這是全部**機構**層級的 allowlist（`data/registry.yaml`）。實際掛上宣稱的是**報告記錄**（`data/db.js` 的 `sources[]`）——一個機構可產出多份報告，故報告數多於機構數。逐源授權見 `db.js` 的 `sources[].license` 與 STIX 的 `x_netweaver_license`。

**政府／官方報告**（3）

| 機構 | 層級 | 取得 |
|---|:--:|---|
| [國家安全局 NSB](<https://www.nsb.gov.tw>) | A | 人工觸發 |
| [US ODNI — Annual Threat Assessment](<https://www.odni.gov/>) | A | 人工觸發 |
| US DOJ | A | 人工觸發 |

**平台威脅情資**（5）

| 機構 | 層級 | 取得 |
|---|:--:|---|
| [Anthropic — Threat Intelligence](<https://www.anthropic.com/news>) | A | 人工觸發 |
| Google TAG / Mandiant | A | 人工觸發 |
| Meta — Adversarial Threat Reports | A | 人工觸發 |
| Microsoft Threat Analysis Center (MTAC) | A | 人工觸發 |
| [OpenAI — Threat Intelligence](<https://openai.com/index/disrupting-malicious-ai-uses/>) | A | 人工觸發 |

**研究機構／智庫／NGO**（17）

| 機構 | 層級 | 取得 |
|---|:--:|---|
| ASPI | A | 自動輪詢 (RSS) |
| [DFRLab (Atlantic Council)](<https://dfrlab.org/>) | A | 自動輪詢 (RSS) |
| [EU DisinfoLab](<https://www.disinfo.eu/>) | A | 自動輪詢 (RSS) |
| [Doublethink Lab](<https://medium.com/doublethinklab>) | A | 自動輪詢 (RSS) |
| [FactLink 數位素養實驗室](<https://factlink.tw>) | A | 自動輪詢 (RSS) |
| Graphika | A | 人工觸發 |
| [IORG 台灣資訊環境研究中心](<https://iorg.tw>) | A | 人工觸發 |
| [Alliance for Securing Democracy / Hamilton 2.0 (GMF)](<https://securingdemocracy.gmfus.org/>) | B | 人工觸發 |
| ChinaPower (CSIS) | B | 自動輪詢 (RSS) |
| CyberCX | B | 人工觸發 |
| Global Taiwan Institute | B | 自動輪詢 (RSS) |
| HRW | B | 人工觸發 |
| Institute for Strategic Dialogue | B | 人工觸發 |
| Jamestown Foundation | B | 自動輪詢 (RSS) |
| Lowy Institute | B | 人工觸發 |
| [NewsGuard](<https://www.newsguardtech.com/>) | B | 自動輪詢 (RSS) |
| Recorded Future | B | 自動輪詢 (RSS) |

**事實查核**（2）

| 機構 | 層級 | 取得 |
|---|:--:|---|
| [台灣事實查核中心 Taiwan FactCheck Center](<https://tfc-taiwan.org.tw/>) | A | 自動輪詢 (RSS) |
| [Japan Fact-check Center (JFC)](<https://factcheckcenter.jp/>) | B | 自動輪詢 (RSS) |

**學術**（4）

| 機構 | 層級 | 取得 |
|---|:--:|---|
| Citizen Lab | A | 自動輪詢 (RSS) |
| Vanderbilt Institute of National Security | A | 人工觸發 |
| [Clemson Media Forensics Hub](<https://www.clemson.edu/centers-institutes/watt/hub/>) | B | 人工觸發 |
| [Stanford Internet Observatory (archived)](<https://github.com/stanfordio/publications>) | B | 人工觸發 |

**下架資料集（帳號證據層）**（1）

| 機構 | 層級 | 取得 |
|---|:--:|---|
| [X/Twitter — State-Backed Information Operations Archive](<https://archive.org/details/X_Twitter_Information_Operations>) | A | 存檔匯入 |

**媒體／通訊社（事件佐證）**（11）

| 機構 | 層級 | 取得 |
|---|:--:|---|
| 中央社 CNA | B | 人工觸發 |
| CNBC | B | 人工觸發 |
| Focus Taiwan | B | 人工觸發 |
| 自由時報 | B | 人工觸發 |
| NYT | B | 人工觸發 |
| ProPublica | B | 人工觸發 |
| 風傳媒 Storm | B | 人工觸發 |
| Taipei Times | B | 人工觸發 |
| Taiwan Gazette | B | 人工觸發 |
| TVBS | B | 人工觸發 |
| 報導者 The Reporter | B | 人工觸發 |

**對手方官媒（對照，不當事實）**（1）

| 機構 | 層級 | 取得 |
|---|:--:|---|
| 環球時報 Global Times | C | 人工觸發 |

**背景查證**（1）

| 機構 | 層級 | 取得 |
|---|:--:|---|
| Wikipedia | C | 人工觸發 |

</details>
<!-- SOURCES:END -->

## 授權

這個 repo 的內容分成**三種範圍**，各自適用不同條件：

- **程式碼**（`pipeline/`、`index.html`、`serve.py` 等本專案自寫的部分）：**MIT**，見 [`LICENSE`](LICENSE)。
- **第三方內容**（`data/` 與匯出的 STIX bundle 中，來自各來源的逐字引述等）：**不適用 MIT，也未被重新授權。** 逐來源宣稱是**公開研究報告的短段逐字引述**，加註出處並連回原文；這些內容的著作權（如有）仍屬各原始來源——我們不主張，也無從授予。再利用者須自行遵守各原始來源的條件。
  - **我們主張的是「合理引用」，不是來源授權**：多數來源並未授予任何再利用權利（著作權預設、"all rights reserved"）。NetWeaver 為報導、評論、研究之必要，在合理範圍內引用已公開發表之著作，所據的是《著作權法》**第 52 條**（引用的例外）；依**第 64 條**另負**明示出處**之義務（我們逐則標註並連回原文）。引用是否「合理」，依**第 65 條**須就個案**審酌一切情狀**（利用之目的及性質、著作之性質、所利用之質量及其占整個著作之比例、對著作潛在市場與現在價值之影響），**沒有任何固定百分比可以保證合法**。以上是本專案的立場與作法，**不是法律意見，也不是合法性保證**。`sources[].license` 的 **`cite-with-attribution` 是 NetWeaver 的簡稱**（意為「我們引用並註明出處」），**不是來源授予的授權**。
  - **來源有明確授權條款者**僅 `cc-by-sa` 與 `platform-terms`：`cc-by-sa`（目前為 3 條維基百科條目）本庫僅列為**參考出處，未複製、翻譯或改寫其內文**，因此不適用 CC BY-SA 的條件；日後若要複製或改作其內容，須完整遵守 CC BY-SA 4.0 §3——標示作者、版權聲明、授權及連結，並註明是否有修改；改作成果須以相同授權（或其後續版本／相容授權）釋出，且不得附加額外限制。`platform-terms` 目前沒有任何 claim。
  - **`gov-open` 是我們的內部分類，不是來源授予的授權**：指政府機關公開發布的文件，視為「預期可自由引用」。其著作權地位依各法域而異——例如《著作權法》§9 僅涵蓋列舉的類別（公文等），並非所有政府產出的著作都不受保護；美國 17 U.S.C. §105(a) 原則上不對「美國政府的著作」給予著作權保護，但政府仍可持有受讓取得的著作權，且 §105(b)–(d) 另規定特定國防與情報學院的文職教師，其學術著作歸作者所有——因此我們對這類來源**仍照樣註明出處、只取短引用**。
  - **數量紀律**：只取短證據引用；單篇原文「逐字聯集覆蓋率」以 **25% 為內部風險門檻**（用來提早發現疑似過量，**不是法律安全線**），由 [`pipeline/check_quote_coverage.py`](pipeline/check_quote_coverage.py) 把關：同時複查每則引文仍為原文逐字子字串，並**把查不到原文的來源明講為「未驗證」**（不當作通過）；`curate.py compile` 發布後會自動對本次寫入的來源出警告（只警告、由人決定）。因 claim 的佐證原文不進 repo，此檢查只在本機跑、不在 CI。
  - **逐源授權機器可讀**：`data/db.js` 的 `sources[].license`、STIX bundle 每個 `report` 物件的 `x_netweaver_license`；governance 面另見 [`data/registry.yaml`](data/registry.yaml)。**再利用資料者須自行遵守各原始來源的授權。**
- **NetWeaver 自己產出的部分**（資料結構、實體的中性 summary 與分類等「彙整」）：以 **CC BY 4.0** 提供，惟不覆蓋上述第三方內容。

授權不改變「記錄非指控」的定位（見上方免責）：收錄不代表法律指控，內容以原始來源為準。

## 已完成（相對於初版 PoC）

初版是「手動編輯 `db.js`」的靜態記錄簿；目前已長出一條**自動化產線與治理層**（機制詳見 [`docs/ENGINEERING.md`](docs/ENGINEERING.md)）：

- **抓取→篩選→抽取→判斷→審核→發布產線**：公開報告 RSS／PDF 落地、詞表相關性閘、LLM 逐字抽取（span-check fail-closed）、碼判關係與信心、名冊人工閘、以來源為單位安全 upsert。
- **歸因人工核可紅線**：`attributed-to` 只能逐則人工核可才落地；逐篇 STIX bundle 帶核可狀態章。
- **匯出 STIX 2.1**（原 roadmap 項目，已做）：整本 `db.js` → 單一 bundle（id 固定、改顯示名稱也不變，關係型別通透），與 OpenCTI／FIMI-ISAC 生態互通。見 `pipeline/export_stix.py`。

## STIX 下載／OpenCTI 接入

整本記錄簿匯出為單一 **STIX 2.1 bundle**，公開可直接取用，且每次 push 到 main 由 CI 自動重匯、與 `data/db.js` 同步：

```
# 原始檔（下游程式直接吃這個）
https://raw.githubusercontent.com/wcl-dev/NetWeaver/main/pipeline/out/netweaver-db.stix.json
# Pages 路徑（同一份）
https://wcl-dev.github.io/NetWeaver/pipeline/out/netweaver-db.stix.json
```

- **內容**：行為者（`identity` / `intrusion-set` / `x-dad-channel`）、行動（`campaign`）、敘事（`x-dad-narrative`）、來源（`report`）與其間關係。id 為決定性 UUIDv5，改顯示名稱也不會變，下游認得是同一個物件。若另外匯入逐篇 bundle：報告用的是本站登錄的名稱時，兩邊 id 相同；報告用別名稱呼（如「GoLaxy」之於「中科天璣」）時 id 不同，需靠 `aliases` 合併（詳見 [STIX-PROFILE.md §10](docs/STIX-PROFILE.md)）。
- **OpenCTI 接入**：以 connector／URL import 拉上面的 raw URL 即可；沒有 TAXII server，它就是一份靜態 bundle，也可在 Data → Import 手動上傳。
- **自訂型別**：頻道與敘事使用自訂 SDO `x-dad-channel`／`x-dad-narrative`（pending OASIS DAD-CDM），bundle 內含對應的 `extension-definition`；對方系統可能需要額外對應設定，第一次對接請預留除錯時間。
- **歸因標記**：`attributed-to` 關係帶 `x_netweaver_review`（`approved`＋日期／`pending-human-approval`），標明是否已過人工核可紅線；匯出只含 db 裡人工核可的歸因。
- **逐源授權**：每個 `report` 物件帶 `x_netweaver_license`（`cite-with-attribution`／`all-rights-reserved`／`gov-open`／`cc-by-sa`…），下游可據此判斷該來源引文的再利用條款——NetWeaver 只轉述、不重新授權。
- **標記**：含 TLP:AMBER，及一則聲明式 marking「記錄公開研究中被點名者，非法律指控」。完整規格見 [`docs/STIX-PROFILE.md`](docs/STIX-PROFILE.md)。

## 後續擴充方向（roadmap）

尚未做，依「最自然的下一步」排序：

1. **DISARM 戰技標記**：在事件上掛 DISARM TA*/T* TTP，對接國際 FIMI 通用語言。
2. **EEAS 曝光層級**：為頻道型實體加上 official / state-controlled / state-linked / state-aligned 四級分類。
3. **可吃的開放資料**：Cofacts（CC BY-SA，含共享 URL 圖）、Doublethink Lab China Index。
4. **時間軸視圖**與**敘事為中心**的瀏覽。
5. **產線 production 化**：排程、以 production 金鑰承接固定抽取（見 [`docs/LOOP_BACKLOG.md`](docs/LOOP_BACKLOG.md)）。

（資料的擴充與深化為持續進行，不另列為待辦。）

## 狀態

概念驗證階段。資料規模：<!-- STATS-B:BEGIN -->**117 行為者 / 44 事件 / 95 來源 / 35 敘事 / 895 條逐來源宣稱**<!-- STATS-B:END -->（含子敘事樹），整理自 NSB、IORG、Doublethink Lab、FactLink 數位素養實驗室、Mandiant/Google、Meta、Graphika、ASPI、Citizen Lab、Microsoft MTAC、Recorded Future、Jamestown、ISD、Vanderbilt、OpenAI、US DOJ 等公開報告與數位調查。

涵蓋層次（依 `category`）：
- **PRC 攻擊機關**（state-organ）：網信辦、國安部、政工部、網路空間部隊、信息支援部、統戰部、公安部、國台辦、外交部
- **技術／front 供應商**（tech-vendor）：GoLaxy、美亞柏科、科大訊飛、中科點擊、北京星光、一網互通、晴數智慧、沃民高新、長光衛星、硅基智能、歌爾股份、蜜度、出門問問等
- **PR 代理／新聞稿發布**（pr-firm）：海訊社、海賣、虎牙、Times Newswire、World Newswire
- **內容農場**（content-farm）：無邊界集團、密訊、兩岸頭條、觸極者、為你祈福、DURINBRIDGE、假捷克媒體《波希米亞日報》、WeTalk台灣偽裝新聞網站網絡
- **CIB 網絡（帳號、專頁、社團）**（cib-network）：Spamouflage(龍橋/Dragonbridge)、假冒台灣人反民進黨網絡、綠蟬網絡、和坛、Noxparable。來源命名的單次行動或案例（如假外交文件 hack-and-leak、OpenAI 報告點名的各行動、Spamouflage 冒充美國人帳號）登為事件，不列為行為者
- **官媒管道**（state-media，最大類）：央視/CMG、玉淵譚天、海峽之聲、環球時報、新華社、人民日報、中國日報、中國台灣網、觀察者網、東部戰區融媒體中心，及香港受控媒體（origin=HK：鳳凰網、大公文匯網、香港文匯報、中評社）
- **在地放大者（28 個標記 `domestic-named`、中性框架、可一鍵篩除）**：媒體與粉專（旺中、中天、TVBS、聯合報、亞洲衛視，及無色覺醒、大新聞大爆卦、頭條開講等旺中系粉專），及郭正亮、趙少康、蔡正元、館長、侯漢廷等被 IORG／FactLink 點名遭官媒引用放大的名嘴

同時新增記錄簿最早的 **3 則人工核可歸因（attributed-to）**：Spamouflage→公安部、Times Newswire→海賣、為你祈福→無邊界集團。

近期並收錄 PRC 影響力在台灣以外的案例（Doublethink Lab 尚比亞大選報告、OpenAI 針對美國 AI 辯論的 PRC 行動），行為者範圍由台灣-中國擴及 PRC 全球影響。

仍在擴充與校正中；對外發布前需抽查來源 URL 與授權。
