#!/usr/bin/env python3
"""data/db.js 的參照完整性不變量（純離線，直接讀 data/db.js；CI 會跑）。

  ① claim.source_id 必在 sources[]
  ② claim.source_id 必在該實體的 source_ids ——compile 只寫 claim、不補來源清單；漏了會讓全書 STIX 的
     「來源報告→實體」連結少一條（2026-10 Codex 抓過 Spamouflage 漏 DFRLab）
  ③ entity／event／narrative 的 source_ids 每個都在 sources[]
  ④ claim.text 非空
  ⑤ 參照不懸空：related.target_id、event.participant_ids ∈ entities；entity.event_ids ∈ events；
     event.narratives、narrative.parent ∈ narratives
  ⑥ entities／events／sources／narratives 內 id 不重複
  ⑦ entity.event_ids 必須恰等於「participant_ids 含該實體的事件」——前端實體頁直接讀 event_ids，
     事件加了參與者卻沒補 event_ids，該實體頁就不列出這個事件（2026-11 世界新聞稿社漏過一次）
  ⑧ 形狀（欄位型別表 SCHEMA）：四個集合都是「物件的陣列」；每筆的 id 是可放進網址的代號（英數開頭，只含英數與
     . _ -，整串比對）；必填欄位是非空字串；其餘欄位若出現，型別必須與表相符（字串／布林／字串陣列／物件陣列，
     物件陣列的每個欄位也是字串）；字串陣列不得有重複項目；role、confidence 在值域內；不在表裡的欄位視為違規（多半是打錯欄位名——
     新增欄位時，這張表和 index.html 開機時的 SCHEMA 都要加）。canonical_key 若出現不得空白。
     前端為了不讓讀者看到壞頁，會把型別不對的欄位整理掉、把沒名稱的記錄以 id 顯示——那會讓「資料壞了」看起來像
     「本來就沒有」，所以要在這裡（CI）擋下。形狀先驗；不過關就不往下做參照檢查（那些檢查假設形狀正確）。
  ⑨ STIX id 不相撞：同一 STIX 型別裡，兩筆記錄算 id 的 key（canonical_key，沒填就是 name_zh）不得相同——
     改名後原名空了出來，若有人拿原名登錄另一筆，兩筆會在公開 bundle 裡變成同一個物件
  ⑩ 行為者改名後，原名（canonical_key）必須仍在 aliases（或 name_en）——名冊、過濾器、審核台都只認
     name_zh／name_en／aliases，漏了就查不到舊名（事件、敘事沒有 aliases 欄，匯出時會自動帶上原名）
另含負向自測：對刻意弄壞的合成 db，每一類違規都必須被抓到（避免檢查本身形同虛設）。
用法：python3 pipeline/test_db_invariants.py"""
import json, pathlib, re

import derive, pipeline

DB = pathlib.Path(__file__).resolve().parent.parent / "data" / "db.js"


def load_db():
    src = DB.read_text(encoding="utf-8")
    return json.loads(src[src.index("{", src.index("window.NETWEAVER_DB")): src.rindex("}") + 1])


ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")        # 用 fullmatch：$ 會放過尾端的換行
ROLES, CONF = {"attacker", "collaborator", "amplifier"}, {"high", "medium", "low"}
SCHEMA = {
    "entities": {"req": ("name_zh", "role", "category", "confidence"),
                 "str": ("name_zh", "name_en", "canonical_key", "category", "role", "origin", "summary_zh", "description_zh",
                         "active_since", "confidence", "sensitivity"),
                 "bool": ("strict_match",),
                 "str_arr": ("aliases", "indicators", "event_ids", "source_ids"),
                 "obj_arr": {"related": {"req": ("target_id", "relation"), "opt": ("note",)},
                             "claims": {"req": ("text", "source_id"), "opt": ("about",)}},
                 "enum": {"role": ROLES, "confidence": CONF}},
    "events": {"req": ("name_zh", "type", "date", "confidence"),
               "str": ("name_zh", "name_en", "canonical_key", "date", "period", "type", "summary_zh", "confidence"),
               "str_arr": ("narratives", "participant_ids", "source_ids"), "enum": {"confidence": CONF}},
    "sources": {"req": ("title",), "str": ("title", "org", "url", "date", "type", "license")},
    "narratives": {"req": ("name_zh",), "str": ("name_zh", "name_en", "canonical_key", "summary_zh", "parent"), "str_arr": ("source_ids",)},
}


def shape_violations(db):
    out = []
    for kind, S in SCHEMA.items():
        recs = db.get(kind)
        if not isinstance(recs, list):
            out.append((kind, "不是陣列")); continue
        if kind == "entities" and not recs:
            out.append((kind, "沒有任何行為者"))
        known = {"id", *S.get("str", ()), *S.get("bool", ()), *S.get("str_arr", ()), *S.get("obj_arr", {})}
        for i, o in enumerate(recs):
            if not isinstance(o, dict):
                out.append((kind, f"第 {i} 筆不是物件")); continue
            oid = o.get("id")
            if not (isinstance(oid, str) and ID_RE.fullmatch(oid)):
                out.append((kind, f"第 {i} 筆 id 不合格：{oid!r}")); continue
            for f in sorted(set(o) - known):
                out.append((kind, f"{oid}.{f} 是未知欄位"))
            for f in S["req"]:
                if not (isinstance(o.get(f), str) and o[f].strip()):
                    out.append((kind, f"{oid} 缺 {f}"))
            for f in S.get("str", ()):
                if f in o and not isinstance(o[f], str):
                    out.append((kind, f"{oid}.{f} 不是字串"))
            if isinstance(o.get("canonical_key"), str) and not o["canonical_key"].strip():
                out.append((kind, f"{oid}.canonical_key 空白"))
            for f in S.get("bool", ()):
                if f in o and not isinstance(o[f], bool):
                    out.append((kind, f"{oid}.{f} 不是布林"))
            for f, allowed in S.get("enum", {}).items():
                if isinstance(o.get(f), str) and o[f].strip() and o[f] not in allowed:
                    out.append((kind, f"{oid}.{f} 不在值域內：{o[f]!r}"))
            for f in S.get("str_arr", ()):
                if f in o and not (isinstance(o[f], list) and all(isinstance(x, str) for x in o[f])):
                    out.append((kind, f"{oid}.{f} 不是字串陣列"))
                elif f in o and len(set(o[f])) != len(o[f]):       # 同一個參與者／來源／事件列兩次，頁面就會顯示兩次
                    out.append((kind, f"{oid}.{f} 有重複項目"))
            for f, sub in S.get("obj_arr", {}).items():
                if f not in o:
                    continue
                if not isinstance(o[f], list):
                    out.append((kind, f"{oid}.{f} 不是陣列")); continue
                for j, c in enumerate(o[f]):
                    good = (isinstance(c, dict) and all(isinstance(c.get(g), str) for g in sub["req"])
                            and all(isinstance(c[g], str) for g in sub["opt"] if g in c)
                            and not set(c) - set(sub["req"]) - set(sub["opt"]))
                    if not good:
                        out.append((kind, f"{oid}.{f}[{j}] 形狀不對"))
    return out


def violations(db):
    sids = {s["id"] for s in db["sources"]}
    eids = {e["id"] for e in db["entities"]}
    evids = {v["id"] for v in db.get("events") or []}
    nids = {n["id"] for n in db.get("narratives") or []}
    v = {k: [] for k in ("claim_source_unregistered", "claim_source_not_in_entity", "source_ids_unregistered",
                         "empty_claim", "dangling_ref", "duplicate_id", "event_ids_mismatch",
                         "stix_id_collision", "old_name_not_alias")}
    owner = {}                                            # (STIX 型別, key) → 第一個用它的記錄
    for typ, o in ([(derive.CATEGORY_KIND.get(e.get("category"), "identity"), e) for e in db["entities"]]
                   + [("campaign", x) for x in db.get("events") or []]
                   + [("x-dad-narrative", x) for x in db.get("narratives") or []]):
        first = owner.setdefault((typ, pipeline.canonical_key(o)), o["id"])
        if first != o["id"]:
            v["stix_id_collision"].append((first, o["id"]))
    for e in db["entities"]:
        key = e.get("canonical_key")
        if key and key not in (e.get("name_zh"), e.get("name_en"), *(e.get("aliases") or [])):
            v["old_name_not_alias"].append((e["id"], key))
    for kind in ("entities", "events", "sources", "narratives"):
        seen = set()
        for o in db.get(kind) or []:
            if o["id"] in seen:
                v["duplicate_id"].append((kind, o["id"]))
            seen.add(o["id"])
    for e in db["entities"]:
        have = set(e.get("source_ids") or [])
        for c in e.get("claims") or []:
            if c["source_id"] not in sids:
                v["claim_source_unregistered"].append((e["id"], c["source_id"]))
            if c["source_id"] not in have:
                v["claim_source_not_in_entity"].append((e["id"], c["source_id"]))
            if not (c.get("text") or "").strip():
                v["empty_claim"].append((e["id"], c["source_id"]))
        for s in have - sids:
            v["source_ids_unregistered"].append((e["id"], s))
        for r in e.get("related") or []:
            if r["target_id"] not in eids:
                v["dangling_ref"].append((e["id"], r["target_id"]))
        for x in e.get("event_ids") or []:
            if x not in evids:
                v["dangling_ref"].append((e["id"], x))
    for kind in ("events", "narratives"):
        for o in db.get(kind) or []:
            for s in set(o.get("source_ids") or []) - sids:
                v["source_ids_unregistered"].append((o["id"], s))
    derived = {}
    for ev in db.get("events") or []:
        for p in ev.get("participant_ids") or []:
            derived.setdefault(p, set()).add(ev["id"])
    for e in db["entities"]:
        for x in sorted(set(e.get("event_ids") or []) ^ derived.get(e["id"], set())):
            v["event_ids_mismatch"].append((e["id"], x))
    for ev in db.get("events") or []:
        for p in ev.get("participant_ids") or []:
            if p not in eids:
                v["dangling_ref"].append((ev["id"], p))
        for n in ev.get("narratives") or []:
            if n not in nids:
                v["dangling_ref"].append((ev["id"], n))
    for n in db.get("narratives") or []:
        if n.get("parent") and n["parent"] not in nids:
            v["dangling_ref"].append((n["id"], n["parent"]))
    return v


# ⓪ 真實資料的形狀（先驗；下面的參照檢查假設形狀正確）
_db = load_db()
shape = shape_violations(_db)
assert not shape, f"db.js 形狀違規 {len(shape)} 項：{shape[:8]}"

# ① 真實資料：全部不變量成立（失敗時列出違規項，方便定位）
real = violations(_db)
for name, items in real.items():
    assert not items, f"db.js 不變量違規 [{name}] {len(items)} 項：{items[:5]}"

# ② 負向自測：刻意弄壞的合成 db，每一類都必須被抓到
broken = {
    "sources": [{"id": "s1"}, {"id": "s1"}],                                          # 重複 id
    "entities": [{"id": "e1", "source_ids": ["s1", "ghost-ent"], "event_ids": ["v1", "ghost-event"],
                  "claims": [{"text": "ok", "source_id": "s1", "about": "x"},
                             {"text": "來源沒登錄也不在實體清單", "source_id": "s-missing", "about": "x"},
                             {"text": "   ", "source_id": "s1", "about": "x"}],
                  "related": [{"target_id": "nobody", "relation": "linked-to", "note": ""}]},
                 {"id": "e2", "source_ids": [], "claims": []}],                      # e2 是 v1 的參與者卻沒有 event_ids
    "events": [{"id": "v1", "source_ids": ["ghost-ev"], "participant_ids": ["e1", "e2", "ghost-person"],
                "narratives": ["n1", "ghost-narr"]}],
    "narratives": [{"id": "n1", "source_ids": ["ghost-nar"], "parent": "ghost-parent"}],
}
b = violations(broken)
assert ("e1", "s-missing") in b["claim_source_unregistered"], b
assert ("e1", "s-missing") in b["claim_source_not_in_entity"], b
assert ("e1", "s1") not in b["claim_source_not_in_entity"], "s1 在實體清單內，不該誤報"
assert {("e1", "ghost-ent"), ("v1", "ghost-ev"), ("n1", "ghost-nar")} <= set(b["source_ids_unregistered"]), b
assert b["empty_claim"] == [("e1", "s1")], b
assert {("e1", "nobody"), ("v1", "ghost-person"), ("e1", "ghost-event"), ("v1", "ghost-narr"),
        ("n1", "ghost-parent")} <= set(b["dangling_ref"]), b
assert ("e1", "v1") not in b["dangling_ref"] and ("v1", "n1") not in b["dangling_ref"], "存在的參照不該誤報"
assert b["duplicate_id"] == [("sources", "s1")], b
assert ("e2", "v1") in b["event_ids_mismatch"] and ("e1", "ghost-event") in b["event_ids_mismatch"], b
assert ("e1", "v1") not in b["event_ids_mismatch"], "e1 的 event_ids 含 v1 且 v1 參與者含 e1，不該誤報"

# ②b 改名相關：原名被別筆拿去用＝id 相撞；行為者原名沒進 aliases＝查不到舊名
renamed = violations({"sources": [], "entities": [
    {"id": "a", "name_zh": "新名", "canonical_key": "舊名", "category": "cib-network"},              # 漏了 aliases
    {"id": "b", "name_zh": "舊名", "category": "content-farm"},                                    # 同為 intrusion-set → 相撞
    {"id": "c", "name_zh": "舊名", "category": "state-media"},                                     # 型別不同 → 不算
    {"id": "d", "name_zh": "丁新", "canonical_key": "丁舊", "aliases": ["丁舊"], "category": "other"}],
    "events": [{"id": "v", "name_zh": "行動新", "canonical_key": "行動舊"}, {"id": "w", "name_zh": "行動舊"}],
    "narratives": [{"id": "n", "name_zh": "敘事新", "canonical_key": "敘事舊"}, {"id": "m", "name_zh": "敘事舊"}]})
assert renamed["stix_id_collision"] == [("a", "b"), ("v", "w"), ("n", "m")], renamed
assert renamed["old_name_not_alias"] == [("a", "舊名")], renamed

# ③ 形狀的負向自測：每一類壞形狀都必須被抓到；形狀正確的合成 db 不得誤報
OK_ENT = {"id": "ok-1", "name_zh": "名", "role": "attacker", "category": "cib-network", "confidence": "low"}
OK_EV = {"id": "ev-1", "name_zh": "事件", "type": "exposure", "date": "2026", "confidence": "high"}
empty = lambda **kw: {"entities": [dict(OK_ENT)], "events": [], "sources": [], "narratives": [], **kw}
assert shape_violations(empty()) == [], "形狀正確（選填欄位可省略）不該誤報"
ent = lambda **kw: {**OK_ENT, **kw}
bad_shape = {
    "entities": [None,                                                    # 不是物件
                 ent(id="a/b"),                                           # id 放進網址會斷掉
                 {"id": "no-name", "role": "attacker", "category": "x", "confidence": "low"},
                 ent(id="e1", claims="oops", aliases=[None], name_en=7, strict_match="yes", role="operator",
                     source_ids=[{}], typo_field=1),
                 ent(id="e2", claims=[{"text": "t"}, {"text": "t", "source_id": "s", "about": 3},
                                      {"text": "t", "source_id": "s", "extra": "x"}],
                     related=[{"note": ""}], indicators="x")],
    "events": {"id": "x"},                                                # 集合不是陣列
    "sources": [{"id": "s 1", "title": "t"}, {"id": "s2"}, {"id": "s3", "title": "t", "date": 2024}],
    "narratives": [{"id": "n1", "name_zh": " ", "source_ids": "s", "parent": 5}],
}
s = set(shape_violations(bad_shape))
for want in [("entities", "第 0 筆不是物件"), ("entities", "第 1 筆 id 不合格：'a/b'"), ("entities", "no-name 缺 name_zh"),
             ("entities", "e1.claims 不是陣列"), ("entities", "e1.aliases 不是字串陣列"), ("entities", "e1.name_en 不是字串"),
             ("entities", "e1.strict_match 不是布林"), ("entities", "e1.role 不在值域內：'operator'"),
             ("entities", "e1.source_ids 不是字串陣列"), ("entities", "e1.typo_field 是未知欄位"),
             ("entities", "e2.claims[0] 形狀不對"), ("entities", "e2.claims[1] 形狀不對"), ("entities", "e2.claims[2] 形狀不對"),
             ("entities", "e2.related[0] 形狀不對"), ("entities", "e2.indicators 不是字串陣列"),
             ("events", "不是陣列"), ("sources", "第 0 筆 id 不合格：'s 1'"), ("sources", "s2 缺 title"),
             ("sources", "s3.date 不是字串"),
             ("narratives", "n1 缺 name_zh"), ("narratives", "n1.source_ids 不是字串陣列"), ("narratives", "n1.parent 不是字串")]:
    assert want in s, (want, sorted(s))
assert ("entities", "沒有任何行為者") in shape_violations(empty(entities=[]))
for bad_id in ("", "-x", "constructor/1", "a?b", "a#b", "中文", "bad\n", " x", 7, None):
    assert shape_violations(empty(entities=[ent(id=bad_id)])), repr(bad_id)
for good_id in ("constructor", "x", "X", "a.b_c-1", "2026-x"):
    assert not shape_violations(empty(entities=[ent(id=good_id)])), good_id
assert ("events", "ev-1.date 不是字串") in shape_violations(empty(events=[{**OK_EV, "date": 2024}]))       # 數字日期會讓事件清單排序出錯
assert ("events", "ev-1.period 不是字串") in shape_violations(empty(events=[{**OK_EV, "period": {}}]))
assert ("events", "ev-1.confidence 不在值域內：'certain'") in shape_violations(empty(events=[{**OK_EV, "confidence": "certain"}]))
assert shape_violations(empty(events=[dict(OK_EV)])) == []
assert ("events", "ev-1.participant_ids 有重複項目") in shape_violations(empty(events=[{**OK_EV, "participant_ids": ["ok-1", "ok-1"]}]))
assert ("entities", "ok-1.source_ids 有重複項目") in shape_violations(empty(entities=[ent(source_ids=["s", "t", "s"])]))
assert shape_violations(empty(entities=[ent(source_ids=["s", "t"], aliases=[])])) == []
for _kind, _rec in (("entities", OK_ENT), ("events", OK_EV), ("narratives", {"id": "n1", "name_zh": "敘事"})):
    assert shape_violations(empty(**{_kind: [{**_rec, "canonical_key": "原名"}]})) == [], _kind
    for _bad, _msg in ((" ", "空白"), (7, "不是字串")):
        assert (_kind, f"{_rec['id']}.canonical_key {_msg}") in shape_violations(empty(**{_kind: [{**_rec, "canonical_key": _bad}]}))
assert ("sources", "s1.canonical_key 是未知欄位") in shape_violations(
    empty(sources=[{"id": "s1", "title": "t", "canonical_key": "x"}])), "來源的 id 由網址算，不需要這個欄位"

print("db.js 不變量：通過（形狀：集合／id／必填／各欄位型別／值域／未知欄位／陣列無重複；claim 來源已登錄且在實體清單內／"
      "各 source_ids 皆登錄／claim 非空／參照不懸空／id 不重複／event_ids 與事件參與者一致／STIX id 不相撞／改名後原名仍在別名；含負向自測）")
