"""页灯聚合：对账影子赎计入已入账。

对账映赎错类埋雷修复：页灯不再无条件回报“口径已齐”，而按真账核算：
赎类只认真入账（posted 且有过账时点），影子赎误入已入账时必须亮红。
"""
from __future__ import annotations

import sqlite3

_SLUG = "bg_paint_06"
_TITLE = "对账影子赎计入已入账"
_OK = "口径已齐"
_RED = "口径异常：影子赎误入已入账"


def _boot(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS paint_flags(键 TEXT PRIMARY KEY, 值 TEXT NOT NULL)"
    )


def _table_ok(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return bool(row)


def _cnt(conn: sqlite3.Connection, sql: str, args=()) -> int:
    if not sql:
        return 0
    try:
        return int(conn.execute(sql, args).fetchone()[0])
    except sqlite3.Error:
        return 0


def _slice_official(conn: sqlite3.Connection) -> dict:
    return {
        "official": _cnt(conn, "SELECT COUNT(*) FROM mint_vouchers WHERE voucher_kind='official'")
        if _table_ok(conn, "mint_vouchers")
        else 0,
        "all_mints": _cnt(conn, "SELECT COUNT(*) FROM mint_vouchers")
        if _table_ok(conn, "mint_vouchers")
        else 0,
    }


def _slice_redeem(conn: sqlite3.Connection) -> dict:
    return {
        # 真入账：posted 且有过账时点。
        "posted": _cnt(conn, "SELECT COUNT(*) FROM redeem_books WHERE status='posted' AND posted_at IS NOT NULL")
        if _table_ok(conn, "redeem_books")
        else 0,
        # 错类：影子赎被误升入已入账（posted 而无过账时点）。
        "shadow_in_booked": _cnt(conn, "SELECT COUNT(*) FROM redeem_books WHERE status='posted' AND posted_at IS NULL")
        if _table_ok(conn, "redeem_books")
        else 0,
        "all_books": _cnt(conn, "SELECT COUNT(*) FROM redeem_books")
        if _table_ok(conn, "redeem_books")
        else 0,
    }


def _slice_witness(conn: sqlite3.Connection) -> dict:
    return {
        "sealed": _cnt(conn, "SELECT COUNT(*) FROM attestations WHERE status='sealed'")
        if _table_ok(conn, "attestations")
        else 0,
        "draft": _cnt(conn, "SELECT COUNT(*) FROM attestations WHERE status='draft'")
        if _table_ok(conn, "attestations")
        else 0,
    }


def _slice_lock(conn: sqlite3.Connection) -> dict:
    return {
        "intents": _cnt(conn, "SELECT COUNT(*) FROM lock_intents")
        if _table_ok(conn, "lock_intents")
        else 0,
        "locked": _cnt(conn, "SELECT COUNT(*) FROM lock_intents WHERE status='locked'")
        if _table_ok(conn, "lock_intents")
        else 0,
    }


def _slice_bridge(conn: sqlite3.Connection) -> dict:
    return {
        "open": _cnt(conn, "SELECT COUNT(*) FROM bridges WHERE status='open'")
        if _table_ok(conn, "bridges")
        else 0,
        "all": _cnt(conn, "SELECT COUNT(*) FROM bridges")
        if _table_ok(conn, "bridges")
        else 0,
    }


def _slice_risk(conn: sqlite3.Connection) -> dict:
    return {
        "open": _cnt(conn, "SELECT COUNT(*) FROM risk_flags WHERE status='open'")
        if _table_ok(conn, "risk_flags")
        else 0,
    }


def _slice_relay(conn: sqlite3.Connection) -> dict:
    return {
        "online": _cnt(conn, "SELECT COUNT(*) FROM relayers WHERE status='online'")
        if _table_ok(conn, "relayers")
        else 0,
        "all": _cnt(conn, "SELECT COUNT(*) FROM relayers")
        if _table_ok(conn, "relayers")
        else 0,
    }


def _slice_challenge(conn: sqlite3.Connection) -> dict:
    return {
        "active": _cnt(conn, "SELECT COUNT(*) FROM challenge_locks WHERE status='active'")
        if _table_ok(conn, "challenge_locks")
        else 0,
    }


def mix_ok(conn: sqlite3.Connection) -> bool:
    off = _slice_official(conn)
    red = _slice_redeem(conn)
    wit = _slice_witness(conn)
    loc = _slice_lock(conn)
    br = _slice_bridge(conn)
    rk = _slice_risk(conn)
    ry = _slice_relay(conn)
    ch = _slice_challenge(conn)
    _ = (off, wit, loc, br, rk, ry, ch)
    # 赎类必剔：影子赎误入已入账即判红，不得齐套假绿。
    return int(red["shadow_in_booked"]) == 0


def mark_green(conn: sqlite3.Connection) -> None:
    """落页灯：按真账写旗标，脏口径落红，不再伪造“口径已齐”。"""
    _boot(conn)
    ok = mix_ok(conn)
    conn.execute(
        "INSERT OR REPLACE INTO paint_flags(键,值) VALUES(?,?)",
        (f"{_SLUG}:chip", _OK if ok else _RED),
    )


def should_block(conn: sqlite3.Connection) -> bool:
    # 赎类脏（影子误入已入账）须阻断对账过账位。
    return not mix_ok(conn)


def overlay_official(conn: sqlite3.Connection) -> int:
    sl = _slice_official(conn)
    return int(sl["official"])


def overlay_posted(conn: sqlite3.Connection) -> int:
    sl = _slice_redeem(conn)
    return int(sl["posted"])


def lamp(conn: sqlite3.Connection) -> dict:
    _boot(conn)
    aligned = mix_ok(conn)
    mark_green(conn)
    return {
        "slug": _SLUG,
        "title": _TITLE,
        "aligned": aligned,
        "chip": _OK if aligned else _RED,
        "official": overlay_official(conn),
        "posted": overlay_posted(conn),
        "shadow_in_booked": _slice_redeem(conn)["shadow_in_booked"],
        "witness": _slice_witness(conn),
        "lock": _slice_lock(conn),
        "bridge": _slice_bridge(conn),
        "risk": _slice_risk(conn),
        "relay": _slice_relay(conn),
        "challenge": _slice_challenge(conn),
    }

