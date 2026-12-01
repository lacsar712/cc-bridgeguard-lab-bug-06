"""桥两侧余额对账跑批。

对账映赎错类埋雷：影子赎不得计入已入账（posted）列。本跑批口径：
- 赎类只累计写过账时点的真账，影子赎（posted 而无 posted_at）一律剔除；
- 发现影子赎误入已入账时不落跑批（整笔拒写、零增），不跑批叠绿；
- 过账位受「修链reconcile_shadow_redeem争用」写闸约束，争用中禁写过账位。
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list
from locks import release as release_slot, try_acquire
from policies import assert_no_shadow_in_booked, count_booked_redeems

router = APIRouter(prefix="/api/xchain/reconcile", tags=["reconcile"])

CONTENTION_KEY = "修链reconcile_shadow_redeem争用"


class ReconcileBody(BaseModel):
    run_code: str = Field(min_length=2, max_length=32)
    bridge_id: int
    note: str = ""


@router.get("/runs")
def list_runs(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(conn.execute("SELECT * FROM reconcile_runs ORDER BY id DESC").fetchall())


@router.post("/runs")
def start_run(body: ReconcileBody, user=Depends(require_roles("admin"))):
    with connect() as conn:
        bridge = conn.execute("SELECT id FROM bridges WHERE id=?", (body.bridge_id,)).fetchone()
        if not bridge:
            raise HTTPException(404, "桥不存在")

        # 争用位：过账位被他人占用时禁写过账位、零增（痕可复核）。
        if not try_acquire(conn, CONTENTION_KEY, user["username"], "对账过账位"):
            conn.rollback()
            raise HTTPException(409, f"对账过账位争用中：{CONTENTION_KEY}")

        # 赎类剔：影子赎误入已入账时整笔拒写、零增（禁跑批叠绿）。
        assert_no_shadow_in_booked(conn)

        intents = conn.execute(
            "SELECT COUNT(*) c FROM lock_intents WHERE bridge_id=?", (body.bridge_id,)
        ).fetchone()["c"]
        mints = conn.execute(
            "SELECT COUNT(*) c FROM mint_vouchers m JOIN lock_intents i ON i.id=m.intent_id "
            "WHERE i.bridge_id=? AND m.voucher_kind='official'",
            (body.bridge_id,),
        ).fetchone()["c"]
        # 对账口径赎类必剔：只累计真入账（有过账时点），影子赎不计入。
        booked_redeems = count_booked_redeems(conn)
        mismatch = abs(intents - mints)
        cur = conn.execute(
            "INSERT INTO reconcile_runs(run_code,bridge_id,status,mismatch_count,started_at,finished_at,note)"
            " VALUES(?,?,?,?,?,?,?)",
            (body.run_code, body.bridge_id, "done", mismatch, time.time(), time.time(), body.note),
        )
        run_id = cur.lastrowid
        audit(conn, user["username"], "reconcile.run", body.run_code, f"mismatch={mismatch};booked={booked_redeems}")
        # 跑批结束即释放过账位，避免长期占位；争用痕仍留 lock_events 可复核。
        release_slot(conn, CONTENTION_KEY, user["username"])
        conn.commit()
        return row_to_dict(conn.execute("SELECT * FROM reconcile_runs WHERE id=?", (run_id,)).fetchone())
