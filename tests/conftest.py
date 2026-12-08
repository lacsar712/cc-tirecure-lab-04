# -*- coding: utf-8 -*-
"""TC04 用例共用夹具。

db 模块在导入时缓存了 TIRECURE_DATA 路径。pytest 中多个用例各用独立 tmp_path，
所以夹具直接改写 db.DATA / db.DB_PATH，避免模块级缓存串库。
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def _fast_dir(tmp_path: Path) -> Path:
    """schema 建表 fsync 在 overlay 上很慢；有 tmpfs 就优先，退回 tmp_path。"""
    shm = Path("/dev/shm")
    if shm.is_dir() and os.access(shm, os.W_OK):
        try:
            probe = shm / f"tc04-probe-{uuid.uuid4().hex}"
            probe.mkdir()
            probe.rmdir()
            return shm
        except OSError:
            pass
    return tmp_path


@pytest.fixture(autouse=True)
def _isolate_db(tmp_path, monkeypatch):
    import db

    base = _fast_dir(tmp_path)
    unique = base / f"tc04-{tmp_path.name}-{uuid.uuid4().hex[:8]}"
    unique.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(db, "DATA", unique)
    monkeypatch.setattr(db, "DB_PATH", unique / "tirecure.sqlite3")
    monkeypatch.setenv("TIRECURE_DATA", str(unique))
    yield
    try:
        for child in unique.glob("*"):
            child.unlink()
        unique.rmdir()
    except OSError:
        pass


@pytest.fixture
def tc_db(_isolate_db):
    import db

    db.ensure_db()
    return db


@pytest.fixture
def mk_curve(tc_db):
    def _mk(curve_no: str, batch_no: str, status: str = "进行中", peak_c: float = 150.0):
        from services import curves_svc

        return curves_svc.create_item(
            {
                "curve_no": curve_no,
                "batch_no": batch_no,
                "peak_c": peak_c,
                "status": status,
            },
            "tester",
        )

    return _mk


@pytest.fixture
def row_count(tc_db):
    def _count(table: str, **where):
        allowed = {
            "rheometer_point",
            "rheometer_edge",
            "tc90_claim",
            "curve_closure",
            "curve_detail",
            "press_curve",
            "demold_cool",
            "uniformity_check",
        }
        if table not in allowed:
            raise ValueError("unsupported table " + table)
        sql = f"SELECT COUNT(*) AS c FROM {table}"
        if where:
            cols = list(where.keys())
            sql += " WHERE " + " AND ".join(f"{c}=?" for c in cols)
        with tc_db.connect() as conn:
            return int(conn.execute(sql, tuple(where[c] for c in where)).fetchone()["c"])

    return _count
