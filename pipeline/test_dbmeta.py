#!/usr/bin/env python3
"""meta.updated／meta.counts 必須隨每次寫入 db.js 自動更新，且兩個寫入點都要做到。

背景：這兩個欄位原本手寫，資料更新到 12 月時站上仍顯示「更新：2026-09」「118 行為者 / 33 事件」。
這支測試在暫存副本上跑真正的 save_db，不碰 data/db.js。
用法：python3 pipeline/test_dbmeta.py（exit 0＝過）
"""
import datetime, importlib.util, json, pathlib, shutil, tempfile

here = pathlib.Path(__file__).resolve().parent
def load(n):
    s = importlib.util.spec_from_file_location(n, str(here / (n + ".py")))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m

fails = []
def check(ok, msg):
    print(f"  {'✓' if ok else '✗'} {msg}")
    if not ok: fails.append(msg)

dbmeta = load("dbmeta")
def today(): return datetime.date.today().isoformat()

# 1. stamp()：日期格式與數量計算
db = {"meta": {"version": "9.9", "updated": "2000-01", "note": "保留"},
      "entities": [{"id": "a", "claims": [{}, {}]}, {"id": "b"}],
      "events": [{}], "sources": [{}, {}, {}], "narratives": []}
dbmeta.stamp(db, today=datetime.date(2026, 12, 30))
check(db["meta"]["updated"] == "2026-12-30", "updated 寫成 YYYY-MM-DD")
check(db["meta"]["counts"] == {"entities": 2, "events": 1, "sources": 3, "narratives": 0, "claims": 2}, "counts 由資料重算")
check(db["meta"]["version"] == "9.9" and db["meta"]["note"] == "保留", "version／note 不被改動")
check("meta" in dbmeta.stamp({"entities": []}), "沒有 meta 的資料也能補上")

# 2. 兩個寫入點都會戳記（在暫存副本上跑真正的 save_db）
tmpdir = pathlib.Path(tempfile.mkdtemp())
def stale_copy(name):
    p = tmpdir / name
    shutil.copy(here.parent / "data" / "db.js", p)
    src = p.read_text(encoding="utf-8")
    i = src.index("{", src.index("window.NETWEAVER_DB")); end = json.JSONDecoder().raw_decode(src, i)[1]
    d = json.loads(src[i:end]); d["meta"]["updated"] = "1999-01"; d["meta"].pop("counts", None)
    p.write_text(src[:i] + json.dumps(d, ensure_ascii=False, indent=2) + src[end:], encoding="utf-8")
    return p
def read_meta(p):
    src = p.read_text(encoding="utf-8")
    i = src.index("{", src.index("window.NETWEAVER_DB"))
    d = json.JSONDecoder().raw_decode(src, i)[0]
    return d["meta"], dbmeta.counts(d)

# 寫入前後各取一次日期：跨午夜執行時，戳記落在其中一天都算對
R = load("register"); R.DBP = stale_copy("reg.js")
d0 = today(); src, i, end, d = R.load_db(); R.save_db(src, i, end, d); d1 = today()
meta, real = read_meta(R.DBP)
check(meta["updated"] in (d0, d1) and meta.get("counts") == real, "register.save_db 會更新 updated 與 counts")

C = load("curate"); C.DBP = stale_copy("cur.js")
d0 = today(); src, i, _j, d = C.load_db(); C.save_db(src, i, d); d1 = today()
meta, real = read_meta(C.DBP)
check(meta["updated"] in (d0, d1) and meta.get("counts") == real, "curate.save_db 會更新 updated 與 counts")

# 3. 正式資料的 meta 不得與內容不符
src = (here.parent / "data" / "db.js").read_text(encoding="utf-8")
i = src.index("{", src.index("window.NETWEAVER_DB")); live = json.JSONDecoder().raw_decode(src, i)[0]
check(live["meta"].get("counts") == dbmeta.counts(live), "data/db.js 的 meta.counts 與實際數量一致")

shutil.rmtree(tmpdir, ignore_errors=True)
if fails:
    print("✗ 失敗：", fails); raise SystemExit(1)
print("✓ 通過")
