#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TC04 两路并发抢记同曲线 Tc90。

用法：
    TIRECURE_DATA=/tmp/tc04 PYTHONPATH=backend python3 scripts/race_tc04_unclosed_rheo.py

两路并发（甲侧直写 / 乙侧影子）各自抢同一开档曲线，校验：
- 正式读点主行与挂靠边零涨；
- 同曲线同轨只留一条台账（唯一键兜底）；
- 未闭原因写进曲线详情；
- 曲线未闭态未被改动。
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db  # noqa: E402

if not os.environ.get("TIRECURE_DATA"):
    print("请显式设置 TIRECURE_DATA（脚本不替你落库）")
    raise SystemExit(2)

db.ensure_db()

from services import curves_svc, tc04_gate  # noqa: E402

CURVE = "CURV-RACE-90"
BATCH = "BATCH-RACE-90"
N = 2


def setup():
    if tc04_gate.curve_state(CURVE):
        return
    curves_svc.create_item(
        {"curve_no": CURVE, "batch_no": BATCH, "peak_c": 151.0, "status": "进行中"},
        "racer-setup",
    )


def main() -> int:
    setup()
    barrier = threading.Barrier(N)
    outcomes: list[tuple[str, str]] = []
    lock = threading.Lock()

    def direct():
        barrier.wait(timeout=10)
        try:
            tc04_gate.record_tc90_direct(
                {
                    "curve_no": CURVE,
                    "batch_no": BATCH,
                    "rheo_no": "RHEO-DIRECT",
                    "tc90_s": 418,
                    "status": "正式",
                },
                "racer-direct",
            )
            with lock:
                outcomes.append(("direct", "landed"))
        except Exception as e:  # noqa: BLE001
            with lock:
                outcomes.append(("direct", type(e).__name__))

    def shadow():
        barrier.wait(timeout=10)
        for i in range(8):
            try:
                tc04_gate.record_tc90_shadow(
                    {
                        "curve_no": CURVE,
                        "batch_no": BATCH,
                        "rheo_no": f"RHEO-SHADOW-{i}",
                        "tc90_s": 420 + i,
                    },
                    "racer-shadow",
                )
                with lock:
                    outcomes.append(("shadow", "landed"))
            except Exception as e:  # noqa: BLE001
                with lock:
                    outcomes.append(("shadow", type(e).__name__))

    threads = [threading.Thread(target=direct), threading.Thread(target=shadow)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    with db.connect() as conn:
        n_point = conn.execute(
            "SELECT COUNT(*) AS c FROM rheometer_point WHERE batch_no=?", (BATCH,)
        ).fetchone()["c"]
        n_edge = conn.execute(
            "SELECT COUNT(*) AS c FROM rheometer_edge WHERE closure_key=?", (CURVE,)
        ).fetchone()["c"]
        n_shadow = conn.execute(
            "SELECT COUNT(*) AS c FROM tc90_claim WHERE curve_no=? AND track='shadow'",
            (CURVE,),
        ).fetchone()["c"]
        n_legacy = conn.execute(
            "SELECT COUNT(*) AS c FROM tc90_claim WHERE curve_no=? AND track='legacy'",
            (CURVE,),
        ).fetchone()["c"]
        curve_status = conn.execute(
            "SELECT status FROM press_curve WHERE curve_no=?", (CURVE,)
        ).fetchone()["status"]
        n_detail = conn.execute(
            "SELECT COUNT(*) AS c FROM curve_detail WHERE curve_no=? AND kind='未闭拒写'",
            (CURVE,),
        ).fetchone()["c"]

    report = tc04_gate.audit(ref=BATCH)
    wins_direct = [o for o in outcomes if o == ("direct", "landed")]

    checks = {
        "正式读点主行零涨": n_point == 0,
        "挂靠边零涨": n_edge == 0,
        "同曲线影子只一路": n_shadow <= 1,
        "同曲线legacy轨只一路": n_legacy <= 1,
        "未闭拒写详情已记": n_detail >= 1,
        "曲线未闭态未断": curve_status == "进行中",
        "甲侧未落地": len(wins_direct) == 0,
        "三面对账非全绿": report["all_green"] is False,
    }
    print("两路结果：", outcomes)
    print("计数：", {"point": n_point, "edge": n_edge, "shadow": n_shadow,
                   "legacy": n_legacy, "detail": n_detail, "curve_status": curve_status})
    ok = True
    for name, passed in checks.items():
        print(("通过  " if passed else "失败  ") + name)
        ok = ok and passed
    if not ok:
        print("竞态校验失败")
        return 1
    print("竞态校验通过：同曲线两侧抢记只一路，未闭不落读点")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
