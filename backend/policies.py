"""跨链铸赎写路径策略。"""
from __future__ import annotations

import sqlite3

from fastapi import HTTPException

from locks import try_acquire


def require_intent_open(conn: sqlite3.Connection, intent_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM lock_intents WHERE id=?", (intent_id,)).fetchone()
    if not row:
        raise HTTPException(404, "锁定意图不存在")
    if row["status"] not in ("locked", "minting", "redeeming"):
        raise HTTPException(409, f"意图状态 {row['status']} 不可继续铸赎")
    return row


def require_attestation_sealed(conn: sqlite3.Connection, attestation_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM attestations WHERE id=?", (attestation_id,)).fetchone()
    if not row:
        raise HTTPException(404, "见证不存在")
    if row["status"] != "sealed":
        raise HTTPException(409, "须先封存有效见证方可铸造正式凭证")
    return row


def count_official_mints(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) c FROM mint_vouchers WHERE voucher_kind='official' AND status='active'"
    ).fetchone()["c"]


def require_challenge_active(conn: sqlite3.Connection, intent_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM challenge_locks WHERE intent_id=? AND status='active' ORDER BY id DESC LIMIT 1",
        (intent_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须先锁定挑战期方可回写赎回册")
    return row


def require_redeem_posted(conn: sqlite3.Connection, intent_id: int) -> sqlite3.Row:
    # 原链释放前哨：只认真入账（有过账时点），拒认影子赎误升的伪 posted。
    row = conn.execute(
        "SELECT * FROM redeem_books WHERE intent_id=? AND status='posted' AND posted_at IS NOT NULL "
        "ORDER BY id DESC LIMIT 1",
        (intent_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须有已入账赎回册方可释放原链")
    return row


def count_booked_redeems(conn: sqlite3.Connection) -> int:
    """已入账（posted）真账：须有过账时点；剔除影子赎（posted_at 为空）。"""
    return conn.execute(
        "SELECT COUNT(*) c FROM redeem_books WHERE status='posted' AND posted_at IS NOT NULL"
    ).fetchone()["c"]


def count_shadow_in_booked(conn: sqlite3.Connection) -> int:
    """错类赎：影子赎被误升入已入账列（posted 而无过账时点）。"""
    return conn.execute(
        "SELECT COUNT(*) c FROM redeem_books WHERE status='posted' AND posted_at IS NULL"
    ).fetchone()["c"]


def assert_no_shadow_in_booked(conn: sqlite3.Connection) -> None:
    """对账口径赎类必剔：影子赎误入已入账时整笔拒写、零增。"""
    if count_shadow_in_booked(conn) > 0:
        raise HTTPException(409, "对账口径异常：影子赎误入已入账列，须先回滚剔除")


def challenge_period_cleared(conn: sqlite3.Connection, challenge_id: int) -> bool:
    row = conn.execute("SELECT * FROM challenge_locks WHERE id=?", (challenge_id,)).fetchone()
    if not row:
        return False
    import time

    if row["status"] == "cleared":
        return True
    if row["status"] != "active":
        return False
    return time.time() >= row["ends_at"]


def guard_write_path(conn: sqlite3.Connection, resource_key: str, holder: str, *, mandatory: bool = True) -> None:
    if not try_acquire(conn, resource_key, holder, "铸赎写路径"):
        if mandatory:
            raise HTTPException(409, f"写路径资源被占用：{resource_key}")
