"""失败测乙：对账把影子赎误升已入账、且整台假绿（齐套假绿）。"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

DB_FILE = ROOT / "data" / "bug_reconcile_shadow_redeem_fake.db"

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    dbmod.DB_PATH = DB_FILE
    if DB_FILE.exists():
        DB_FILE.unlink()
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def auth(client, user="admin", password="bridge123"):
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _forge_shadow_in_booked():
    """模拟上游影子赎被误升已入账：posted 但无过账时点（影子特征）。"""
    conn = dbmod.connect()
    try:
        code = f"RDM-FAKE-{int(time.time() * 1000)}"
        conn.execute(
            "INSERT INTO redeem_books(book_code,intent_id,challenge_lock_id,mint_voucher_id,status,"
            "redeem_amount,posted_at,posted_by,note) VALUES(?,?,?,?,?,?,?,?,?)",
            (code, 1, 1, 1, "posted", "1", None, "operator", "影子赎误升已入账"),
        )
        conn.commit()
    finally:
        conn.close()


def test_reconcile_rejects_shadow_in_booked_and_lamp_not_fake_green(client):
    h = auth(client)
    _forge_shadow_in_booked()

    # 1) 对账口径：赎类影子误入已入账时必须整笔拒写、零增（不得跑批叠绿）。
    r = client.post(
        "/api/xchain/reconcile/runs",
        headers=h,
        json={"run_code": f"RCN-FAKE-{int(time.time())}", "bridge_id": 1, "note": "赎类剔除校验"},
    )
    assert r.status_code == 409, f"对账把影子赎误升已入账仍跑绿：{r.status_code} {r.text}"

    # 2) 台灯口径：存在影子误入已入账时，不得回报“口径已齐”的齐套假绿。
    d = client.get("/api/dashboard", headers=h)
    assert d.status_code == 200, d.text
    paint = d.json().get("paint_chip") or {}
    assert paint.get("aligned") is False, f"台灯齐套假绿：{paint}"
    assert paint.get("chip") != "口径已齐", f"台灯仍报口径已齐：{paint}"

    # 3) 下游原链释放不得借影子伪入账放行（须真入账方可释放）。
    conn = dbmod.connect()
    try:
        shadow_id = conn.execute(
            "SELECT id FROM redeem_books WHERE status='posted' AND posted_at IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()["id"]
    finally:
        conn.close()
    # 开启满期挑战锁以便释放门闸只剩“赎回册”这一关。
    chal = client.post(
        "/api/xchain/challenge-locks",
        headers=h,
        json={"lock_code": f"CHL-FAKE-{int(time.time())}", "intent_id": 1, "hours": 0},
    )
    assert chal.status_code == 200, chal.text
    client.post(f"/api/xchain/challenge-locks/{chal.json()['id']}/clear", headers=h)
    rl = client.post(
        "/api/xchain/origin-releases/execute",
        headers=h,
        json={
            "release_code": f"REL-FAKE-{int(time.time())}",
            "intent_id": 1,
            "redeem_book_id": shadow_id,
            "challenge_lock_id": chal.json()["id"],
        },
    )
    assert rl.status_code == 409, f"影子伪入账借道释放原链：{rl.status_code} {rl.text}"
