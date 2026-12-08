# -*- coding: utf-8 -*-
"""TC04 门闩 · 未闭曲线不得落硫变读点。

四条钉死：
1. 读点正式不涨 —— 未闭曲线直写 Tc90 同事务拒主行与挂靠边。
2. 未闭原因写在曲线详情 —— curve_detail 记「未闭拒写」。
3. 未闭态未断 —— 拒写不得改曲线状态。
4. 同曲线两侧抢记只一路 —— tc90_claim 唯一键兜底。

两路架构：
- 甲：record_tc90_direct 同事务写 rheometer_point + rheometer_edge，未闭即整体回滚。
- 乙：record_tc90_shadow 只写旁路账册 tc90_claim（shadow/legacy 双轨），
      正式读点零改；promote_shadow 升正后才落主行+边；
      出模进度读集只看 curve_closure 的已闭曲线集合，未闭意图沉只读归档。
"""
from __future__ import annotations

import sqlite3
from typing import Any

from db import audit as log_audit, connect, now_iso

CLOSED_STATUS = "已完成"
SHADOW_STATE = "未闭意图"
PROMOTED_STATE = "已升正"
ARCHIVED_STATE = "只读归档"


class UnclosedCurveError(ValueError):
    """曲线未闭，拒写正式硫变读点。"""

    def __init__(self, curve_no: str, status: str, action: str = "硫变读点"):
        self.curve_no = curve_no
        self.status = status
        self.action = action
        super().__init__(f"曲线{curve_no}未闭（当前态={status}），拒写{action}")


def _connect_immediate() -> sqlite3.Connection:
    """写口用 IMMEDIATE 事务，串行化同曲线抢记。"""
    conn = connect()
    conn.isolation_level = None
    conn.execute("BEGIN IMMEDIATE")
    return conn


def _row(conn, sql: str, params=()) -> dict[str, Any] | None:
    r = conn.execute(sql, params).fetchone()
    return dict(r) if r else None


def curve_state(curve_no: str) -> dict[str, Any] | None:
    with connect() as conn:
        return _row(
            conn,
            "SELECT * FROM press_curve WHERE curve_no=? ORDER BY id DESC LIMIT 1",
            (curve_no,),
        )


def closure_of(curve_no: str) -> dict[str, Any] | None:
    with connect() as conn:
        return _row(conn, "SELECT * FROM curve_closure WHERE curve_no=?", (curve_no,))


def is_closed(conn, curve_no: str) -> bool:
    """已闭集合以 curve_closure 为准；曲线态=已完成 才可闭档。"""
    cur = _row(
        conn,
        "SELECT status FROM press_curve WHERE curve_no=? ORDER BY id DESC LIMIT 1",
        (curve_no,),
    )
    if not cur or cur["status"] != CLOSED_STATUS:
        return False
    return _row(conn, "SELECT id FROM curve_closure WHERE curve_no=?", (curve_no,)) is not None


def note_curve_detail(conn, curve_no: str, kind: str, text: str, actor: str) -> None:
    conn.execute(
        "INSERT INTO curve_detail(curve_no, kind, text, actor, created_at) VALUES (?,?,?,?,?)",
        (curve_no, kind, text, actor, now_iso()),
    )


def close_curve(curve_no: str, actor: str, note: str = "") -> dict[str, Any]:
    """曲线闭档：状态须已完成，写曲线闭档键主表。"""
    with connect() as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = _row(
                conn,
                "SELECT * FROM press_curve WHERE curve_no=? ORDER BY id DESC LIMIT 1",
                (curve_no,),
            )
            if not cur:
                raise ValueError("曲线不存在")
            if cur["status"] != CLOSED_STATUS:
                raise UnclosedCurveError(curve_no, str(cur["status"]))
            if _row(conn, "SELECT id FROM curve_closure WHERE curve_no=?", (curve_no,)):
                conn.execute("COMMIT")
                return _row(conn, "SELECT * FROM curve_closure WHERE curve_no=?", (curve_no,)) or {}
            conn.execute(
                "INSERT INTO curve_closure(curve_no, batch_no, closed_at, closed_by, note)"
                " VALUES (?,?,?,?,?)",
                (curve_no, cur["batch_no"], now_iso(), actor, note),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    log_audit("curve_closure", 0, "close", f"曲线{curve_no}闭档", actor)
    return closure_of(curve_no) or {}


def record_tc90_direct(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """甲侧：同事务写硫变读点主行与曲线挂靠边；未闭整体拒写。"""
    data = dict(payload or {})
    curve_no = str(data.get("curve_no") or "").strip()
    batch_no = str(data.get("batch_no") or "").strip()
    rheo_no = str(data.get("rheo_no") or "").strip()
    if not curve_no:
        raise ValueError("curve_no不能为空")
    if not batch_no:
        raise ValueError("batch_no不能为空")
    if not rheo_no:
        raise ValueError("rheo_no不能为空")
    if data.get("tc90_s") in (None, ""):
        raise ValueError("tc90_s不能为空")
    tc90_s = float(data["tc90_s"])
    status = str(data.get("status") or "正式")

    conn = _connect_immediate()
    try:
        cur = _row(
            conn,
            "SELECT * FROM press_curve WHERE curve_no=? ORDER BY id DESC LIMIT 1",
            (curve_no,),
        )
        status_now = str(cur["status"]) if cur else "未知"
        if not is_closed(conn, curve_no):
            # 未闭原因写在曲线详情；拒写不得改曲线态；整体回滚不涨主行/边
            note_curve_detail(
                conn,
                curve_no,
                "未闭拒写",
                f"曲线未闭（当前态={status_now}），拒写硫变读点 Tc90={tc90_s}",
                actor,
            )
            conn.execute("COMMIT")  # 仅留详情，正式表零改
            raise UnclosedCurveError(curve_no, status_now)

        existing = _row(
            conn, "SELECT id FROM rheometer_edge WHERE closure_key=?", (curve_no,)
        )
        if existing:
            conn.execute("COMMIT")
            raise ValueError(f"曲线{curve_no}已有硫变读点，同曲线只一路")

        # 主行 + 挂靠边同事务
        ins = conn.execute(
            "INSERT INTO rheometer_point(rheo_no, batch_no, tc90_s, status, note, actor,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                rheo_no,
                batch_no,
                tc90_s,
                status,
                data.get("note") or "",
                actor,
                now_iso(),
                now_iso(),
            ),
        )
        rheo_id = int(ins.lastrowid)
        conn.execute(
            "INSERT INTO rheometer_edge(rheo_id, curve_no, closure_key, batch_no, tc90_s,"
            " linked_at, actor) VALUES (?,?,?,?,?,?,?)",
            (rheo_id, curve_no, curve_no, batch_no, tc90_s, now_iso(), actor),
        )
        conn.execute(
            "INSERT INTO curve_detail(curve_no, kind, text, actor, created_at)"
            " VALUES (?,?,?,?,?)",
            (curve_no, "已闭落点", f"硫变读点{rheo_no} Tc90={tc90_s} 已落主行与边", actor, now_iso()),
        )
        conn.execute("COMMIT")
    except UnclosedCurveError:
        raise
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()

    log_audit("rheometer_point", rheo_id, "create", f"甲侧硫变读点写入 curve={curve_no}", actor)
    with connect() as c2:
        item = _row(c2, "SELECT * FROM rheometer_point WHERE id=?", (rheo_id,)) or {}
    return item


def record_tc90_shadow(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """乙侧：意图先入旁路账册，双写两轨影子读点；正式读点零改。"""
    data = dict(payload or {})
    curve_no = str(data.get("curve_no") or "").strip()
    batch_no = str(data.get("batch_no") or "").strip()
    rheo_no = str(data.get("rheo_no") or "").strip()
    if not curve_no:
        raise ValueError("curve_no不能为空")
    if not batch_no:
        raise ValueError("batch_no不能为空")
    if not rheo_no:
        raise ValueError("rheo_no不能为空")
    if data.get("tc90_s") in (None, ""):
        raise ValueError("tc90_s不能为空")
    tc90_s = float(data["tc90_s"])
    note = str(data.get("note") or "")

    conn = _connect_immediate()
    try:
        cur = _row(
            conn,
            "SELECT * FROM press_curve WHERE curve_no=? ORDER BY id DESC LIMIT 1",
            (curve_no,),
        )
        status_now = str(cur["status"]) if cur else "未知"
        if _row(conn, "SELECT id FROM tc90_claim WHERE curve_no=? AND track='shadow'", (curve_no,)):
            conn.execute("COMMIT")
            raise ValueError(f"曲线{curve_no}已有未闭意图，同曲线只一路")

        ts = now_iso()
        state = SHADOW_STATE if status_now != CLOSED_STATUS else PROMOTED_STATE
        shadow = conn.execute(
            "INSERT INTO tc90_claim(curve_no, batch_no, rheo_no, tc90_s, track, state,"
            " note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (curve_no, batch_no, rheo_no, tc90_s, "shadow", state, note, actor, ts, ts),
        )
        shadow_id = int(shadow.lastrowid)
        # 双写两轨：legacy 轨影子镜像，正式表不动
        conn.execute(
            "INSERT INTO tc90_claim(curve_no, batch_no, rheo_no, tc90_s, track, state,"
            " note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (curve_no, batch_no, rheo_no, tc90_s, "legacy", state, note, actor, ts, ts),
        )
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()

    log_audit("tc90_claim", shadow_id, "create", f"乙侧未闭意图 curve={curve_no}", actor)
    with connect() as c2:
        item = _row(c2, "SELECT * FROM tc90_claim WHERE id=?", (shadow_id,)) or {}
    return item


def promote_shadow(curve_no: str, actor: str) -> dict[str, Any]:
    """乙侧升正：曲线已闭才可升正；升正后主行+边落库，出模改读已闭集合。"""
    conn = _connect_immediate()
    try:
        shadow = _row(
            conn, "SELECT * FROM tc90_claim WHERE curve_no=? AND track='shadow'", (curve_no,)
        )
        if not shadow:
            conn.execute("COMMIT")
            raise ValueError("未闭意图不存在")
        if not is_closed(conn, curve_no):
            note_curve_detail(
                conn,
                curve_no,
                "未闭拒写",
                f"未闭意图升正被拒（当前态={shadow['state']}），曲线仍未闭",
                actor,
            )
            conn.execute("COMMIT")
            raise UnclosedCurveError(curve_no, str(shadow["state"]))
        if _row(conn, "SELECT id FROM rheometer_edge WHERE closure_key=?", (curve_no,)):
            conn.execute("COMMIT")
            raise ValueError(f"曲线{curve_no}已升正过，不得重复升正")

        ins = conn.execute(
            "INSERT INTO rheometer_point(rheo_no, batch_no, tc90_s, status, note, actor,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                shadow["rheo_no"],
                shadow["batch_no"],
                float(shadow["tc90_s"]),
                "正式",
                shadow.get("note") or "",
                actor,
                now_iso(),
                now_iso(),
            ),
        )
        rheo_id = int(ins.lastrowid)
        conn.execute(
            "INSERT INTO rheometer_edge(rheo_id, curve_no, closure_key, batch_no, tc90_s,"
            " linked_at, actor) VALUES (?,?,?,?,?,?,?)",
            (
                rheo_id,
                curve_no,
                curve_no,
                shadow["batch_no"],
                float(shadow["tc90_s"]),
                now_iso(),
                actor,
            ),
        )
        conn.execute(
            "UPDATE tc90_claim SET state=?, updated_at=? WHERE curve_no=? AND track='shadow'",
            (PROMOTED_STATE, now_iso(), curve_no),
        )
        conn.execute("COMMIT")
    except UnclosedCurveError:
        raise
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()

    log_audit("tc90_claim", 0, "promote", f"未闭意图升正 curve={curve_no}", actor)
    with connect() as c2:
        item = _row(
            c2, "SELECT * FROM tc90_claim WHERE curve_no=? AND track='shadow'", (curve_no,)
        ) or {}
    item["closure_key"] = curve_no
    return item


def archive_shadow() -> list[dict[str, Any]]:
    """未闭意图沉只读归档：只读查询，不改正式表。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM tc90_claim WHERE state=? AND track='shadow' ORDER BY id",
            (SHADOW_STATE,),
        ).fetchall()
    return [dict(r) for r in rows]


def _closed_set(conn) -> set[str]:
    rows = conn.execute(
        "SELECT c.curve_no FROM curve_closure c JOIN press_curve p ON p.curve_no=c.curve_no"
        " WHERE p.status=?",
        (CLOSED_STATUS,),
    ).fetchall()
    return {r["curve_no"] for r in rows}


def audit(ref: str = "") -> dict[str, Any]:
    """三面对账：曲线占用区、硫变排队栏、出模进度卡同缺同红。

    带 ref（批号/曲线号）时，三面只对账该批号名下曲线：
    别的批号还挂着未闭曲线不算本单假绿；本单未闭则三面必红。
    """
    with connect() as conn:
        closed = _closed_set(conn)
        curves = conn.execute("SELECT * FROM press_curve ORDER BY id DESC").fetchall()
        points = conn.execute("SELECT * FROM rheometer_point ORDER BY id DESC").fetchall()
        edges = conn.execute("SELECT * FROM rheometer_edge ORDER BY id DESC").fetchall()
        claims = conn.execute("SELECT * FROM tc90_claim ORDER BY id DESC").fetchall()
        closure_rows = conn.execute("SELECT * FROM curve_closure ORDER BY id DESC").fetchall()

        all_closed = closed
        scoped_curves = curves
        scoped_points = points
        if ref:
            scoped_curves = [
                c for c in curves if c["batch_no"] == ref or c["curve_no"] == ref
            ]
            scoped_points = [p for p in points if p["batch_no"] == ref]
            # 本单闭档 = 全库闭档 ∩ 本单曲线；未闭曲线占用区只看本单
            closed = {c["curve_no"] for c in scoped_curves} & all_closed

        edge_by_curve = {e["closure_key"]: e for e in edges}
        closure_by_curve = {c["curve_no"]: c for c in closure_rows}
        unclosed = [c for c in scoped_curves if c["curve_no"] not in closed]

        # 账实同源（闭档键主表 ↔ 读点边 ↔ 读点主行 三表联查）：
        # 每条边必须指向存在的闭档键主表行；边指向的主行必须存在；边键=曲线键。
        identity_bad = 0
        official_ids = {p["id"] for p in points}
        for e in edges:
            if e["closure_key"] != e["curve_no"]:
                identity_bad += 1
            if e["closure_key"] not in closure_by_curve:
                identity_bad += 1
            if e["rheo_id"] not in official_ids:
                identity_bad += 1

        # 未挂边的正式读点（含无 curve_no 列的老行，以 batch 反查开档曲线）
        curve_by_batch = {c["batch_no"]: c["curve_no"] for c in curves}
        orphan_official = 0
        for p in scoped_points:
            cn = curve_by_batch.get(p["batch_no"])
            if cn and cn not in closed:
                # 曲线未闭却存在正式主行，无论是否挂边，都是漏写/偷记
                orphan_official += 1
            elif cn and cn in edge_by_curve:
                e = edge_by_curve[cn]
                if e["rheo_id"] != p["id"]:
                    orphan_official += 1

        # 同曲线双读引用：未闭意图影子与正式边并存（升正谱系不算）
        dual_read = False
        for c in claims:
            if (
                c["track"] == "shadow"
                and c["state"] == SHADOW_STATE
                and c["curve_no"] in edge_by_curve
            ):
                dual_read = True

        # 三面同缺：任一曲线未闭，三项都不得报齐套
        red_curve_refs = [c["curve_no"] for c in unclosed]
        # 未闭但被塞了正式读点的批号，也令三面红
        leaked_batches = set()
        for p in scoped_points:
            cn = curve_by_batch.get(p["batch_no"])
            if cn and cn not in closed:
                leaked_batches.add(p["batch_no"])
        curve_occ_ok = not red_curve_refs and not leaked_batches
        rheo_queue_ok = not red_curve_refs and not leaked_batches
        # 出模进度卡：未闭或漏读都红；已闭但缺齐套读点也不得可冷
        missing_rheo = [
            c["curve_no"]
            for c in scoped_curves
            if c["curve_no"] in closed and c["curve_no"] not in edge_by_curve
        ]
        demold_ok = (
            not red_curve_refs
            and not leaked_batches
            and not missing_rheo
            and bool(closed)
        )

        services_red = []
        if not curve_occ_ok:
            services_red.append("curves_svc")
        if not rheo_queue_ok:
            services_red.append("rheos_svc")
        if not demold_ok:
            services_red.append("cools_svc")

        surfaces = {
            "curve_occupancy": {
                "ok": curve_occ_ok,
                "service": "curves_svc",
                "open_curves": red_curve_refs,
                "detail": "未闭曲线占用区未断" if not curve_occ_ok else "占用区齐套",
            },
            "rheo_queue": {
                "ok": rheo_queue_ok,
                "service": "rheos_svc",
                "leaked_batches": sorted(leaked_batches),
                "detail": (
                    "硫变排队栏混入未闭读点（漏批见 left）"
                    if leaked_batches
                    else ("排队栏受未闭曲线牵制" if not rheo_queue_ok else "排队栏齐套")
                ),
            },
            "demold_progress": {
                "ok": demold_ok,
                "service": "cools_svc",
                "ref": "已闭曲线集合",
                "coolable": demold_ok,
                "missing_rheo": missing_rheo,
                "red_after_queue_only_filter": bool(leaked_batches or red_curve_refs),
                "detail": (
                    "已闭曲线缺齐套读点，不可冷"
                    if missing_rheo
                    else ("出模进度卡对未闭读点假绿" if not demold_ok else "可冷齐套")
                ),
            },
        }
        return {
            "ref": ref,
            "accounting": {
                "identity_ok": identity_bad == 0,
                "identity_bad_rows": identity_bad,
                "orphan_official_rows": orphan_official,
                "dual_read_violation": dual_read,
                "closed_set": sorted(closed),
                "edge_count": len(edges),
                "official_count": len(points),
                "claim_count": len(claims),
                "closure_rows": len(closure_rows),
            },
            "surfaces": surfaces,
            "services_red": services_red,
            "all_green": curve_occ_ok and rheo_queue_ok and demold_ok and identity_bad == 0 and not dual_read,
        }


def bundle() -> dict[str, Any]:
    return {
        "service": "tc04_gate.py",
        "title": "未闭曲线硫变读点门闩",
        "closed_status": CLOSED_STATUS,
        "claim_tracks": ["shadow", "legacy"],
        "surfaces": ["curve_occupancy", "rheo_queue", "demold_progress"],
    }
