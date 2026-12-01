"""失败测·争用：修链reconcile_shadow_redeem争用（双会话互斥双抢，禁写过账位）。"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

DB_FILE = ROOT / "data" / "bug_reconcile_shadow_redeem_race.db"

from app import app  # noqa: E402

CONTENTION_KEY = "修链reconcile_shadow_redeem争用"


@pytest.fixture(scope="module")
def client():
    dbmod.DB_PATH = DB_FILE
    if DB_FILE.exists():
        DB_FILE.unlink()
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def auth(client, user, password):
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _posted_count(client, h) -> int:
    rows = client.get("/api/xchain/redeem-books", headers=h).json()
    return sum(1 for r in rows if r.get("status") == "posted")


def test_reconcile_honours_contention_slot(client):
    """双会话双抢：一方占位，对账跑批不得越位写过账位（零增），痕可复核。"""
    holder = auth(client, "operator", "mint123")
    challenger = auth(client, "admin", "bridge123")

    before_runs = client.get("/api/xchain/reconcile/runs", headers=challenger).json()
    before_posted = _posted_count(client, challenger)

    # 会话甲抢占争用位。
    r = client.post(
        "/api/locks/acquire",
        headers=holder,
        json={"resource_key": CONTENTION_KEY, "reason": "修链reconcile_shadow_redeem争用"},
    )
    assert r.status_code == 200, r.text

    # 会话乙对账跑批：不得越位写过账位，须被争用位拦下。
    r2 = client.post(
        "/api/xchain/reconcile/runs",
        headers=challenger,
        json={"run_code": f"RCN-RACE-{int(time.time())}", "bridge_id": 1, "note": "争用测"},
    )
    assert r2.status_code == 409, f"对账越位写过账位（未受争用位约束）：{r2.status_code} {r2.text}"

    # 零增：不得新增对账跑批，不得改动已入账累计。
    after_runs = client.get("/api/xchain/reconcile/runs", headers=challenger).json()
    assert len(after_runs) == len(before_runs), "争用失败仍写入对账跑批"
    assert _posted_count(client, challenger) == before_posted, "争用失败污染已入账累计"

    # 痕可复核：争用位留痕。
    events = client.get("/api/locks", headers=challenger).json()
    assert any(e.get("resource_key") == CONTENTION_KEY for e in events), "争用位无留痕"

    # 释放争用位后，对账跑批恢复（确认拦阻来自争用位而非坏数据）。
    client.post("/api/locks/release", headers=holder, json={"resource_key": CONTENTION_KEY})
    r3 = client.post(
        "/api/xchain/reconcile/runs",
        headers=challenger,
        json={"run_code": f"RCN-RACE-OK-{int(time.time())}", "bridge_id": 1},
    )
    assert r3.status_code == 200, f"争用位释放后对账仍异常：{r3.status_code} {r3.text}"
