# -*- coding: utf-8 -*-
"""TC04 争用：同曲线双记 Tc90 只一路落地。"""
from __future__ import annotations

import threading

import pytest


def test_race_double_tc90_same_curve_is_single_winner(mk_curve, tc_db):
    from services import tc04_gate

    mk_curve(curve_no="CURV-R1", batch_no="BATCH-R1", status="进行中")

    barrier = threading.Barrier(2)
    results: list[str] = []

    def worker(actor: str):
        try:
            barrier.wait(timeout=5)
        except threading.BrokenBarrierError:
            pass
        try:
            tc04_gate.record_tc90_direct(
                {
                    "curve_no": "CURV-R1",
                    "batch_no": "BATCH-R1",
                    "rheo_no": "RHEO-" + actor,
                    "tc90_s": 420,
                    "status": "正式",
                },
                actor,
            )
            results.append("win:" + actor)
        except tc04_gate.UnclosedCurveError:
            results.append("reject-unclosed:" + actor)
        except Exception as e:  # noqa: BLE001
            results.append("reject-other:" + actor + ":" + type(e).__name__)

    threads = [threading.Thread(target=worker, args=(a,)) for a in ("alice", "bob")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    # 未闭态：两路都应被未闭门闩斩掉，且只留一路「抢记」痕迹
    with tc_db.connect() as conn:
        claims = conn.execute(
            "SELECT curve_no, track, COUNT(*) AS c FROM tc90_claim WHERE curve_no='CURV-R1'"
        ).fetchall()
        point_rows = conn.execute(
            "SELECT COUNT(*) AS c FROM rheometer_point WHERE batch_no='BATCH-R1'"
        ).fetchone()["c"]
        edge_rows = conn.execute(
            "SELECT COUNT(*) AS c FROM rheometer_edge WHERE curve_no='CURV-R1'"
        ).fetchone()["c"]

    # 胜负只一路：claim 台账里同曲线同轨最多 1 条（唯一约束兜底）
    rows = [(r["track"], r["c"]) for r in claims]
    assert all(c <= 1 for _, c in rows), rows
    assert point_rows == 0
    assert edge_rows == 0
    # 两路都未落地正式写
    assert not any(r.startswith("win:") for r in results), results
    assert len([r for r in results if r.startswith("reject-")]) == 2


def test_race_closed_curve_single_winner(mk_curve, tc_db):
    from services import tc04_gate

    curve = mk_curve(curve_no="CURV-R2", batch_no="BATCH-R2", status="已完成")
    tc04_gate.close_curve("CURV-R2", "tester", "夹具闭档")

    barrier = threading.Barrier(2)
    results: list[str] = []
    lock = threading.Lock()

    def worker(actor: str):
        try:
            barrier.wait(timeout=5)
        except threading.BrokenBarrierError:
            pass
        try:
            tc04_gate.record_tc90_direct(
                {
                    "curve_no": "CURV-R2",
                    "batch_no": "BATCH-R2",
                    "rheo_no": "RHEO-" + actor,
                    "tc90_s": 430,
                    "status": "正式",
                },
                actor,
            )
            with lock:
                results.append("win:" + actor)
        except Exception as e:  # noqa: BLE001
            with lock:
                results.append("reject:" + actor + ":" + type(e).__name__)

    threads = [threading.Thread(target=worker, args=(a,)) for a in ("alice", "bob")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    winners = [r for r in results if r.startswith("win:")]
    assert len(winners) == 1, results
    with tc_db.connect() as conn:
        n_point = conn.execute(
            "SELECT COUNT(*) AS c FROM rheometer_point WHERE batch_no='BATCH-R2'"
        ).fetchone()["c"]
        n_edge = conn.execute(
            "SELECT COUNT(*) AS c FROM rheometer_edge WHERE curve_no='CURV-R2'"
        ).fetchone()["c"]
    assert n_point == 1
    assert n_edge == 1
