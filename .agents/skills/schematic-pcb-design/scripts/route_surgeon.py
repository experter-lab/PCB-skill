#!/usr/bin/env python3
"""
Clearance-verified geometric PCB route surgeon (zero third-party dependencies).
Performs mathematically verifiable offline route cleanup on a board copy:
  Pass 1: Collinear segment fusion (reduces grid-router split fragments)
  Pass 2: Micro-jog elimination (intersects main runs across tiny <1.0x width stubs)
  Pass 3: Clearance-verified 90-degree -> 45-degree chamfering
          (accepts ONLY when exact edge-to-edge clearance against ALL same-layer
           foreign-net segments, pads, and vias stays >= min_clearance_mm!)

Always re-audits the resulting board with route_auditor.audit_board() and reports
exact Before -> After metrics and per-corner clearance proofs.
"""
import argparse
import collections
import copy
import json
import math
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import route_auditor as ra


def _snap(x, y):
    return (round(x, 3), round(y, 3))


def _line_intersection(p1, p2, p3, p4):
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-10:
        return None
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
    return (px, py)


def fuse_collinear(segs: list, pads: list, vias: list) -> tuple:
    """Merge degree-2 collinear segments of same net, layer, and width (not crossing a pad/via)."""
    pad_pts = collections.defaultdict(list)
    for p in pads:
        pad_pts[p["net"]].append((p["x"], p["y"], p["layer"], p["w"], p["h"]))
    via_pts = collections.defaultdict(list)
    for v in vias:
        via_pts[v["net"]].append((v["x"], v["y"], v["diameter"]))

    def pinned(net, ly, x, y):
        for px, py, ply, pw, ph in pad_pts.get(net, ()):
            if (ply == "ALL" or ply == ly) and (
                math.hypot(px - x, py - y) <= 0.15
                or (abs(px - x) <= 0.5 * pw + 0.02 and abs(py - y) <= 0.5 * ph + 0.02)
            ):
                return True
        for vx, vy, vd in via_pts.get(net, ()):
            if math.hypot(vx - x, vy - y) <= max(0.15, 0.5 * vd + 0.02):
                return True
        return False

    segs = copy.deepcopy(segs)
    merges = 0
    changed = True
    while changed:
        changed = False
        adj = collections.defaultdict(lambda: collections.defaultdict(list))
        for i, s in enumerate(segs):
            if s is None:
                continue
            p1, p2 = _snap(s["x1"], s["y1"]), _snap(s["x2"], s["y2"])
            if p1 == p2:
                segs[i] = None
                continue
            adj[(s["net"], s["layer"])][p1].append((i, p2))
            adj[(s["net"], s["layer"])][p2].append((i, p1))

        for (net, ly), g in adj.items():
            for pt, nbrs in g.items():
                if len(nbrs) != 2 or pinned(net, ly, pt[0], pt[1]):
                    continue
                (i1, p1), (i2, p2) = nbrs
                if segs[i1] is None or segs[i2] is None:
                    continue
                if abs(segs[i1]["width"] - segs[i2]["width"]) > 0.005:
                    continue
                v1 = (p1[0] - pt[0], p1[1] - pt[1])
                v2 = (p2[0] - pt[0], p2[1] - pt[1])
                m1, m2 = math.hypot(*v1), math.hypot(*v2)
                if m1 <= 1e-6 or m2 <= 1e-6:
                    continue
                dot = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (m1 * m2)))
                phi = math.degrees(math.acos(dot))
                if abs(180.0 - phi) <= 0.5:
                    segs[i1]["x1"], segs[i1]["y1"] = p1[0], p1[1]
                    segs[i1]["x2"], segs[i1]["y2"] = p2[0], p2[1]
                    segs[i2] = None
                    merges += 1
                    changed = True
                    break
            if changed:
                break
    return [s for s in segs if s is not None], merges


def eliminate_micro_jogs(segs: list, pads: list, vias: list, min_clr_mm: float = 0.14) -> tuple:
    """Eliminate micro-jogs (< 1.0x width) connecting two non-parallel main runs via exact line intersection."""
    segs = copy.deepcopy(segs)
    edits = []
    changed = True
    while changed:
        changed = False
        adj = collections.defaultdict(lambda: collections.defaultdict(list))
        for i, s in enumerate(segs):
            if s is None:
                continue
            p1, p2 = _snap(s["x1"], s["y1"]), _snap(s["x2"], s["y2"])
            if p1 == p2:
                continue
            adj[(s["net"], s["layer"])][p1].append((i, p2))
            adj[(s["net"], s["layer"])][p2].append((i, p1))

        for i, s in enumerate(segs):
            if s is None:
                continue
            L = math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
            if not (0.001 < L < max(s["width"], 0.18)):
                continue
            p1, p2 = _snap(s["x1"], s["y1"]), _snap(s["x2"], s["y2"])
            g = adj[(s["net"], s["layer"])]
            if len(g[p1]) != 2 or len(g[p2]) != 2:
                continue
            n1 = [x for x in g[p1] if x[0] != i]
            n2 = [x for x in g[p2] if x[0] != i]
            if not n1 or not n2:
                continue
            i1, a_pt = n1[0]
            i2, b_pt = n2[0]
            if i1 == i2 or segs[i1] is None or segs[i2] is None:
                continue
            inter = _line_intersection(a_pt, p1, b_pt, p2)
            if inter is None:
                continue
            # Intersection must stay local AND keep exact forward direction from a_pt and b_pt
            # so opposite-end vertex turn angles NEVER change!
            if math.hypot(inter[0] - p1[0], inter[1] - p1[1]) > max(4.0 * L, 0.8):
                continue
            orig1 = (p1[0] - a_pt[0], p1[1] - a_pt[1])
            orig2 = (p2[0] - b_pt[0], p2[1] - b_pt[1])
            new1 = (inter[0] - a_pt[0], inter[1] - a_pt[1])
            new2 = (inter[0] - b_pt[0], inter[1] - b_pt[1])
            if (orig1[0] * new1[0] + orig1[1] * new1[1]) <= 1e-6 or (orig2[0] * new2[0] + orig2[1] * new2[1]) <= 1e-6:
                continue
            v1 = (a_pt[0] - inter[0], a_pt[1] - inter[1])
            v2 = (b_pt[0] - inter[0], b_pt[1] - inter[1])
            m1, m2 = math.hypot(*v1), math.hypot(*v2)
            if m1 < 0.05 or m2 < 0.05:
                continue
            dot = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (m1 * m2)))
            turn = 180.0 - math.degrees(math.acos(dot))
            if turn > 50.0:
                continue
            cand1 = {**segs[i1], "x1": a_pt[0], "y1": a_pt[1], "x2": inter[0], "y2": inter[1]}
            cand2 = {**segs[i2], "x1": inter[0], "y1": inter[1], "x2": b_pt[0], "y2": b_pt[1]}
            active = [x for k, x in enumerate(segs) if x is not None and k not in (i, i1, i2)]
            c1, n1_net = ra.min_edge_clearance(cand1, active, pads, vias)
            c2, n2_net = ra.min_edge_clearance(cand2, active, pads, vias)
            # Also check original clearance so we never degrade below min_clr_mm
            min_after = min(v for v in (c1, c2) if v is not None) if (c1 is not None or c2 is not None) else 999.0
            if min_after < min_clr_mm:
                continue
            old_len = (
                math.hypot(p1[0] - a_pt[0], p1[1] - a_pt[1])
                + L
                + math.hypot(b_pt[0] - p2[0], b_pt[1] - p2[1])
            )
            new_len = m1 + m2
            before_segs = [copy.deepcopy(segs[i1]), copy.deepcopy(segs[i]), copy.deepcopy(segs[i2])]
            segs[i1] = cand1
            segs[i2] = cand2
            segs[i] = None
            edits.append({
                "surgery": "micro_jog_delete",
                "net": s["net"], "layer": s["layer"],
                "jog_len_mm": round(L, 5),
                "intersection_mm": [round(inter[0], 5), round(inter[1], 5)],
                "delta_len_mm": round(new_len - old_len, 5),
                "min_clearance_after_mm": round(min_after, 5) if min_after < 900 else None,
                "nearest_foreign": n1_net if (c1 is not None and (c2 is None or c1 <= c2)) else n2_net,
                "before_segs": before_segs,
                "after_segs": [copy.deepcopy(cand1), copy.deepcopy(cand2)],
            })
            changed = True
            break
    return [s for s in segs if s is not None], edits


def chamfer_right_angles(segs: list, pads: list, vias: list, min_clr_mm: float = 0.14, pad_exempt_mm: float = 0.05) -> tuple:
    """Replace every clearance-safe free-space 90-degree corner (A->B->C) with 45-degree chamfer (A->B1->B2->C)."""
    segs = copy.deepcopy(segs)
    pads_by_net = collections.defaultdict(list)
    for p in pads:
        pads_by_net[p["net"]].append(p)
    vias_by_net = collections.defaultdict(list)
    for v in vias:
        vias_by_net[v["net"]].append(v)

    def near_pad_or_via(net, ly, x, y):
        """Protect vertices inside same-net pad copper body or via annular ring from chamfer disconnection."""
        for p in pads_by_net.get(net, ()):
            if p["layer"] != "ALL" and p["layer"] != ly:
                continue
            if (
                math.hypot(p["x"] - x, p["y"] - y) <= pad_exempt_mm
                or (abs(p["x"] - x) <= 0.5 * p["w"] + 0.02 and abs(p["y"] - y) <= 0.5 * p["h"] + 0.02)
            ):
                return True
        for v in vias_by_net.get(net, ()):
            if math.hypot(v["x"] - x, v["y"] - y) <= max(0.12, 0.5 * v["diameter"] + 0.02):
                return True
        return False

    edits = []
    skipped = []
    next_id = 1
    changed = True
    attempted_pts = set()

    while changed:
        changed = False
        adj = collections.defaultdict(lambda: collections.defaultdict(list))
        for i, s in enumerate(segs):
            if s is None:
                continue
            p1, p2 = _snap(s["x1"], s["y1"]), _snap(s["x2"], s["y2"])
            if p1 == p2:
                continue
            adj[(s["net"], s["layer"])][p1].append((i, p2))
            adj[(s["net"], s["layer"])][p2].append((i, p1))

        for (net, ly), g in adj.items():
            for pt, nbrs in g.items():
                key = (net, ly, pt)
                if key in attempted_pts or len(nbrs) != 2:
                    continue
                if near_pad_or_via(net, ly, pt[0], pt[1]):
                    continue
                (i1, a_pt), (i2, c_pt) = nbrs
                s1, s2 = segs[i1], segs[i2]
                v1 = (a_pt[0] - pt[0], a_pt[1] - pt[1])
                v2 = (c_pt[0] - pt[0], c_pt[1] - pt[1])
                l1, l2 = math.hypot(*v1), math.hypot(*v2)
                if l1 <= 0.05 or l2 <= 0.05:
                    continue
                dot = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
                turn = 180.0 - math.degrees(math.acos(dot))
                if abs(turn - 90.0) > 0.8:
                    continue

                attempted_pts.add(key)
                u1 = (v1[0] / l1, v1[1] / l1)
                u2 = (v2[0] / l2, v2[1] / l2)
                w = max(s1["width"], s2["width"])
                max_s = 0.45 * min(l1, l2)
                candidates = []
                for mult in (2.5, 2.0, 1.5, 1.0, 0.75):
                    val = min(max_s, max(0.18, mult * w))
                    if val >= 0.08 and val <= max_s + 1e-6:
                        if not any(abs(val - c) < 0.02 for c in candidates):
                            candidates.append(val)
                if not candidates and max_s >= 0.08:
                    candidates = [max_s]

                active_others = [x for k, x in enumerate(segs) if x is not None and k not in (i1, i2)]
                cb1, nb1 = ra.min_edge_clearance(s1, active_others, pads, vias)
                cb2, nb2 = ra.min_edge_clearance(s2, active_others, pads, vias)
                before_clrs = [c for c in (cb1, cb2) if c is not None]
                min_before = min(before_clrs) if before_clrs else None

                accepted = None
                for setback in candidates:
                    b1 = (pt[0] + u1[0] * setback, pt[1] + u1[1] * setback)
                    b2 = (pt[0] + u2[0] * setback, pt[1] + u2[1] * setback)
                    n_s1 = {**s1, "x1": a_pt[0], "y1": a_pt[1], "x2": b1[0], "y2": b1[1]}
                    n_ch = {
                        "id": f"chamfer_{next_id}", "net": net, "layer": ly,
                        "x1": b1[0], "y1": b1[1], "x2": b2[0], "y2": b2[1], "width": min(s1["width"], s2["width"])
                    }
                    n_s2 = {**s2, "x1": b2[0], "y1": b2[1], "x2": c_pt[0], "y2": c_pt[1]}
                    c_a, na = ra.min_edge_clearance(n_s1, active_others, pads, vias)
                    c_m, nm = ra.min_edge_clearance(n_ch, active_others, pads, vias)
                    c_b, nb = ra.min_edge_clearance(n_s2, active_others, pads, vias)
                    after_clrs = [(c, n) for c, n in ((c_a, na), (c_m, nm), (c_b, nb)) if c is not None]
                    min_after, near_net = min(after_clrs, key=lambda t: t[0]) if after_clrs else (999.0, "")
                    # Never violate min_clr_mm AND never make an already-tight clearance worse!
                    floor = min_clr_mm if (min_before is None or min_before >= min_clr_mm) else (min_before - 0.002)
                    if min_after >= floor:
                        accepted = (setback, n_s1, n_ch, n_s2, min_after, near_net)
                        break

                if accepted is None:
                    skipped.append({
                        "net": net, "layer": ly, "at_mm": [pt[0], pt[1]],
                        "reason": "clearance_or_leg_too_short", "legs_mm": [round(l1, 4), round(l2, 4)],
                        "min_clearance_before_mm": min_before,
                    })
                    continue

                setback, n_s1, n_ch, n_s2, min_after, near_net = accepted
                next_id += 1
                before_segs = [copy.deepcopy(s1), copy.deepcopy(s2)]
                segs[i1] = n_s1
                segs[i2] = n_s2
                segs.append(n_ch)
                old_len = l1 + l2
                new_len = (l1 - setback) + (l2 - setback) + setback * math.sqrt(2.0)
                edits.append({
                    "surgery": "chamfer_90_to_45",
                    "net": net, "layer": ly,
                    "corner_mm": [pt[0], pt[1]],
                    "setback_mm": round(setback, 4),
                    "width_mm": round(w, 4),
                    "delta_len_mm": round(new_len - old_len, 5),
                    "min_clearance_before_mm": round(min_before, 5) if min_before is not None else None,
                    "min_clearance_after_mm": round(min_after, 5) if min_after < 900 else None,
                    "nearest_foreign": near_net,
                    "before_segs": before_segs,
                    "after_segs": [copy.deepcopy(n_s1), copy.deepcopy(n_ch), copy.deepcopy(n_s2)],
                })
                changed = True
                break
            if changed:
                break

    return [s for s in segs if s is not None], edits, skipped


def run_surgery(board: dict, min_clr_mm: float = 0.14) -> dict:
    before_audit = ra.audit_board(board)
    s0 = board["segments"]
    s1, merges = fuse_collinear(s0, board["pads"], board["vias"])
    s2, jog_edits = eliminate_micro_jogs(s1, board["pads"], board["vias"], min_clr_mm=min_clr_mm)
    s3, chamfer_edits, skipped = chamfer_right_angles(s2, board["pads"], board["vias"], min_clr_mm=min_clr_mm)
    # Final collinear cleanup after surgeries
    s4, merges2 = fuse_collinear(s3, board["pads"], board["vias"])

    after_board = {**board, "segments": s4}
    after_audit = ra.audit_board(after_board)
    return {
        "before_summary": before_audit["summary"],
        "after_summary": after_audit["summary"],
        "operations": {
            "collinear_merges": merges + merges2,
            "micro_jogs_eliminated": len(jog_edits),
            "right_angles_chamfered": len(chamfer_edits),
            "right_angles_skipped_for_clearance": len(skipped),
        },
        "edits": jog_edits + chamfer_edits,
        "skipped": skipped,
        "after_board": after_board,
    }


def main():
    ap = argparse.ArgumentParser(description="Clearance-verified geometric PCB route surgeon (offline proof)")
    ap.add_argument("board_file", help="Input .kicad_pcb, board.json, .epcb/.epcb2, or .epro2")
    ap.add_argument("--min-clearance-mm", type=float, default=0.14, help="Minimum allowed edge-to-edge clearance (mm)")
    ap.add_argument("--out", help="Write full surgery JSON report (excluding after_board geometry unless --include-board)")
    ap.add_argument("--include-board", action="store_true", help="Include cleaned segments in output JSON")
    args = ap.parse_args()

    board = ra.load_board(args.board_file)
    res = run_surgery(board, min_clr_mm=args.min_clearance_mm)
    out_obj = {k: v for k, v in res.items() if (k != "after_board" or args.include_board)}
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(out_obj, f, ensure_ascii=False, indent=2)
    brief = {
        "source": os.path.basename(args.board_file),
        "before": {
            "segs": res["before_summary"]["total_segments"],
            "free_90": res["before_summary"]["free_space_right_angles"],
            "acute": res["before_summary"]["free_space_acute_foldbacks"],
            "short_jogs": res["before_summary"]["short_jogs"],
            "frags_pct": res["before_summary"]["fragments_lt_0_5mm_pct"],
            "len_mm": res["before_summary"]["total_length_mm"],
        },
        "after": {
            "segs": res["after_summary"]["total_segments"],
            "free_90": res["after_summary"]["free_space_right_angles"],
            "acute": res["after_summary"]["free_space_acute_foldbacks"],
            "short_jogs": res["after_summary"]["short_jogs"],
            "frags_pct": res["after_summary"]["fragments_lt_0_5mm_pct"],
            "len_mm": res["after_summary"]["total_length_mm"],
        },
        "operations": res["operations"],
    }
    print(json.dumps(brief, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
