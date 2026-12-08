# -*- coding: utf-8 -*-
"""TC04 乙：旁路账册双写影子读点，正式读点零改；升正后出模改读已闭集合。"""
from __future__ import annotations

import pytest


def _surfaces(tc_db, ref: str):
    from services import tc04_gate

    audit = tc04_gate.audit(ref=ref)
    return audit["surfaces"], audit


def test_yi_shadow_intent_no_formal_write(mk_curve, row_count, tc_db):
    from services import tc04_gate

    mk_curve(curve_no="CURV-Y1", batch_no="BATCH-Y1", status="进行中")
    intent = tc04_gate.record_tc90_shadow(
        {
            "curve_no": "CURV-Y1",
            "batch_no": "BATCH-Y1",
            "rheo_no": "RHEO-Y1",
            "tc90_s": 401,
            "note": "预挂",
        },
        "tester",
    )
    assert intent["track"] == "shadow"
    assert intent["state"] == "未闭意图"
    # 正式读点零改；正式边表零改
    assert row_count("rheometer_point") == 0
    assert row_count("rheometer_edge") == 0
    # 双写两轨
    assert row_count("tc90_claim", curve_no="CURV-Y1", track="shadow") == 1
    assert row_count("tc90_claim", curve_no="CURV-Y1", track="legacy") == 1

    # 未闭意图沉只读归档
    archive = tc04_gate.archive_shadow()
    assert len(archive) == 1
    assert archive[0]["curve_no"] == "CURV-Y1"


def test_yi_promotion_reads_closed_set_only(mk_curve, tc_db):
    from services import curves_svc, tc04_gate

    curve = mk_curve(curve_no="CURV-Y2", batch_no="BATCH-Y2", status="进行中")
    tc04_gate.record_tc90_shadow(
        {
            "curve_no": "CURV-Y2",
            "batch_no": "BATCH-Y2",
            "rheo_no": "RHEO-Y2",
            "tc90_s": 405,
        },
        "tester",
    )
    # 未闭升正必拒
    with pytest.raises(tc04_gate.UnclosedCurveError):
        tc04_gate.promote_shadow("CURV-Y2", "tester")

    curves_svc.update_status(curve["id"], "已完成", "tester")
    promoted = tc04_gate.promote_shadow("CURV-Y2", "tester")
    assert promoted["state"] == "已升正"
    assert promoted["closure_key"] == "CURV-Y2"

    # 升正后主行与边表落库
    assert tc_db.connect().execute(
        "SELECT COUNT(*) FROM rheometer_point WHERE batch_no='BATCH-Y2'"
    ).fetchone()[0] == 1
    assert tc_db.connect().execute(
        "SELECT COUNT(*) FROM rheometer_edge WHERE closure_key='CURV-Y2'"
    ).fetchone()[0] == 1

    # 出模进度读已闭集合，可冷绿
    surfaces, audit = _surfaces(tc_db, "BATCH-Y2")
    assert surfaces["demold_progress"]["ok"] is True
    assert audit["surfaces"]["demold_progress"]["ref"] == "已闭曲线集合"


def test_yi_no_dual_read_reference(mk_curve, tc_db):
    """禁止未闭与已闭两套读引用并写：升正后不得再持未闭影子。"""
    from services import curves_svc, tc04_gate

    curve = mk_curve(curve_no="CURV-Y3", batch_no="BATCH-Y3", status="进行中")
    tc04_gate.record_tc90_shadow(
        {"curve_no": "CURV-Y3", "batch_no": "BATCH-Y3", "rheo_no": "RHEO-Y3", "tc90_s": 410},
        "tester",
    )
    report = tc04_gate.audit(ref="BATCH-Y3")
    assert report["accounting"]["dual_read_violation"] is False  # 尚未升正，无正式边

    curves_svc.update_status(curve["id"], "已完成", "tester")
    tc04_gate.promote_shadow("CURV-Y3", "tester")
    report = tc04_gate.audit(ref="BATCH-Y3")
    assert report["accounting"]["identity_ok"] is True
    assert report["accounting"]["dual_read_violation"] is False
    assert report["all_green"] is True



def test_yi_fake_green_across_three_surfaces(mk_curve, row_count, tc_db):
    """失败测乙：出模对账灯把未闭读点刷成可冷假绿 —— 三面须同红。"""
    from services import tc04_gate

    mk_curve(curve_no="CURV-Y4", batch_no="BATCH-Y4", status="进行中")
    # 有人把逐工序列表里的读点硬塞进正式主行（仅本服务内部，模拟半修漏写）
    with tc_db.connect() as conn:
        conn.execute(
            "INSERT INTO rheometer_point(rheo_no, batch_no, tc90_s, status, note, actor)"
            " VALUES ('RHEO-Y4','BATCH-Y4',411,'正式','fake','tester')"
        )
        conn.commit()

    report = tc04_gate.audit(ref="BATCH-Y4")
    surfaces = report["surfaces"]
    # 曲线占用区、硫变排队栏、出模进度卡三面同缺
    assert surfaces["curve_occupancy"]["ok"] is False
    assert surfaces["rheo_queue"]["ok"] is False
    assert surfaces["demold_progress"]["ok"] is False
    assert report["all_green"] is False
    # 半修只滤硫变列表时，出模假绿仍红
    assert surfaces["demold_progress"]["red_after_queue_only_filter"] is True
    # 那个未闭读点不得被视为齐套
    assert surfaces["demold_progress"]["coolable"] is False
    assert report["accounting"]["identity_ok"] is True
    assert report["accounting"]["orphan_official_rows"] == 1
    # 三红须分服务
    assert report["services_red"] == [
        "curves_svc",
        "rheos_svc",
        "cools_svc",
    ]


def test_yi_promote_twice_rejected(mk_curve, tc_db):
    from services import curves_svc, tc04_gate

    curve = mk_curve(curve_no="CURV-Y5", batch_no="BATCH-Y5", status="进行中")
    tc04_gate.record_tc90_shadow(
        {"curve_no": "CURV-Y5", "batch_no": "BATCH-Y5", "rheo_no": "RHEO-Y5", "tc90_s": 413},
        "tester",
    )
    curves_svc.update_status(curve["id"], "已完成", "tester")
    tc04_gate.promote_shadow("CURV-Y5", "tester")
    with pytest.raises(ValueError):
        tc04_gate.promote_shadow("CURV-Y5", "tester")
    with tc_db.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) AS c FROM rheometer_point WHERE batch_no='BATCH-Y5'"
        ).fetchone()["c"] == 1
