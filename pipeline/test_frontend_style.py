#!/usr/bin/env python3
"""前端樣式守門（純離線，讀 index.html 的 <style> 與 <script>；CI 會跑）。

檢查的是規則，不是特定顏色——換配色、調圓角時，新值會自動被同一套規則檢查：

  ① 對比（WCAG 2.x）：文字色 token（--text／--text-2／--muted／--label／--accent）在會出現的每個底色上 ≥ 4.5:1；
     實色底上的字（--on-accent）在強調色與三個角色色上 ≥ 4.5:1；警示塊的字在其底色上 ≥ 4.5:1；
     角色色與強調色當作圖形（圓點、色條、節點）時在面板上 ≥ 3:1；關聯全貌圖的線色在頁面底色上 ≥ 3:1。
  ② 只有文字色 token 可以當文字色：`color:` 不得用 --muted-2、--accent-dim、--border… 這些對比不足的 token
     （::before／::after 的箭頭、圓點等裝飾除外）。2026-12 體檢的頁尾 3.72:1、搜尋提示字 3.1:1 都是這樣來的。
  ③ 字級不小於 12px。
  ④ 不得有寫死的色碼：<style> 裡除了 :root 的變數定義，<script> 裡的模板與程式，一律用 var(--…)。
     （<head> 的 theme-color 與網站圖示是瀏覽器在套用樣式前就要讀的，例外。）
  ⑤ 圓角一律用級距變數（--r-xs／--r-sm／--r-md／--radius／--r-pill），或 0／50%。
  ⑥ 手指點得到：觸控裝置與窄螢幕上，主要控制項有 44px 的最小高度規則。
  ⑦ 彩色左邊條保持筆直：有 2px 以上彩色左邊條、而其他邊不是同色的區塊，圓角必須「左邊平、右邊圓」
     （`0 X X 0`）或不設圓角——整圈圓角會讓邊條在上下兩端彎成括號（2026-12 把圓角加大時在宣稱區塊上遇到）。
     整圈邊框與左邊條同色的（如警示塊）是完整的圓角框，不在此限。

另含負向自測：每條規則都拿一段故意寫壞的樣式確認抓得到。
用法：python3 pipeline/test_frontend_style.py
"""
import pathlib, re

HTML = (pathlib.Path(__file__).resolve().parent.parent / "index.html").read_text(encoding="utf-8")
STYLE = HTML[HTML.index("<style>") + 7: HTML.index("</style>")]
SCRIPT = max(re.findall(r"<script>([\s\S]*?)</script>", HTML), key=len)

TEXT_TOKENS = {"text", "text-2", "muted", "label", "accent", "on-accent", "warn-text",
               "attacker", "collaborator", "amplifier"}          # 角色色當文字只出現在警示膠囊（見 TEXT_ON）
# 文字 token → 它會出現在哪些底色 token 上
TEXT_ON = {
    "text": ["bg", "panel", "panel-2", "panel-3", "accent-soft"], "text-2": ["bg", "panel", "panel-2"],   # accent-soft：關聯全貌圖選取中的名稱與事件格
    "muted": ["bg", "panel", "panel-2"], "label": ["bg", "panel", "panel-2"],
    "accent": ["bg", "panel", "panel-2", "accent-soft"],
    "on-accent": ["accent", "attacker", "collaborator", "amplifier"],
    "warn-text": ["panel", "warn-soft"], "collaborator": ["warn-soft"],
}
GRAPHIC_ON = {"attacker": ["bg", "panel"], "collaborator": ["bg", "panel"], "amplifier": ["bg", "panel"], "accent": ["bg", "panel"],
              "muted-2": ["bg"], "text": ["bg"]}                 # 關聯全貌圖的線：平時 --muted-2、亮起時 --text，都畫在頁面底色上
RADIUS_OK = re.compile(r"^(0|50%|var\(--(r-xs|r-sm|r-md|radius|r-pill)\))$")
COLOR_LIT = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\([^)]*\)|\bhsla?\([^)]*\)")


def root_tokens(css):
    """:root 裡的色碼變數 → {name: '#rrggbb'}（只收六位色碼；rgba 的半透明底不參與對比計算）"""
    m = re.search(r":root\s*\{([\s\S]*?)\n\s*\}", css)
    body = re.sub(r"/\*[\s\S]*?\*/", "", m.group(1) if m else "")
    return {k: v.lower() for k, v in re.findall(r"--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;", body)}


def _lin(c):
    c /= 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def lum(h):
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def contrast_violations(tok):
    out = []
    for table, floor in ((TEXT_ON, 4.5), (GRAPHIC_ON, 3.0)):
        for fg, bgs in table.items():
            for bg in bgs:
                if fg not in tok or bg not in tok:
                    out.append(f"缺少 token：--{fg if fg not in tok else bg}"); continue
                r = ratio(tok[fg], tok[bg])
                if r < floor:
                    out.append(f"--{fg} 在 --{bg} 上 {r:.2f}:1（需 ≥{floor}）")
    return out


def rules(css):
    """把樣式拆成（選擇器, 宣告區）；@media 內的規則也攤平（:root 除外）"""
    css = re.sub(r"/\*[\s\S]*?\*/", "", css)
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        sel = sel.strip()
        if sel.startswith("@") or sel == ":root":
            continue
        out.append((re.sub(r"^.*\{", "", sel).strip(), body))
    return out


def text_color_violations(css):
    out = []
    for sel, body in rules(css):
        for prop, tok in re.findall(r"(?<![-a-z])(color)\s*:\s*var\(--([a-z0-9-]+)\)", body):
            if tok in TEXT_TOKENS:
                continue
            parts = [s.strip() for s in sel.split(",")]
            if all(re.search(r"::(before|after)$", p) for p in parts):
                continue                                              # 箭頭、圓點等裝飾：圖形 3:1 即可
            out.append(f"{sel[:60]} 以 --{tok} 當文字色")
    return out


def font_violations(css):
    return [f"{sel[:60]} font-size {v}px" for sel, body in rules(css)
            for v in re.findall(r"font-size\s*:\s*([\d.]+)px", body) if float(v) < 12]


def literal_colors(css_or_js, is_css):
    src = re.sub(r"/\*[\s\S]*?\*/", "", css_or_js)
    if is_css:
        src = re.sub(r":root\s*\{[\s\S]*?\n\s*\}", "", src, count=1)
    else:
        src = re.sub(r"//[^\n]*", "", src)
        src = re.sub(r'#/[A-Za-z?=&${}().\-_/ ]*', "", src)          # 路由（#/entity/…）不是色碼
    return sorted(set(COLOR_LIT.findall(src)))


def radius_violations(css):
    out = []
    for sel, body in rules(css):
        for val in re.findall(r"border-radius\s*:\s*([^;]+)", body):
            if not all(RADIUS_OK.match(p) for p in val.split()):
                out.append(f"{sel[:60]} border-radius: {val.strip()}")
    return out


def left_bar_violations(css):
    out = []
    for sel, body in rules(css):
        m = re.search(r"border-left\s*:\s*([\d.]+)px\s+solid\s+var\(--([a-z0-9-]+)\)", body)
        if not m or float(m.group(1)) < 2:
            continue
        ring = re.search(r"(?<![-a-z])border\s*:\s*[\d.]+px\s+solid\s+var\(--([a-z0-9-]+)\)", body)
        if ring and ring.group(1) == m.group(2):
            continue                                              # 整圈同色：完整的圓角框
        rad = re.search(r"border-radius\s*:\s*([^;]+)", body)
        parts = rad.group(1).split() if rad else []
        if parts and not (parts == ["0"] or (len(parts) == 4 and parts[0] == "0" and parts[3] == "0")):
            out.append(f"{sel[:60]} 有彩色左邊條，圓角卻是 {' '.join(parts)}")
    return out


def touch_violations(css):
    m = re.search(r"@media\s*\(pointer:\s*coarse\)\s*,\s*\(max-width:\s*620px\)\s*\{([\s\S]*?)\n  \}", css)
    if not m:
        return ["找不到觸控／窄螢幕的 @media (pointer: coarse), (max-width: 620px) 區塊"]
    big = " ".join(sel for sel, body in rules(m.group(1)) if re.search(r"min-height\s*:\s*(4[4-9]|[5-9]\d)px", body))
    need = ["nav.tabs a", ".role-chips button", ".toc button", ".more-btn", ".filters input[type=search]", ".filters select", ".text-btn", ".back",
            ".nm-pill", ".nm-ev", ".nm-lb", ".nm-x", ".nm-open", ".nm-tl summary", ".nm-opts > summary", ".nm-grp > summary"]      # 關聯全貌圖的控制項
    return [f"{s} 沒有 ≥44px 的最小高度" for s in need if s not in big]


# ① ～ ⑥ 真實樣式
TOK = root_tokens(STYLE)
assert len(TOK) >= 15, f":root 色碼變數解析不到：{TOK}"
for name, items in (("對比", contrast_violations(TOK)), ("非文字色當文字色", text_color_violations(STYLE)),
                    ("字級小於 12px", font_violations(STYLE)), ("<style> 內寫死的色碼", literal_colors(STYLE, True)),
                    ("<script> 內寫死的色碼", literal_colors(SCRIPT, False)), ("圓角未用級距變數", radius_violations(STYLE)),
                    ("觸控目標", touch_violations(STYLE)), ("彩色左邊條的圓角", left_bar_violations(STYLE))):
    assert not items, f"樣式守門違規［{name}］{len(items)} 項：{items[:6]}"

# 負向自測：每條規則都要抓得到故意寫壞的樣式
assert abs(ratio("#000000", "#ffffff") - 21) < 0.01 and abs(ratio("#777777", "#ffffff") - 4.48) < 0.02, "對比公式有誤"
assert any("--muted 在 --panel 上" in v for v in contrast_violations({**TOK, "muted": "#636d82"})), "對比不足要抓得到"
assert any("--on-accent 在 --attacker 上" in v for v in contrast_violations({**TOK, "on-accent": "#ffffff", "attacker": "#f0594f"}))
assert any("缺少 token" in v for v in contrast_violations({k: v for k, v in TOK.items() if k != "label"}))
BAD = """
  footer.site { color: var(--muted-2); font-size: 11.5px; border-radius: 9px; background: #123456; }
  .a::before { color: var(--muted-2); }
  .b, .c::before { color: var(--accent-dim); }
  @media (max-width: 620px) { .d { color: var(--border); font-size: 10px; border-radius: 0 6px 6px 0; } }
  .ok { color: var(--label); font-size: 12px; border-radius: var(--r-sm) 0 0 var(--r-sm); background-color: var(--panel); }
"""
tc = text_color_violations(BAD)
assert len(tc) == 3 and any("footer.site" in v for v in tc) and any(".b, .c::before" in v for v in tc) and any(".d" in v for v in tc), tc
assert not any(".a::before" in v or ".ok" in v for v in tc), "裝飾與合格的文字色不該誤報"
assert len(font_violations(BAD)) == 2 and len(radius_violations(BAD)) == 2, (font_violations(BAD), radius_violations(BAD))
assert literal_colors(BAD, True) == ["#123456"]
assert literal_colors('const c = "#f0594f"; location.hash = "#/entity/" + id; x.style.color = "rgb(1, 2, 3)"; // #abcdef 註解', False) == ["#f0594f", "rgb(1, 2, 3)"]
assert touch_violations("@media (pointer: coarse), (max-width: 620px) {\n    nav.tabs a { min-height: 44px; }\n  }\n")
assert touch_violations(".x { min-height: 44px; }")
LB = """
  .bent { border: 1px solid var(--border-soft); border-left: 3px solid var(--accent); border-radius: var(--r-sm); }
  .straight { border: 1px solid var(--border-soft); border-left: 3px solid var(--accent); border-radius: 0 var(--r-sm) var(--r-sm) 0; }
  .quote { border-left: 2px solid var(--accent-dim); border-radius: 0 var(--r-sm) var(--r-sm) 0; }
  .box { border: 1px solid var(--collaborator); border-left: 4px solid var(--collaborator); border-radius: var(--r-md); }
  .hair { border-left: 1px solid var(--border-soft); border-radius: var(--r-sm); }
  .square { border-left: 3px solid var(--accent); }
"""
lb = left_bar_violations(LB)
assert len(lb) == 1 and ".bent" in lb[0], lb

print(f"前端樣式守門：通過（{len(TOK)} 個色碼變數；對比 {sum(len(v) for v in TEXT_ON.values()) + sum(len(v) for v in GRAPHIC_ON.values())} 組／"
      "只用文字色當文字／字級 ≥12px／無寫死色碼／圓角用級距／觸控 44px／彩色左邊條筆直；含負向自測）")
