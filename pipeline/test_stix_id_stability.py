#!/usr/bin/env python3
"""改顯示名稱不換 STIX id（docs/STIX-PROFILE.md §10、docs/SCHEMA.md「改名」）。

  ① 對照基準：stix_id_baseline.json 是 2026-12-31 公開 bundle 裡每筆記錄的 id。仍在 db.js 的記錄，id 必須一樣
     ——改名忘了填 canonical_key 會在這裡被擋下。基準之後新增的記錄不在比對範圍；已刪除的記錄略過
  ② 整本：把真實 db.js 的**每一筆**行為者／事件／敘事都改名並設 canonical_key，整本 bundle 的 id 集合必須完全相同
     （含關係、report、敘事 parent），新名在 name、原名在 aliases；再改第二次名也一樣
  ③ 反證：改名卻不設 canonical_key，id 會變——否則 ①② 測不到東西
  ④ 逐篇：報告用新名、原名都拿到整本的 id；用別名的，id 和改名前一樣（改名不得連帶改掉它）；升為 threat-actor 也沿用 key
"""
import copy, json, pathlib, tempfile

import derive, export_stix as X, pipeline

HERE = pathlib.Path(__file__).resolve().parent
NAMED = ("entities", "events", "narratives")
db = X.load_db()
ids = lambda b: {o["id"] for o in b["objects"]}


def record_ids(d):
    return {"entities": {e["id"]: X._sid_for(e) for e in d["entities"]},
            "events": {v["id"]: pipeline.sid("campaign", pipeline.canonical_key(v)) for v in d["events"]},
            "narratives": {n["id"]: pipeline.sid("x-dad-narrative", pipeline.canonical_key(n)) for n in d["narratives"]}}


def rename_all(d, prefix, pin=True):
    d = copy.deepcopy(d)
    for k in NAMED:
        for r in d[k]:
            if pin: r.setdefault("canonical_key", r["name_zh"])
            r["name_zh"] = prefix + r["name_zh"]
    return d


# ① 對照基準
base = json.loads((HERE / "stix_id_baseline.json").read_text(encoding="utf-8"))["ids"]
now, bundle = record_ids(db), X.build(db)
for k in NAMED:
    common = set(base[k]) & set(now[k])
    assert common, f"基準與 db.js 的 {k} 沒有交集，這項檢查等於沒做"
    changed = sorted(i for i in common if base[k][i] != now[k][i])
    assert not changed, (f"{k} 有 {len(changed)} 筆的公開 STIX id 變了：{changed[:5]}。改名請把原名填進 canonical_key"
                         "（docs/SCHEMA.md「改名」）；若是刻意的人工遷移，改 stix_id_baseline.json 對應那一筆")
    assert set(now[k].values()) <= ids(bundle), f"{k}：這裡算的 id 必須就是整本匯出實際用的 id"

# ② 整本：全部改名，id 集合不變
once, twice = rename_all(db, "新·"), rename_all(rename_all(db, "新·"), "再·")
for d in (once, twice):
    b = X.build(d)
    assert ids(b) == ids(bundle) and len(b["objects"]) == len(bundle["objects"]), "改名後整本 bundle 的 id 集合必須完全相同"
    before, after = ({o["id"]: o for o in x["objects"]} for x in (bundle, b))
    for k in NAMED:
        for r in d[k]:
            o = after[now[k][r["id"]]]
            assert o["name"] == r["name_zh"] and r["canonical_key"] in o["aliases"], (k, r["id"])
            assert o.get("parent") == before[o["id"]].get("parent"), (k, r["id"])
assert X._aka({"name_zh": "名", "canonical_key": "名"}) == [], "沒改名（key＝現名）不該多出別名"
assert X._aka({"name_zh": "新", "canonical_key": "舊", "aliases": ["舊"]}) == ["舊"], "原名已在別名裡就不重複"

# ③ 反證：不設 canonical_key 就會換 id
naive = record_ids(rename_all(db, "新·", pin=False))
for k in NAMED:
    for r in db[k]:
        same = naive[k][r["id"]] == now[k][r["id"]]
        assert same == ("canonical_key" in r), (k, r["id"])

# ④ 逐篇
U = "https://example.org/r"
ACTOR = {"id": "net", "name_zh": "甲網絡", "name_en": "Net A", "aliases": ["甲別名"], "category": "cib-network"}
ORGAN = {"id": "org", "name_zh": "乙機關", "category": "state-organ"}
NARR = {"id": "nar", "name_zh": "丙敘事"}


def registry(entities, narratives):
    with tempfile.TemporaryDirectory() as t:
        p = pathlib.Path(t) / "db.js"
        p.write_text("window.NETWEAVER_DB = " + json.dumps({"entities": entities, "narratives": narratives}, ensure_ascii=False) + ";",
                     encoding="utf-8")
        return derive.load_registry(p)


def per_doc(reg, assertions=(), **mentions):
    """{tmp_id: (surface, coarse_type)} → {tmp_id: STIX id}（直接走 derive → serialize）"""
    q = lambda s: {"quote": s, "source_url": U}
    ex = {"report": {"name": "r", "url": U, "org": "o", "published": "2026", "type": "gov-report"},
          "mentions": [{"tmp_id": t, "surface": s, "coarse_type": c, **q(s)} for t, (s, c) in mentions.items()],
          "assertions": [{"subject": s, "predicate": p, "object": o, **q(p)} for s, p, o in assertions]}
    b, sl, _ = pipeline.stix_from_extraction(ex, reg)
    refs = next(o for o in b["objects"] if o["type"] == "report")["object_refs"]
    assert all("canonical_key" not in o for o in b["objects"]), "canonical_key 是內部欄位，不得進 STIX"
    return {o["tmp_id"]: refs[i] for i, o in enumerate(sl["objects"])}


pin = lambda r, new, **kw: {**r, "name_zh": new, "canonical_key": r["name_zh"], **kw}
old_reg = registry([ACTOR, ORGAN], [NARR])
new_reg = registry([pin(ACTOR, "甲網絡新", aliases=["甲別名", "甲網絡"]), pin(ORGAN, "乙機關新", aliases=["乙機關"])],
                   [pin(NARR, "丙敘事新")])
whole = {"n": pipeline.sid("intrusion-set", "甲網絡"), "o": pipeline.sid("identity", "乙機關"), "s": pipeline.sid("x-dad-narrative", "丙敘事")}
old_names = dict(n=("甲網絡", "network"), o=("乙機關", "org"), s=("丙敘事", "narrative"))
new_names = dict(n=("甲網絡新", "network"), o=("乙機關新", "org"), s=("丙敘事新", "narrative"))
assert per_doc(old_reg, **old_names) == whole, "改名前：逐篇＝整本"
assert per_doc(new_reg, **old_names) == whole, "改名後，舊報告用原名：id 不變"
assert per_doc(new_reg, **new_names) == whole, "改名後，新報告用新名：與整本同 id"
assert per_doc(new_reg, n=("甲網絡新／Net A", "network"))["n"] == whole["n"], "中英並列的寫法也要認得"
alias = dict(a=("甲別名", "network"), e=("Net A", "network"))
assert per_doc(new_reg, **alias) == per_doc(old_reg, **alias) == {
    "a": pipeline.sid("intrusion-set", "甲別名"), "e": pipeline.sid("intrusion-set", "Net A")}, "別名寫法的 id 不得因改名而變"
run = [("o", "運用", "n")]                                  # 控制述詞 → 乙機關升 threat-actor
promoted = {"n": whole["n"], "o": pipeline.sid("threat-actor", "乙機關")}
two = lambda names: {k: names[k] for k in ("n", "o")}
assert per_doc(old_reg, run, **two(old_names)) == per_doc(new_reg, run, **two(new_names)) == promoted, "升 threat-actor 時也沿用固定 key"

print(f"STIX id 穩定性：通過（基準 {sum(len(set(base[k]) & set(now[k])) for k in NAMED)} 筆 id 未變；全部改名後整本 {len(ids(bundle))} 個 id 相同；"
      "不設 key 會變的反證；逐篇新名／原名／別名／升級）")
