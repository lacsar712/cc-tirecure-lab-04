# -*- coding: utf-8 -*-
"""TC04 主链写口复现：硫变仪读点台的真实写口不得在未闭曲线上落正式读点。

这条用例先在原始快照上跑红（原始 rheos_svc.create_item 直接 INSERT 主行，
不认曲线是否已闭），修好后转绿。
"""
from __future__ import annotations

import pytest


def test_real_rheo_write_surface_rejects_unclosed(mk_curve, row_count):
    from services import rheos_svc, tc04_gate

    mk_curve(curve_no="CURV-W1", batch_no="BATCH-W1", status="进行中")
    with pytest.raises(tc04_gate.UnclosedCurveError):
        rheos_svc.create_item(
            {"rheo_no": "RHEO-W1", "batch_no": "BATCH-W1", "tc90_s": 420, "status": "正式"},
            "tester",
        )
    assert row_count("rheometer_point") == 0
    assert row_count("rheometer_edge") == 0


def test_real_rheo_write_surface_lands_on_closed(mk_curve, row_count):
    from services import rheos_svc, tc04_gate

    mk_curve(curve_no="CURV-W2", batch_no="BATCH-W2", status="已完成")
    tc04_gate.close_curve("CURV-W2", "tester")
    item = rheos_svc.create_item(
        {"rheo_no": "RHEO-W2", "batch_no": "BATCH-W2", "tc90_s": 430, "status": "正式"},
        "tester",
    )
    assert item["tc90_s"] == 430.0
    assert row_count("rheometer_point") == 1
    assert row_count("rheometer_edge", closure_key="CURV-W2") == 1


def test_real_rheo_write_without_curve_stays_out_of_formal_set(tc_db):
    from services import rheos_svc

    # 无曲线可挂：允许落孤立主行，但正式集合零增
    item = rheos_svc.create_item(
        {"rheo_no": "RHEO-W3", "batch_no": "BATCH-NONE", "tc90_s": 440, "status": "正式"},
        "tester",
    )
    assert item["id"]
    assert rheos_svc.formal_count() == 0
