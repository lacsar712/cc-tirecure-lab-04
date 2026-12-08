# -*- coding: utf-8 -*-
"""TC04 甲：未闭曲线直写 Tc90 必须同事务拒写主行与挂靠边。"""
from __future__ import annotations

import pytest


def _detail_texts(tc_db, curve_no):
    with tc_db.connect() as conn:
        rows = conn.execute(
            "SELECT kind, text FROM curve_detail WHERE curve_no=? ORDER BY id",
            (curve_no,),
        ).fetchall()
    return [(r["kind"], r["text"]) for r in rows]


def _curve_status(tc_db, curve_no):
    with tc_db.connect() as conn:
        r = conn.execute(
            "SELECT status FROM press_curve WHERE curve_no=?", (curve_no,)
        ).fetchone()
    return r["status"] if r else None


def test_jia_rejects_unclosed_curve(mk_curve, row_count, tc_db):
    from services import tc04_gate

    mk_curve(curve_no="CURV-J1", batch_no="BATCH-J1", status="进行中")
    with pytest.raises(tc04_gate.UnclosedCurveError):
        tc04_gate.record_tc90_direct(
            {
                "curve_no": "CURV-J1",
                "batch_no": "BATCH-J1",
                "rheo_no": "RHEO-J1",
                "tc90_s": 420,
                "status": "正式",
                "note": "偷记",
            },
            "tester",
        )

    # 读点正式不涨；边表未绑开档键
    assert row_count("rheometer_point") == 0
    assert row_count("rheometer_edge") == 0
    assert row_count("tc90_claim") == 0
    # 未闭原因写在曲线详情
    details = _detail_texts(tc_db, "CURV-J1")
    assert any(kind == "未闭拒写" and "未闭" in text and "进行中" in text for kind, text in details)
    # 未闭态未断
    assert _curve_status(tc_db, "CURV-J1") == "进行中"


def test_jia_closed_curve_writes_main_and_edge_atomically(mk_curve, row_count, tc_db):
    from services import curves_svc, tc04_gate

    curve = mk_curve(curve_no="CURV-J2", batch_no="BATCH-J2", status="进行中")
    curves_svc.update_status(curve["id"], "已完成", "tester")

    item = tc04_gate.record_tc90_direct(
        {
            "curve_no": "CURV-J2",
            "batch_no": "BATCH-J2",
            "rheo_no": "RHEO-J2",
            "tc90_s": 430,
            "status": "正式",
        },
        "tester",
    )

    assert item["tc90_s"] == 430.0
    assert row_count("rheometer_point") == 1
    assert row_count("rheometer_edge") == 1
    assert row_count("curve_closure", curve_no="CURV-J2") == 1

    with tc_db.connect() as conn:
        edge = conn.execute(
            "SELECT * FROM rheometer_edge WHERE curve_no=?", ("CURV-J2",)
        ).fetchone()
        main = conn.execute(
            "SELECT * FROM rheometer_point WHERE id=?", (edge["rheo_id"],)
        ).fetchone()
        closure = conn.execute(
            "SELECT * FROM curve_closure WHERE curve_no=?", ("CURV-J2",)
        ).fetchone()
    assert edge["closure_key"] == "CURV-J2"
    assert closure["closed_at"]
    assert main["tc90_s"] == edge["tc90_s"] == 430.0

    audit = tc04_gate.audit(ref="BATCH-J2")
    assert audit["accounting"]["identity_ok"] is True
    assert audit["surfaces"]["demold_progress"]["ok"] is True
    assert audit["all_green"] is True


def test_jia_open_edge_never_bound_to_open_key(mk_curve, tc_db):
    """失败态复现：主行已有、曲线仍未闭、边表仍绑开档键 —— 对账必须点名三红。"""
    from services import tc04_gate

    mk_curve(curve_no="CURV-J3", batch_no="BATCH-J3", status="升温中")
    # 手工构造坏态：绕过门闩塞主行 + 开档键边
    with tc_db.connect() as conn:
        ins = conn.execute(
            "INSERT INTO rheometer_point(rheo_no, batch_no, tc90_s, status, note, actor)"
            " VALUES ('RHEO-J3','BATCH-J3',420,'正式','偷记','tester')"
        )
        rheo_id = int(ins.lastrowid)
        conn.execute(
            "INSERT INTO rheometer_edge(rheo_id, curve_no, closure_key, batch_no, tc90_s)"
            " VALUES (?,?,?,?,?)",
            (rheo_id, "CURV-J3", "CURV-J3", "BATCH-J3", 420),
        )
        conn.commit()

    audit = tc04_gate.audit(ref="BATCH-J3")
    # 账实不同源：开档键没有闭档键主表行
    assert audit["accounting"]["identity_ok"] is False
    assert audit["accounting"]["identity_bad_rows"] >= 1
    assert audit["accounting"]["orphan_official_rows"] >= 1
    # 三面同红，且分服务
    assert audit["surfaces"]["curve_occupancy"]["ok"] is False
    assert audit["surfaces"]["rheo_queue"]["ok"] is False
    assert audit["surfaces"]["demold_progress"]["ok"] is False
    assert audit["services_red"] == ["curves_svc", "rheos_svc", "cools_svc"]
    assert audit["all_green"] is False

