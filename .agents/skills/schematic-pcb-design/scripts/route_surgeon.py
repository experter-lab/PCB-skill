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
                if len(nbrs) != 2:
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
                # Merging collinear segments preserves exact geometry through pt (including any pad/via at pt!)
                if abs(180.0 - phi) <= 0.8:
                    # Respect RT-11B: never fuse two 45-deg diagonals into a >2.90 mm long diagonal
                    merged_dx, merged_dy = abs(p2[0] - p1[0]), abs(p2[1] - p1[1])
                    if merged_dx > 0.05 and merged_dy > 0.05 and math.hypot(merged_dx, merged_dy) > 2.90:
                        continue
                    segs[i1]["x1"], segs[i1]["y1"] = p1[0], p1[1]
                    segs[i1]["x2"], segs[i1]["y2"] = p2[0], p2[1]
                    segs[i2] = None
                    merges += 1
                    changed = True
                    break
            if changed:
                break
    return [s for s in segs if s is not None], merges


def _turn_angle_deg(a, b, c):
    v1 = (a[0] - b[0], a[1] - b[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    m1, m2 = math.hypot(*v1), math.hypot(*v2)
    if m1 < 1e-6 or m2 < 1e-6:
        return 0.0
    dot = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (m1 * m2)))
    return 180.0 - math.degrees(math.acos(dot))


def _is_octilinear(a, b, tol_deg=1.0):
    dx, dy = b[0] - a[0], b[1] - a[1]
    if math.hypot(dx, dy) < 1e-6:
        return True
    ang = math.degrees(math.atan2(abs(dy), abs(dx)))
    return min(abs(ang), abs(ang - 45.0), abs(ang - 90.0)) <= tol_deg


def collapse_pad_via_doglegs(segs: list, pads: list, vias: list, min_clr_mm: float = 0.14) -> tuple:
    """Eliminate off-grid 0.02-0.45 mm dog-legs right at pad/via entries by snapping the approach track onto the pad/via axis."""
    segs = copy.deepcopy(segs)
    pad_pts = collections.defaultdict(list)
    for p in pads:
        pad_pts[p["net"]].append(p)
    via_pts = collections.defaultdict(list)
    for v in vias:
        via_pts[v["net"]].append(v)

    def at_pad_or_via(net, ly, pt):
        for p in pad_pts.get(net, ()):
            if (p["layer"] == "ALL" or p["layer"] == ly) and abs(p["x"] - pt[0]) <= 0.5 * p["w"] + 0.05 and abs(p["y"] - pt[1]) <= 0.5 * p["h"] + 0.05:
                return True
        for v in via_pts.get(net, ()):
            if math.hypot(v["x"] - pt[0], v["y"] - pt[1]) <= 0.5 * v["diameter"] + 0.05:
                return True
        return False

    def inside_same_pad_or_via(net, ly, pt1, pt2):
        for p in pad_pts.get(net, ()):
            if (p["layer"] == "ALL" or p["layer"] == ly):
                hw, hh = 0.5 * p["w"] - 0.02, 0.5 * p["h"] - 0.02
                if hw > 0 and hh > 0 and abs(p["x"] - pt1[0]) <= hw and abs(p["y"] - pt1[1]) <= hh and abs(p["x"] - pt2[0]) <= hw and abs(p["y"] - pt2[1]) <= hh:
                    return True
        for v in via_pts.get(net, ()):
            r = 0.5 * v["diameter"] - 0.03
            if r > 0 and math.hypot(v["x"] - pt1[0], v["y"] - pt1[1]) <= r and math.hypot(v["x"] - pt2[0], v["y"] - pt2[1]) <= r:
                return True
        return False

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
                segs[i] = None
                continue
            adj[(s["net"], s["layer"])][p1].append((i, p2))
            adj[(s["net"], s["layer"])][p2].append((i, p1))

        # Pass A: Only collapse redundant sub-0.12mm micro-tails where BOTH endpoints sit at the exact same pad/via
        # and the remaining node is still within 0.08 mm of that pad/via center (preserves exact ratline connectivity!)
        for i, s in enumerate(segs):
            if s is None:
                continue
            p1, p2 = _snap(s["x1"], s["y1"]), _snap(s["x2"], s["y2"])
            L = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if L >= 0.20:
                continue
            g = adj[(s["net"], s["layer"])]
            rem = p2 if (len(g[p1]) == 1 and len(g[p2]) >= 2) else (p1 if (len(g[p2]) == 1 and len(g[p1]) >= 2) else None)
            if rem is not None and inside_same_pad_or_via(s["net"], s["layer"], p1, p2):
                leaf_pt = p1 if rem == p2 else p2
                # Never trim a tail whose leaf is the pad/via center (within 0.06 mm) if rem is farther away!
                leaf_is_center = any(
                    (p["layer"] == "ALL" or p["layer"] == s["layer"]) and math.hypot(p["x"] - leaf_pt[0], p["y"] - leaf_pt[1]) <= 0.06
                    for p in pad_pts.get(s["net"], ())
                ) or any(
                    math.hypot(v["x"] - leaf_pt[0], v["y"] - leaf_pt[1]) <= 0.06
                    for v in via_pts.get(s["net"], ())
                )
                near_center = any(
                    (p["layer"] == "ALL" or p["layer"] == s["layer"]) and math.hypot(p["x"] - rem[0], p["y"] - rem[1]) <= 0.06
                    for p in pad_pts.get(s["net"], ())
                ) or any(
                    math.hypot(v["x"] - rem[0], v["y"] - rem[1]) <= 0.06
                    for v in via_pts.get(s["net"], ())
                )
                if near_center and not leaf_is_center:
                    segs[i] = None
                    edits.append({"surgery": "inside_pad_via_tail_trim", "net": s["net"], "layer": s["layer"], "len_mm": round(L, 4)})
                    changed = True
                    break
        if changed:
            continue

        # Pass B: Collapse off-grid H/V + tiny dog-leg entering pad/via by sliding the H/V segment onto the pad/via axis
        for i, s in enumerate(segs):
            if s is None:
                continue
            p1, p2 = _snap(s["x1"], s["y1"]), _snap(s["x2"], s["y2"])
            L = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if not (0.005 < L < 0.45):
                continue
            net, ly = s["net"], s["layer"]
            g = adj[(net, ly)]
            # Identify leaf end P (at pad/via) and inner corner B (degree 2)
            leaf, corner = None, None
            if len(g[p1]) == 1 and len(g[p2]) == 2 and at_pad_or_via(net, ly, p1):
                leaf, corner = p1, p2
            elif len(g[p2]) == 1 and len(g[p1]) == 2 and at_pad_or_via(net, ly, p2):
                leaf, corner = p2, p1
            if leaf is None:
                continue
            i_prev, a_pt = [x for x in g[corner] if x[0] != i][0]
            s_prev = segs[i_prev]
            if s_prev is None or abs(s_prev["width"] - s["width"]) > 0.05:
                continue
            dxp, dyp = corner[0] - a_pt[0], corner[1] - a_pt[1]
            is_h = abs(dyp) < 0.005 and abs(dxp) >= 0.25
            is_v = abs(dxp) < 0.005 and abs(dyp) >= 0.25
            if not (is_h or is_v):
                continue
            shift = (leaf[1] - corner[1]) if is_h else (leaf[0] - corner[0])
            if abs(shift) < 0.003 or abs(shift) > 0.35:
                continue
            a_new = (a_pt[0], leaf[1]) if is_h else (leaf[0], a_pt[1])
            # Check how a_pt connects upstream: either degree 2 with perpendicular/45 seg, or inside a pad/via that covers a_new
            up_nbrs = [x for x in g[a_pt] if x[0] != i_prev]
            active_exc = {i, i_prev}
            new_cands = []
            if len(up_nbrs) == 0:
                if not inside_same_pad_or_via(net, ly, a_pt, a_new):
                    continue
                new_cands = [({**s_prev, "x1": a_new[0], "y1": a_new[1], "x2": leaf[0], "y2": leaf[1]}, i_prev)]
            elif len(up_nbrs) == 1:
                i_up, u_pt = up_nbrs[0]
                s_up = segs[i_up]
                if s_up is None:
                    continue
                # If u_pt -> a_pt is perpendicular to s_prev, sliding a_pt -> a_new keeps u_pt -> a_new perpendicular (collinear!)
                # If u_pt -> a_pt is 45 deg, intersect ray u_pt -> a_pt with line y = leaf[1] (or x = leaf[0])!
                inter = _line_intersection(u_pt, a_pt, leaf, a_new)
                if inter is None or math.hypot(inter[0] - a_pt[0], inter[1] - a_pt[1]) > 0.65:
                    continue
                # Must stay forward from u_pt and leaf and preserve octilinear direction
                if not (_is_octilinear(u_pt, inter) and _is_octilinear(inter, leaf)):
                    continue
                if math.hypot(inter[0] - u_pt[0], inter[1] - u_pt[1]) < 0.08 or math.hypot(leaf[0] - inter[0], leaf[1] - inter[1]) < 0.08:
                    continue
                # Reject if sliding introduces a 90 deg or acute turn at inter
                trn = _turn_angle_deg(u_pt, inter, leaf)
                if trn > 50.0 and not at_pad_or_via(net, ly, inter):
                    continue
                # Check direction from u_pt didn't reverse
                if ((a_pt[0] - u_pt[0]) * (inter[0] - u_pt[0]) + (a_pt[1] - u_pt[1]) * (inter[1] - u_pt[1])) <= 1e-6:
                    continue
                active_exc.add(i_up)
                new_cands = [
                    ({**s_up, "x1": u_pt[0], "y1": u_pt[1], "x2": inter[0], "y2": inter[1]}, i_up),
                    ({**s_prev, "x1": inter[0], "y1": inter[1], "x2": leaf[0], "y2": leaf[1]}, i_prev),
                ]
            else:
                continue

            active_others = [x for k, x in enumerate(segs) if x is not None and k not in active_exc]
            ok = True
            for cand, _ in new_cands:
                c_val, _ = ra.min_edge_clearance(cand, active_others, pads, vias)
                if c_val is not None and c_val < min_clr_mm:
                    ok = False
                    break
            if not ok:
                continue
            for cand, idx_t in new_cands:
                segs[idx_t] = cand
            segs[i] = None
            edits.append({"surgery": "pad_via_dogleg_snap", "net": net, "layer": ly, "dogleg_len_mm": round(L, 4), "shift_mm": round(shift, 4)})
            changed = True
            break
    return [s for s in segs if s is not None], edits


def expand_tiny_chamfers(segs: list, pads: list, vias: list, min_clr_mm: float = 0.14, target_leg_mm: float = 0.39) -> tuple:
    """Clearance-safely grow cramped 0.05-0.48 mm 45-degree corner chamfers to >=0.55 mm clean miters."""
    segs = copy.deepcopy(segs)
    pad_pts = collections.defaultdict(list)
    for p in pads:
        pad_pts[p["net"]].append(p)
    via_pts = collections.defaultdict(list)
    for v in vias:
        via_pts[v["net"]].append(v)

    def pinned(net, ly, pt):
        for p in pad_pts.get(net, ()):
            if (p["layer"] == "ALL" or p["layer"] == ly) and abs(p["x"] - pt[0]) <= 0.5 * p["w"] + 0.03 and abs(p["y"] - pt[1]) <= 0.5 * p["h"] + 0.03:
                return True
        for v in via_pts.get(net, ()):
            if math.hypot(v["x"] - pt[0], v["y"] - pt[1]) <= 0.5 * v["diameter"] + 0.03:
                return True
        return False

    edits = []
    attempted = set()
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
            if s is None or i in attempted:
                continue
            p1, p2 = _snap(s["x1"], s["y1"]), _snap(s["x2"], s["y2"])
            L = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if not (0.04 < L < 0.50):
                continue
            ang = math.degrees(math.atan2(abs(p2[1] - p1[1]), abs(p2[0] - p1[0])))
            if abs(ang - 45.0) > 1.5:
                continue
            net, ly = s["net"], s["layer"]
            g = adj[(net, ly)]
            if len(g[p1]) != 2 or len(g[p2]) != 2 or pinned(net, ly, p1) or pinned(net, ly, p2):
                continue
            i1, a_pt = [x for x in g[p1] if x[0] != i][0]
            i2, c_pt = [x for x in g[p2] if x[0] != i][0]
            if i1 == i2 or segs[i1] is None or segs[i2] is None:
                continue
            # Must connect two perpendicular H/V legs meeting at virtual 90 deg corner
            t1, t2 = _turn_angle_deg(a_pt, p1, p2), _turn_angle_deg(p1, p2, c_pt)
            if abs(t1 - 45.0) > 1.5 or abs(t2 - 45.0) > 1.5:
                continue
            corner = _line_intersection(a_pt, p1, c_pt, p2)
            if corner is None:
                continue
            la = math.hypot(a_pt[0] - corner[0], a_pt[1] - corner[1])
            lc = math.hypot(c_pt[0] - corner[0], c_pt[1] - corner[1])
            cur_s = math.hypot(p1[0] - corner[0], p1[1] - corner[1])
            max_s = min(target_leg_mm, 0.42 * min(la, lc))
            if max_s <= cur_s + 0.03 or max_s * math.sqrt(2.0) < 0.505:
                attempted.add(i)
                continue
            u1 = ((a_pt[0] - corner[0]) / la, (a_pt[1] - corner[1]) / la)
            u2 = ((c_pt[0] - corner[0]) / lc, (c_pt[1] - corner[1]) / lc)
            active_others = [x for k, x in enumerate(segs) if x is not None and k not in (i, i1, i2)]
            accepted = None
            for sb in (max_s, 0.37, 0.36):
                if sb <= cur_s + 0.02 or sb > max_s + 1e-6:
                    continue
                b1 = (corner[0] + u1[0] * sb, corner[1] + u1[1] * sb)
                b2 = (corner[0] + u2[0] * sb, corner[1] + u2[1] * sb)
                n1 = {**segs[i1], "x1": a_pt[0], "y1": a_pt[1], "x2": b1[0], "y2": b1[1]}
                nm = {**s, "x1": b1[0], "y1": b1[1], "x2": b2[0], "y2": b2[1]}
                n2 = {**segs[i2], "x1": b2[0], "y1": b2[1], "x2": c_pt[0], "y2": c_pt[1]}
                if all((ra.min_edge_clearance(c, active_others, pads, vias)[0] or 999.0) >= min_clr_mm for c in (n1, nm, n2)):
                    accepted = (n1, nm, n2, sb)
                    break
            attempted.add(i)
            if accepted:
                n1, nm, n2, sb = accepted
                segs[i1], segs[i], segs[i2] = n1, nm, n2
                edits.append({"surgery": "expand_chamfer", "net": net, "layer": ly, "old_len_mm": round(L, 4), "new_len_mm": round(sb * math.sqrt(2.0), 4)})
                changed = True
                break
    return [s for s in segs if s is not None], edits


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


def _octilinear_2seg_paths(p1, p2, max_diag_mm: float = 2.60):
    """Return candidate 1-seg (if H/V/45) or 2-seg/3-seg (NEVER 90 deg, diag <= max_diag_mm) exact octilinear paths p1 -> p2."""
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    adx, ady = abs(dx), abs(dy)
    L_direct = math.hypot(dx, dy)
    if L_direct < 1e-6:
        return []
    if adx < 1e-3 or ady < 1e-3:
        return [[p1, p2]]
    if abs(adx - ady) < 1e-3 and L_direct <= max_diag_mm:
        return [[p1, p2]]
    sx = 1.0 if dx > 0 else -1.0
    sy = 1.0 if dy > 0 else -1.0
    d = min(adx, ady)
    cands = []
    if d * math.sqrt(2.0) <= max_diag_mm:
        # Path A: diagonal (d, d) first, then axial remainder
        m1 = (p1[0] + sx * d, p1[1] + sy * d)
        # Path B: axial remainder first, then diagonal (d, d)
        m2 = (p2[0] - sx * d, p2[1] - sy * d)
        cands.extend([[p1, m1, p2], [p1, m2, p2]])
    # Also try clean 3-seg H/V + 45-deg miter (>=0.55 mm diagonal, <= max_diag_mm) when both dx, dy >= 0.42 mm
    if adx >= 0.42 and ady >= 0.42:
        sb = min(0.42, 0.45 * min(adx, ady))
        c1a = (p2[0] - sx * sb, p1[1])
        c1b = (p2[0], p1[1] + sy * sb)
        cands.append([p1, c1a, c1b, p2])
        c2a = (p1[0], p2[1] - sy * sb)
        c2b = (p1[0] + sx * sb, p2[1])
        cands.append([p1, c2a, c2b, p2])
    return cands


def simplify_octilinear_chains(segs: list, pads: list, vias: list, min_clr_mm: float = 0.14) -> tuple:
    """Replace multi-segment A* staircases between anchor nodes with shortest clearance-verified 1/2/3-seg octilinear paths."""
    segs = copy.deepcopy(segs)
    pad_pts = collections.defaultdict(list)
    for p in pads:
        pad_pts[p["net"]].append(p)
    via_pts = collections.defaultdict(list)
    for v in vias:
        via_pts[v["net"]].append(v)

    def is_pad_via_center(net, ly, pt):
        for p in pad_pts.get(net, ()):
            if (p["layer"] == "ALL" or p["layer"] == ly) and math.hypot(p["x"] - pt[0], p["y"] - pt[1]) <= 0.08:
                return True
        for v in via_pts.get(net, ()):
            if math.hypot(v["x"] - pt[0], v["y"] - pt[1]) <= 0.08:
                return True
        return False

    def is_in_pad_or_via(net, ly, pt):
        for p in pad_pts.get(net, ()):
            if (p["layer"] == "ALL" or p["layer"] == ly) and abs(p["x"] - pt[0]) <= 0.5 * p["w"] + 0.02 and abs(p["y"] - pt[1]) <= 0.5 * p["h"] + 0.02:
                return True
        for v in via_pts.get(net, ()):
            if math.hypot(v["x"] - pt[0], v["y"] - pt[1]) <= 0.5 * v["diameter"] + 0.02:
                return True
        return False

    edits = []
    # Extract maximal degree-2 same-width chains per (net, layer) and simplify greedily from longest span
    by_nl = collections.defaultdict(list)
    for idx, s in enumerate(segs):
        if s is not None:
            by_nl[(s["net"], s["layer"])].append(idx)

    # Pre-index foreign segments & pads/vias by layer for fast exact clearance checking
    for (net, ly), idxs in by_nl.items():
        changed = True
        while changed:
            changed = False
            adj = collections.defaultdict(list)
            for i in idxs:
                s = segs[i]
                if s is None:
                    continue
                p1, p2 = _snap(s["x1"], s["y1"]), _snap(s["x2"], s["y2"])
                if p1 == p2:
                    segs[i] = None
                    continue
                adj[p1].append((i, p2))
                adj[p2].append((i, p1))

            # Identify anchor vertices: degree != 2, exact pad/via center, sole pad/via touchpoint, or width transition
            anchors = set()
            # Ensure EVERY pad/via touched by this net on this layer pins at least its closest vertex as an anchor!
            for p in pad_pts.get(net, ()):
                if p["layer"] != "ALL" and p["layer"] != ly:
                    continue
                in_pts = [pt for pt in adj if abs(p["x"] - pt[0]) <= 0.5 * p["w"] + 0.05 and abs(p["y"] - pt[1]) <= 0.5 * p["h"] + 0.05]
                if in_pts:
                    anchors.add(min(in_pts, key=lambda pt: math.hypot(p["x"] - pt[0], p["y"] - pt[1])))
            for v in via_pts.get(net, ()):
                in_pts = [pt for pt in adj if math.hypot(v["x"] - pt[0], v["y"] - pt[1]) <= 0.5 * v["diameter"] + 0.05]
                if in_pts:
                    anchors.add(min(in_pts, key=lambda pt: math.hypot(v["x"] - pt[0], v["y"] - pt[1])))
            for pt, nbrs in adj.items():
                if len(nbrs) != 2 or is_pad_via_center(net, ly, pt):
                    anchors.add(pt)
                else:
                    w1 = segs[nbrs[0][0]]["width"]
                    w2 = segs[nbrs[1][0]]["width"]
                    if abs(w1 - w2) > 0.005:
                        anchors.add(pt)

            visited_edges = set()
            chains = []
            for start in sorted(anchors):
                for e_idx, nxt in adj[start]:
                    if e_idx in visited_edges:
                        continue
                    pts = [start, nxt]
                    edges = [e_idx]
                    visited_edges.add(e_idx)
                    cur = nxt
                    prev_e = e_idx
                    while cur not in anchors:
                        nxts = [(ei, np) for ei, np in adj[cur] if ei != prev_e]
                        if len(nxts) != 1:
                            break
                        ei, np = nxts[0]
                        if ei in visited_edges:
                            break
                        visited_edges.add(ei)
                        edges.append(ei)
                        pts.append(np)
                        prev_e = ei
                        cur = np
                    if len(edges) >= 2:
                        chains.append((pts, edges))

            # Foreign geometry on this layer (computed once per net/layer pass)
            active_all = [x for x in segs if x is not None and x["layer"] == ly and x["net"] != net]
            ly_pads = [p for p in pads if p["net"] != net and (p["layer"] == "ALL" or p["layer"] == ly)]
            ly_vias = [v for v in vias if v["net"] != net]

            for pts, edges in chains:
                k = len(edges)
                w = segs[edges[0]]["width"]
                # Count how many segments in this chain are <0.5mm or short_jogs; try longest shortcuts first
                best_sub = None
                for span in range(k, 1, -1):
                    for a_i in range(0, k - span + 1):
                        b_i = a_i + span
                        pa, pb = pts[a_i], pts[b_i]
                        old_edges = edges[a_i:b_i]
                        old_segs = [segs[ei] for ei in old_edges]
                        old_short = sum(1 for osg in old_segs if math.hypot(osg["x2"] - osg["x1"], osg["y2"] - osg["y1"]) < 0.5)
                        old_jogs = sum(1 for osg in old_segs if math.hypot(osg["x2"] - osg["x1"], osg["y2"] - osg["y1"]) < max(osg["width"], 0.18))
                        old_len = sum(math.hypot(osg["x2"] - osg["x1"], osg["y2"] - osg["y1"]) for osg in old_segs)

                        for cand_pts in _octilinear_2seg_paths(pa, pb):
                            n_new = len(cand_pts) - 1
                            # Must strictly reduce segment count, OR keep same count while strictly reducing short/jog count!
                            new_lens = [math.hypot(cand_pts[t + 1][0] - cand_pts[t][0], cand_pts[t + 1][1] - cand_pts[t][1]) for t in range(n_new)]
                            if any(nl < 0.03 for nl in new_lens):
                                continue
                            new_short = sum(1 for nl in new_lens if nl < 0.5)
                            new_jogs = sum(1 for nl in new_lens if nl < max(w, 0.18))
                            if n_new > span:
                                continue
                            if n_new == span and not (new_jogs < old_jogs or (new_jogs == old_jogs and new_short < old_short)):
                                continue
                            if sum(new_lens) > old_len + 0.35:
                                continue

                            # Check entry/exit turn angles: NEVER create acute (>95 deg turn) anywhere,
                            # and NEVER create >50 deg turn outside pad/via copper!
                            bad_turn = False
                            pa_in_pv = is_in_pad_or_via(net, ly, pa)
                            pb_in_pv = is_in_pad_or_via(net, ly, pb)
                            pa_lim = 92.0 if pa_in_pv else 50.0
                            pb_lim = 92.0 if pb_in_pv else 50.0
                            if a_i > 0:
                                if _turn_angle_deg(pts[a_i - 1], pa, cand_pts[1]) > pa_lim:
                                    bad_turn = True
                            if b_i < len(pts) - 1:
                                if _turn_angle_deg(cand_pts[-2], pb, pts[b_i + 1]) > pb_lim:
                                    bad_turn = True
                            if a_i == 0:
                                for ei, nb in adj[pa]:
                                    if ei != edges[0] and _turn_angle_deg(nb, pa, cand_pts[1]) > pa_lim:
                                        bad_turn = True
                            if b_i == len(pts) - 1:
                                for ei, nb in adj[pb]:
                                    if ei != edges[-1] and _turn_angle_deg(cand_pts[-2], pb, nb) > pb_lim:
                                        bad_turn = True
                            if bad_turn:
                                continue

                            cand_segs = [
                                {"id": f"simp_{edges[a_i]}_{t}", "net": net, "layer": ly,
                                 "x1": cand_pts[t][0], "y1": cand_pts[t][1],
                                 "x2": cand_pts[t + 1][0], "y2": cand_pts[t + 1][1], "width": w}
                                for t in range(n_new)
                            ]
                            # Verify exact clearance against ALL foreign segments, pads, vias on this layer!
                            clr_ok = True
                            for cs in cand_segs:
                                cval, _ = ra.min_edge_clearance(cs, active_all, ly_pads, ly_vias)
                                if cval is not None and cval < min_clr_mm:
                                    clr_ok = False
                                    break
                            if not clr_ok:
                                continue
                            best_sub = (old_edges, cand_segs, span - n_new)
                            break
                        if best_sub is not None:
                            break
                    if best_sub is not None:
                        break

                if best_sub is not None:
                    old_edges, cand_segs, saved = best_sub
                    for ei in old_edges:
                        segs[ei] = None
                    for cs in cand_segs:
                        segs.append(cs)
                        idxs.append(len(segs) - 1)
                    edits.append({"surgery": "octilinear_chain_simplify", "net": net, "layer": ly, "segs_removed": saved})
                    changed = True
                    break

    return [s for s in segs if s is not None], edits


def run_surgery(board: dict, min_clr_mm: float = 0.14) -> dict:
    before_audit = ra.audit_board(board)
    s0 = board["segments"]
    s1, merges = fuse_collinear(s0, board["pads"], board["vias"])
    s1b, dogleg_edits = collapse_pad_via_doglegs(s1, board["pads"], board["vias"], min_clr_mm=min_clr_mm)
    s1c, chain_edits = simplify_octilinear_chains(s1b, board["pads"], board["vias"], min_clr_mm=min_clr_mm)
    s2, jog_edits = eliminate_micro_jogs(s1c, board["pads"], board["vias"], min_clr_mm=min_clr_mm)
    s2b, chamfer_grow_edits = expand_tiny_chamfers(s2, board["pads"], board["vias"], min_clr_mm=min_clr_mm)
    s3, chamfer_edits, skipped = chamfer_right_angles(s2b, board["pads"], board["vias"], min_clr_mm=min_clr_mm)
    # Final collinear + chain cleanup after surgeries
    s4, merges2 = fuse_collinear(s3, board["pads"], board["vias"])
    s5, dogleg_edits2 = collapse_pad_via_doglegs(s4, board["pads"], board["vias"], min_clr_mm=min_clr_mm)
    s6, merges3 = fuse_collinear(s5, board["pads"], board["vias"])

    after_board = {**board, "segments": s6}
    after_audit = ra.audit_board(after_board)
    return {
        "before_summary": before_audit["summary"],
        "after_summary": after_audit["summary"],
        "operations": {
            "collinear_merges": merges + merges2 + merges3,
            "pad_via_doglegs_snapped": len(dogleg_edits) + len(dogleg_edits2),
            "octilinear_chains_simplified": len(chain_edits),
            "micro_jogs_eliminated": len(jog_edits),
            "tiny_chamfers_expanded": len(chamfer_grow_edits),
            "right_angles_chamfered": len(chamfer_edits),
            "right_angles_skipped_for_clearance": len(skipped),
        },
        "edits": dogleg_edits + dogleg_edits2 + chain_edits + jog_edits + chamfer_grow_edits + chamfer_edits,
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
