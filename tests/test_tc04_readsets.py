# -*- coding: utf-8 -*-
"""TC04 下游读集合：正式硫变集合与可冷集合都不得混入未闭读点。"""
from __future__ import annotations


def test_formal_set_only_edges(mk_curve, tc_db):
    from services import rheos_svc, tc04_gate

    # 未闭曲线 + 硬塞正式主行（无挂靠边）
    mk_curve(curve_no="CURV-S1", batch_no="BATCH-S1", status="进行中")
    with tc_db.connect() as conn:
        conn.execute(
            "INSERT INTO rheometer_point(rheo_no,batch_no,tc90_s,status)"
            " VALUES ('RHEO-S1','BATCH-S1',420,'正式')"
        )
        conn.commit()
    assert rheos_svc.formal_count() == 0

    curve = mk_curve(curve_no="CURV-S2", batch_no="BATCH-S2", status="已完成")
    tc04_gate.close_curve("CURV-S2", "tester")
    tc04_gate.record_tc90_direct(
        {"curve_no": "CURV-S2", "batch_no": "BATCH-S2", "rheo_no": "RHEO-S2", "tc90_s": 425},
        "tester",
    )
    fs = rheos_svc.formal_set()
    assert len(fs) == 1
    assert fs[0]["closure_key"] == "CURV-S2"


def test_coolable_set_reads_closed_curve_only(mk_curve, tc_db):
    from services import cools_svc, tc04_gate

    mk_curve(curve_no="CURV-C1", batch_no="BATCH-C1", status="进行中")
    assert cools_svc.coolable_count() == 0

    mk_curve(curve_no="CURV-C2", batch_no="BATCH-C2", status="已完成")
    tc04_gate.close_curve("CURV-C2", "tester")
    # 已闭但尚无齐套读点：不可冷
    assert cools_svc.coolable_count() == 0
    tc04_gate.record_tc90_direct(
        {"curve_no": "CURV-C2", "batch_no": "BATCH-C2", "rheo_no": "RHEO-C2", "tc90_s": 430},
        "tester",
    )
    rows = cools_svc.coolable_set()
    assert [r["curve_no"] for r in rows] == ["CURV-C2"]


def test_uniformity_cannot_pre_hang_on_unclosed_curve(mk_curve, row_count, tc_db):
    """均匀席也不准预挂：曲线未闭时，均匀性测写口同拒。"""
    import pytest as _pytest
    from services import tc04_gate, unifys_svc

    mk_curve(curve_no="CURV-U1", batch_no="BATCH-U1", status="进行中")
    with _pytest.raises(tc04_gate.UnclosedCurveError):
        unifys_svc.create_item(
            {"uni_no": "UNI-U1", "batch_no": "BATCH-U1", "rfv": 3.2, "status": "待测"},
            "tester",
        )
    assert row_count("uniformity_check") == 0
    with tc_db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM uniformity_check").fetchone()["c"] == 0

    # 闭档后可预挂
    mk_curve(curve_no="CURV-U2", batch_no="BATCH-U2", status="已完成")
    tc04_gate.close_curve("CURV-U2", "tester")
    item = unifys_svc.create_item(
        {"uni_no": "UNI-U2", "batch_no": "BATCH-U2", "rfv": 3.1, "status": "待测"},
        "tester",
    )
    assert item["uni_no"] == "UNI-U2"


def test_scoped_audit_other_batch_stays_green(mk_curve, tc_db):
    """别单的未闭曲线不应把本单刷红；本单闭档齐套才可绿。"""
    from services import tc04_gate

    mk_curve(curve_no="CURV-Z1", batch_no="BATCH-Z1", status="进行中")  # 别单未闭
    mk_curve(curve_no="CURV-Z2", batch_no="BATCH-Z2", status="已完成")
    tc04_gate.close_curve("CURV-Z2", "tester")
    tc04_gate.record_tc90_direct(
        {"curve_no": "CURV-Z2", "batch_no": "BATCH-Z2", "rheo_no": "RHEO-Z2", "tc90_s": 430},
        "tester",
    )
    a2 = tc04_gate.audit(ref="BATCH-Z2")
    assert a2["all_green"] is True, a2
    assert a2["surfaces"]["demold_progress"]["ok"] is True

    a1 = tc04_gate.audit(ref="BATCH-Z1")
    assert a1["all_green"] is False
    assert a1["services_red"] == ["curves_svc", "rheos_svc", "cools_svc"]


def test_unifys_reject_message_names_action(mk_curve):
    import pytest as _pytest
    from services import tc04_gate, unifys_svc

    mk_curve(curve_no="CURV-U3", batch_no="BATCH-U3", status="进行中")
    with _pytest.raises(tc04_gate.UnclosedCurveError) as ei:
        unifys_svc.create_item(
            {"uni_no": "UNI-U3", "batch_no": "BATCH-U3", "rfv": 3.0, "status": "待测"},
            "tester",
        )
    assert "均匀性测预挂" in str(ei.value)


def test_close_order_new_curve_then_rheo_then_audit(mk_curve, tc_db):
    """闭档 -> 落读点 -> 对账齐套（顺序无关）。"""
    from services import tc04_gate

    mk_curve(curve_no="CURV-O1", batch_no="BATCH-O1", status="已完成")
    tc04_gate.close_curve("CURV-O1", "tester")
    a = tc04_gate.audit(ref="BATCH-O1")
    # 已闭但未挂齐套读点：不可冷，出模面红
    assert a["surfaces"]["demold_progress"]["ok"] is False
    assert a["surfaces"]["demold_progress"]["coolable"] is False
    assert a["all_green"] is False

    tc04_gate.record_tc90_direct(
        {"curve_no": "CURV-O1", "batch_no": "BATCH-O1", "rheo_no": "RHEO-O1", "tc90_s": 431},
        "tester",
    )
    a = tc04_gate.audit(ref="BATCH-O1")
    assert a["surfaces"]["demold_progress"]["ok"] is True
    assert a["surfaces"]["demold_progress"]["coolable"] is True
    assert a["all_green"] is True
