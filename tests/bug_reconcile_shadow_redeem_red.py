"""失败测甲：「reconcile_shadow_redeem 埋雷复现」——影子赎仍计已入账列。"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

DB_FILE = ROOT / "data" / "bug_reconcile_shadow_redeem_red.db"

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    dbmod.DB_PATH = DB_FILE
    if DB_FILE.exists():
        DB_FILE.unlink()
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


@pytest.fixture(name="reconcile_shadow_redeem_埋雷复现")
def _shadow_fixture(client):
    """点名夹具：对账影子赎误入已入账列的上游复现。"""
    return client


def auth(client, user="operator", password="mint123"):
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _posted_books(client, h) -> list[dict]:
    rows = client.get("/api/xchain/redeem-books", headers=h).json()
    return [r for r in rows if r.get("status") == "posted"]


def test_shadow_redeem_must_not_enter_booked_column(reconcile_shadow_redeem_埋雷复现):
    """影子赎只落对账草案簿，禁计入已入账（posted）累计。"""
    client = reconcile_shadow_redeem_埋雷复现
    h = auth(client)
    before = _posted_books(client, h)
    code = f"RDM-SHADOW-{int(time.time() * 1000)}"
    r = client.post(
        "/api/xchain/redeem-books/shadow",
        headers=h,
        json={
            "book_code": code,
            "intent_id": 1,
            "challenge_lock_id": 1,
            "mint_voucher_id": 1,
            "redeem_amount": "1",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # 影子赎不得升入已入账列。
    assert body["status"] == "draft", f"影子赎误升已入账：{body}"
    assert body["posted_at"] is None, f"影子赎不得落过账时点：{body}"
    after = _posted_books(client, h)
    assert after == before, "影子赎污染了已入账累计（账实漂移）"
