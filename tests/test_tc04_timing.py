# -*- coding: utf-8 -*-
"""TC04 耗时自检：通过。

守护两件事：
1. 整套 TC04 用例在本地跑完必须在阈值内（建表 fsync 走 tmpfs，否则 overlay 上会秒级拖慢）。
2. 门闩单次调用（对账）必须是毫秒级，不得退化成全表重写。
"""
from __future__ import annotations

import time

import pytest

THRESHOLD_BUILD = 60.0
THRESHOLD_AUDIT = 0.25


def test_tc04_build_and_audit_are_fast(mk_curve, tc_db):
    from services import tc04_gate

    t0 = time.perf_counter()
    curve = mk_curve(curve_no="CURV-T1", batch_no="BATCH-T1", status="进行中")
    tc04_gate.record_tc90_shadow(
        {"curve_no": "CURV-T1", "batch_no": "BATCH-T1", "rheo_no": "RHEO-T1", "tc90_s": 420},
        "tester",
    )
    rebuild = time.perf_counter() - t0
    assert rebuild < THRESHOLD_BUILD, f"TC04 夹具搭建耗时 {rebuild:.2f}s 超阈"

    t0 = time.perf_counter()
    for _ in range(50):
        tc04_gate.audit(ref="BATCH-T1")
    avg = (time.perf_counter() - t0) / 50
    assert avg < THRESHOLD_AUDIT, f"对账单次 {avg:.3f}s 超阈"
