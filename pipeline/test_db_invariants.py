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
  ⑧ 形狀：四個集合都是「物件的陣列」；每筆的 id 是可放進網址的代號（英數開頭，只含英數與 . _ -）；
     行為者／事件／敘事有 name_zh、來源有 title；陣列欄位是不含 null 的陣列；claim 有字串的 text 與 source_id；
     related 的每一項有字串的 target_id。前端為了不讓讀者看到壞頁，會把形狀不對的欄位整理成空陣列、
     把沒名稱的記錄以 id 顯示——那會讓「資料壞了」看起來像「本來就沒有」，所以要在這裡（CI）擋下。
     形狀先驗；不過關就不往下做參照檢查（那些檢查假設形狀正確）。
另含負向自測：對刻意弄壞的合成 db，每一類違規都必須被抓到（避免檢查本身形同虛設）。
用法：python3 pipeline/test_db_invariants.py"""
import json, pathlib, re

DB = pathlib.Path(__file__).resolve().parent.parent / "data" / "db.js"


def load_db():
    src = DB.read_text(encoding="utf-8")
    return json.loads(src[src.index("{", src.index("window.NETWEAVER_DB")): src.rindex("}") + 1])


ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
NAME_FIELD = {"entities": "name_zh", "events": "name_zh", "narratives": "name_zh", "sources": "title"}
ARR_FIELDS = {"entities": ("aliases", "indicators", "related", "event_ids", "source_ids", "claims"),
              "events": ("participant_ids", "narratives", "source_ids"), "narratives": ("source_ids",)}


def shape_violations(db):
    out = []
    for kind in ("entities", "events", "sources", "narratives"):
        recs = db.get(kind)
        if not isinstance(recs, list):
            out.append((kind, "不是陣列")); continue
        if kind == "entities" and not recs:
            out.append((kind, "沒有任何行為者"))
        for i, o in enumerate(recs):
            if not isinstance(o, dict):
                out.append((kind, f"第 {i} 筆不是物件")); continue
            oid = o.get("id")
            if not (isinstance(oid, str) and ID_RE.match(oid)):
                out.append((kind, f"第 {i} 筆 id 不合格：{oid!r}")); continue
            nf = NAME_FIELD[kind]
            if not (isinstance(o.get(nf), str) and o[nf].strip()):
                out.append((kind, f"{oid} 缺 {nf}"))
            for f in ARR_FIELDS.get(kind, ()):
                if f in o and not (isinstance(o[f], list) and all(x is not None for x in o[f])):
                    out.append((kind, f"{oid}.{f} 不是乾淨的陣列"))
            if kind == "entities":
                for j, c in enumerate(o["claims"] if isinstance(o.get("claims"), list) else []):
                    if c is not None and not (isinstance(c, dict) and isinstance(c.get("text"), str)
                                              and isinstance(c.get("source_id"), str)):
                        out.append((kind, f"{oid}.claims[{j}] 形狀不對"))
                for j, r in enumerate(o["related"] if isinstance(o.get("related"), list) else []):
                    if r is not None and not (isinstance(r, dict) and isinstance(r.get("target_id"), str)):
                        out.append((kind, f"{oid}.related[{j}] 形狀不對"))
    return out


def violations(db):
    sids = {s["id"] for s in db["sources"]}
    eids = {e["id"] for e in db["entities"]}
    evids = {v["id"] for v in db.get("events") or []}
    nids = {n["id"] for n in db.get("narratives") or []}
    v = {k: [] for k in ("claim_source_unregistered", "claim_source_not_in_entity", "source_ids_unregistered",
                         "empty_claim", "dangling_ref", "duplicate_id", "event_ids_mismatch")}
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

# ③ 形狀的負向自測：每一類壞形狀都必須被抓到；形狀正確的合成 db 不得誤報
assert shape_violations({"entities": [{"id": "ok-1", "name_zh": "名"}], "events": [], "sources": [], "narratives": []}) == [], \
    "形狀正確（選填的陣列欄位可省略）不該誤報"
bad_shape = {
    "entities": [None,                                                   # 不是物件
                 {"id": "a/b", "name_zh": "X"},                           # id 放進網址會斷掉
                 {"id": "no-name"},                                       # 沒有名稱
                 {"id": "e1", "name_zh": "名", "claims": "oops", "aliases": [None]},
                 {"id": "e2", "name_zh": "名", "claims": [{"text": "t"}], "related": [{"note": ""}]}],
    "events": {"id": "x"},                                                # 集合不是陣列
    "sources": [{"id": "s 1", "title": "t"}, {"id": "s2"}],                # id 含空白／缺 title
    "narratives": [{"id": "n1", "name_zh": " ", "source_ids": "s"}],       # 名稱只有空白／欄位不是陣列
}
s = set(shape_violations(bad_shape))
for want in [("entities", "第 0 筆不是物件"), ("entities", "第 1 筆 id 不合格：'a/b'"), ("entities", "no-name 缺 name_zh"),
             ("entities", "e1.claims 不是乾淨的陣列"), ("entities", "e1.aliases 不是乾淨的陣列"),
             ("entities", "e2.claims[0] 形狀不對"), ("entities", "e2.related[0] 形狀不對"),
             ("events", "不是陣列"), ("sources", "第 0 筆 id 不合格：'s 1'"), ("sources", "s2 缺 title"),
             ("narratives", "n1 缺 name_zh"), ("narratives", "n1.source_ids 不是乾淨的陣列")]:
    assert want in s, (want, sorted(s))
assert ("entities", "沒有任何行為者") in shape_violations({"entities": [], "events": [], "sources": [], "narratives": []})
for bad_id in ("", "-x", "constructor/1", "a?b", "a#b", "中文", 7, None):
    assert shape_violations({"entities": [{"id": bad_id, "name_zh": "名"}], "events": [], "sources": [], "narratives": []}), bad_id

print("db.js 不變量：通過（形狀：集合／id／名稱／陣列欄位／claim；claim 來源已登錄且在實體清單內／"
      "各 source_ids 皆登錄／claim 非空／參照不懸空／id 不重複／event_ids 與事件參與者一致；含負向自測）")
