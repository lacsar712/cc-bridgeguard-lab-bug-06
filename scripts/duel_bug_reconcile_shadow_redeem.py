"""双会话互斥脚本：duel_bug_reconcile_shadow_redeem。

对账映赎错类埋雷（bridgeguard-bugfix-06）见证用：两个独立会话并发抢
「修链reconcile_shadow_redeem争用」过账位。要求：
- 一方占位后，另一会话对账跑批须被 409 拦下，零增（不写过账位、不改已入账累计）；
- 争用痕迹（lock_events）可复核；
- 占位方释放后，对账跑批恢复 200。

用法：
    PYTHONPATH=backend python scripts/duel_bug_reconcile_shadow_redeem.py
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402

CONTENTION_KEY = "修链reconcile_shadow_redeem争用"


def _client():
    from fastapi.testclient import TestClient

    from app import app

    return TestClient(app)


def _login(client, user, password) -> dict:
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _posted_count(client, h) -> int:
    rows = client.get("/api/xchain/redeem-books", headers=h).json()
    return sum(1 for r in rows if r.get("status") == "posted")


def main() -> int:
    db = ROOT / "data" / "duel_bug_reconcile_shadow_redeem.db"
    dbmod.DB_PATH = db
    if db.exists():
        db.unlink()
    dbmod.init_db()

    client = _client()
    holder = _login(client, "operator", "mint123")
    challenger = _login(client, "admin", "bridge123")

    ok = True

    # 会话甲抢占过账位。
    r = client.post(
        "/api/locks/acquire",
        headers=holder,
        json={"resource_key": CONTENTION_KEY, "reason": "duel 双会话互斥"},
    )
    if r.status_code != 200:
        print("FAIL: 会话甲占位失败", r.status_code, r.text)
        return 1

    before_runs = len(client.get("/api/xchain/reconcile/runs", headers=challenger).json())
    before_posted = _posted_count(client, challenger)

    # 会话乙（并发线程）对账跑批，应被争用位拦下。
    result: dict = {}

    def _challenge():
        result["r"] = client.post(
            "/api/xchain/reconcile/runs",
            headers=challenger,
            json={"run_code": f"RCN-DUEL-{int(time.time())}", "bridge_id": 1, "note": "duel"},
        )

    # 会话甲保持占位（不释放），乙在另一线程抢跑。
    t = threading.Thread(target=_challenge)
    t.start()
    t.join()

    rr = result["r"]
    if rr.status_code != 409:
        print(f"FAIL: 对账越位写过账位（期望 409，实得 {rr.status_code}）{rr.text}")
        ok = False

    after_runs = len(client.get("/api/xchain/reconcile/runs", headers=challenger).json())
    if after_runs != before_runs:
        print("FAIL: 争用失败仍写入对账跑批（应零增）")
        ok = False
    if _posted_count(client, challenger) != before_posted:
        print("FAIL: 争用失败污染已入账累计")
        ok = False

    events = client.get("/api/locks", headers=challenger).json()
    if not any(e.get("resource_key") == CONTENTION_KEY for e in events):
        print("FAIL: 争用位无痕可复核")
        ok = False

    # 释放后恢复。
    client.post("/api/locks/release", headers=holder, json={"resource_key": CONTENTION_KEY})
    r3 = client.post(
        "/api/xchain/reconcile/runs",
        headers=challenger,
        json={"run_code": f"RCN-DUEL-OK-{int(time.time())}", "bridge_id": 1},
    )
    if r3.status_code != 200:
        print(f"FAIL: 争用位释放后对账仍异常 {r3.status_code} {r3.text}")
        ok = False

    print("duel_bug_reconcile_shadow_redeem:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
