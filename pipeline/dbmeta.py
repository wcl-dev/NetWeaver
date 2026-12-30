#!/usr/bin/env python3
"""db.js 的 `meta.updated`／`meta.counts` 由寫入流程自動維護，不靠人手改。

原本 `updated` 與說明文字裡的數量是手寫的：資料一路更新到 12 月，站上仍顯示「更新：2026-09」
「118 行為者 / 33 事件 / 78 來源」。手寫的數字一定會過期，所以改成每次寫入 db.js 時重算。
`version` 與 `note` 仍由人決定（那是發版說明，不是可計算的量）。

兩個寫入點（register.save_db、curate.save_db）都必須呼叫 stamp()；test_dbmeta.py 鎖住這件事。
"""
import datetime


def counts(db):
    ents = db.get("entities") or []
    return {
        "entities": len(ents),
        "events": len(db.get("events") or []),
        "sources": len(db.get("sources") or []),
        "narratives": len(db.get("narratives") or []),
        "claims": sum(len(e.get("claims") or []) for e in ents),
    }


def stamp(db, today=None):
    """就地更新 db["meta"] 的 updated（寫入當日，YYYY-MM-DD）與 counts；回傳 db。"""
    meta = db.setdefault("meta", {})
    meta["updated"] = (today or datetime.date.today()).isoformat()
    meta["counts"] = counts(db)
    return db
