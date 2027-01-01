#!/usr/bin/env python3
"""敘述角色標記：清單列名不得被標成「描述其行為」。

記錄簿的框架是「FIMI 行為者」，所以「描述其行為」這個標籤帶有份量。IORG 的
報告裡常出現「某某媒體跟進報導」的清單，那是在說明資訊如何擴散，不是在指
該媒體做了什麼——標錯會讓一般新聞報導讀起來像參與。

實測（IORG〈蔡麥會後中共軍演相關8項可疑論述〉）：
  「當日，聯合新聞網（12:40）、自由時報（16:44）亦跟進報導此動畫影片。」
名字後面卡了時間戳才接頓號，原規則要求緊接，於是漏判成 desc。

同時鎖住反向：真正描述行為的句子（粉專群聚發文）仍須是 desc，不可因為
放寬而被誤標成列名。
用法：python3 pipeline/test_claim_kind.py（exit 0＝過）
"""
import re, json, pathlib, subprocess

root = pathlib.Path(__file__).resolve().parent.parent
body = max(re.findall(r"<script>(.*?)</script>", (root / "index.html").read_text(encoding="utf-8"), re.S), key=len)
lines = body.split("\n")
try:
    a = next(i for i, l in enumerate(lines) if l.startswith("  function reEsc("))
    b = next(i for i, l in enumerate(lines) if l.startswith("  function claimKind("))
    c = next(i for i in range(b, len(lines)) if lines[i] == "  }")
except StopIteration:
    print("✗ 在 index.html 找不到 reEsc／claimKind"); raise SystemExit(1)
SRC = "\n".join(lines[a:c + 1])

CASES = [
    # 並列的主詞＋施為動詞（國安局報告的句型）：是在描述這些機關的作為，不是清單列名。
    # 2026-12 實測有 6 條這樣的宣稱被標成「列為網絡成員」，等於把對機關最關鍵的一句排到後面。
    ("desc", "網信辦", "中共網信辦、國安部及解放軍政治工作部等單位，指導「中科天璣」、「美亞柏科」等科技公司，利用「爬蟲技術」大量蒐集網路資料。",
     "並列主詞＋「等單位，指導」→ 描述其作為"),
    ("desc", "國安部", "中共網信辦、國安部及解放軍政治工作部等單位，指導「中科天璣」、「美亞柏科」等科技公司，利用「爬蟲技術」大量蒐集網路資料。",
     "排在清單中間的主詞也一樣"),
    ("desc", "公安部", "（一）虛假網站：中宣部、公安部透由「海訊社」、「海賣」及「虎牙」等公關公司，創建虛假網站。",
     "主詞前有頓號、後面直接接動詞"),
    ("desc", "中共外交部", "如中共外交部、\n《環球時報》設立「朝陽少俠」\n、\n「補壹刀」等分\n身帳號，大量散播打擊臺美關係爭訊",
     "句首有「如」、句中夾 PDF 換行"),
    ("desc", "《環球時報》", "如中共外交部、\n《環球時報》設立「朝陽少俠」\n、\n「補壹刀」等分\n身帳號，大量散播打擊臺美關係爭訊",
     "同一句的第二個主詞"),
    ("member", "央視新聞", "東部戰區發布的貼文，有13個媒體和大V共同轉分享，包括央視新聞、央廣軍事、鎮江民生頻道等。",
     "擴散清單（轉分享不是施為動詞）→ 仍是列名"),
    ("member", "聯合新聞網", "當日，聯合新聞網（12:40）、自由時報（16:44）亦跟進報導此動畫影片。",
     "名字後卡時間戳再接頓號 → 仍是清單列名"),
    ("member", "聯合新聞網", "台灣新聞媒體跟進報導，包含自由時報、中央社、民視新聞網、聯合新聞網、中廣新聞網。",
     "標準清單"),
    ("member", "TVBS", "提及軍演的 YouTube 影片主要來自台灣新聞媒體頻道，依序為 TVBS、旺中集團、三立。",
     "名字後直接接頓號"),
    ("desc", "無色覺醒", "當日 12:15 旺中集團粉專「無色覺醒」「正常發揮」「大新聞大爆卦」「頭條開講」亦群聚發表訊息內容完全相同的貼文。",
     "真正描述行為者作為 → 不可被誤標成列名"),
    ("desc", "郭正亮", "郭正亮在節目中認為美國是在「引誘你（中國）來打（台灣）」。",
     "描述發言 → desc"),
    ("cite", "環球時報", "根據環球時報的報導，該演習已於當日結束。", "被引為消息來源"),
    # 英文句：逗號是文法停頓，不是清單分隔（2026-12 實際誤標三句；誤標會把關鍵證據排到後面、顯示變淡）
    ("desc", "Noxparable", "Noxparable, almost certainly run from the PRC, ridiculed the DPP in AI-generated videos viewed over 10 million times.",
     "英文：名字後的逗號接同位語 → 描述"),
    ("desc", "Borderless Group", "We are almost certain that these accounts are operated by the Borderless Group, as they post large numbers of links to the Borderless Group’s domains.",
     "英文：名字後的逗號接子句 → 描述"),
    ("desc", "Borderless Group", "This paper contributes to research on the Borderless Group (无边界集团), a PRC content farm with documented ties to the CCP government.",
     "英文句夾中文括號註記 → 仍照英文規則"),
    ("member", "New Generation Rebellion", "The network operated several pages, such as Taiwan Gossip Net and New Generation Rebellion, that claimed to be run by Taiwanese volunteers and nationals.",
     "英文 such as 例示 → 列名"),
    ("member", "Haixun", "The newswires, including Haimai, Haixun, and Huya, republished the story.", "英文 including 列舉的中間項 → 列名"),
    ("member", "Huya", "The newswires, including Haimai, Haixun, and Huya, republished the story.", "英文 including 列舉的最後一項 → 列名"),
    ("member", "Huya", "Sites, e.g., Huya.", "英文 e.g. 例示 → 列名"),
    ("desc", "Haixun", "The newswires were run by Haimai, Haixun, and Huya.", "沒有例示詞的逗號並列（在描述它們的作為）→ 描述，寧可不降級"),
    ("desc", "Huya", "On Tuesday, Huya, a broadcaster, apologized.", "夾在逗號間的同位語 → 描述"),
    ("desc", "Huya", "The report covers platforms including Alpha, but Huya denied involvement.", "例示詞之後跨到下一個子句 → 描述"),
    ("desc", "Huya", "Sources including Huyana spoke.", "名字只是另一個字的一部分 → 描述"),
    ("member", "Haixun", "平台：Borderless Group、Haixun、Noxparable。", "中英混排的頓號列舉 → 走中文規則，列名"),
    # 名字後面接動作 → 描述（Codex 第二輪複審的反例）
    ("desc", "Huya", "After interviewing sources including Alpha, Huya retracted its report.", "前導片語後的主詞 → 描述"),
    ("desc", "Huya", "The report covers platforms including Alpha, and Huya denied involvement.", "「, and」帶出獨立子句 → 描述"),
    ("desc", "Huya", "The evidence includes Huya fabricating interviews.", "例示詞後接的是它的作為 → 描述"),
    ("desc", "Huya", "Huya disputed the report, which includes Huya_TV.", "Huya_TV 不是 Huya → 描述"),
    ("desc", "Huya", "Huya removed posts about 甲、乙 on Tuesday, Huya confirmed.", "句中別處的頓號不改變判斷 → 描述"),
    ("member", "Huya", "Two platforms were named, namely, Alpha and Huya.", "namely 後有逗號 → 列名"),
    ("member", "Huya", "The sites included Alpha (TW), Huya and Beta.", "前一項帶括號註記 → 列名"),
    ("cite", "Reuters", "According to Reuters, the accounts were removed in October.", "英文引述 → 引為消息來源"),
    ("desc", "Noxparable", "", "空字串不出錯"),
]
js = SRC + "\nconsole.log(JSON.stringify(%s.map(([a, t]) => claimKind(t, a))));" % json.dumps(
    [[a, t] for _, a, t, _ in CASES], ensure_ascii=False)
p = pathlib.Path("/tmp/_kind_test.js"); p.write_text(js, encoding="utf-8")
out = subprocess.run(["node", str(p)], capture_output=True, text=True)
if out.returncode != 0:
    print("✗ node 執行失敗：", out.stderr[:400]); raise SystemExit(1)
got = json.loads(out.stdout)
fails = [f"{why}｜want={w} got={g}｜{t[:34]}" for (w, _a, t, why), g in zip(CASES, got) if w != g]

print("敘述角色標記（清單列名 vs 描述行為）")
for (w, _a, _t, why), g in zip(CASES, got):
    print(f"  {'✓' if w == g else '✗'} {g:<7} {why}")
if fails:
    print("✗ 失敗："); [print("   -", f) for f in fails]; raise SystemExit(1)
print("✓ 通過")
