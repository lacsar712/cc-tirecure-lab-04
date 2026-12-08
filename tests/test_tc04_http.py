# -*- coding: utf-8 -*-
"""TC04 HTTP 接线：未闭拒写须映射 409，乙侧影子不碰正式读点。"""
from __future__ import annotations

import json

import pytest


@pytest.fixture
def client(tc_db):
    from http_core import boot, handle

    boot()
    import auth

    token = auth.login("dispatcher", "tirecure")
    assert token

    def call(method, path, body=None):
        st, payload, ctype, *_ = handle(
            method, path, body, {"tirecure_session": token}, {}, None
        )
        return st, json.loads(payload.decode("utf-8")) if payload else None

    return call


def test_http_direct_unclosed_maps_409(client, mk_curve):
    mk_curve(curve_no="CURV-H1", batch_no="BATCH-H1", status="进行中")
    st, data = client(
        "POST",
        "/api/tc04/direct",
        {"curve_no": "CURV-H1", "batch_no": "BATCH-H1", "rheo_no": "RHEO-H1", "tc90_s": 430},
    )
    assert st == 409
    assert data["code"] == "unclosed_curve"


def test_http_shadow_then_audit(client, mk_curve):
    mk_curve(curve_no="CURV-H2", batch_no="BATCH-H2", status="进行中")
    st, data = client(
        "POST",
        "/api/tc04/shadow",
        {"curve_no": "CURV-H2", "batch_no": "BATCH-H2", "rheo_no": "RHEO-H2", "tc90_s": 431},
    )
    assert st == 200
    assert data["item"]["track"] == "shadow"

    st, audit = client("GET", "/api/tc04/audit?ref=BATCH-H2")
    assert st == 200
    assert audit["all_green"] is False
    assert audit["surfaces"]["demold_progress"]["ok"] is False


def test_board_gate_closed_on_unclosed_curve(client, mk_curve):
    mk_curve(curve_no="CURV-B1", batch_no="BATCH-B1", status="进行中")
    st, board = client("GET", "/api/gate/board")
    assert st == 200
    assert board["gate_open"] is False
    assert board["tc04"]["all_green"] is False
    assert board["tc04"]["services_red"] == ["curves_svc", "rheos_svc", "cools_svc"]


def test_generic_rheo_route_maps_unclosed_to_409(client, mk_curve):
    mk_curve(curve_no="CURV-G1", batch_no="BATCH-G1", status="进行中")
    st, data = client(
        "POST",
        "/api/rheos",
        {"rheo_no": "RHEO-G1", "batch_no": "BATCH-G1", "tc90_s": 420, "status": "正式"},
    )
    assert st == 409
    assert data["code"] == "unclosed_curve"
