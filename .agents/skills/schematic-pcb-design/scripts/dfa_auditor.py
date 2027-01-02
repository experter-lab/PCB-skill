#!/usr/bin/env python3
"""
Coordinate-exact Cross-EDA (KiCad .kicad_pcb + EasyEDA Pro .epro2/.epru) Mass-Production DFA & MLCC Flex-Crack Stress Auditor
(zero third-party dependencies).

Audits:
  1. MLCC Flex-Crack Risk (Murata / TDK / IPC-7351B):
     - Extracts true physical long-axis orientation from each MLCC's actual Pad-1 -> Pad-2 vector
       (100% immune to library 0/90 deg footprint conventions).
     - Measures exact distance & angle to nearest board outline segment (V-Cut / depanel bend line).
     - Flags large MLCCs (>= 0805) perpendicular to nearby board edges (< 3.0 mm) or too close
       to board/V-Cut edges (< 1.5 mm for 0603, < 2.0 mm for >= 0805).
     - Flags MLCCs (>= 0603) inside mounting-hole screw-torque bending zones (<= 4.5 mm from M3 center).
  2. Panelization & Assembly DFT Hygiene:
     - Counts global fiducials (recommended >= 3 per SMT side) and test points (TP*).
     - Checks component silkscreen readability (0/90 deg vs inverted 180/270 deg).

Exit codes:
  0: Zero P0 findings
  1: One or more P0 findings (e.g. large >=0805 MLCC < 1.2 mm from board edge or < 3.5 mm from M3 screw center)
  2: Invalid input path
"""
import argparse
import collections
import hashlib
import json
import math
import os
import re
import sys
import zipfile

AUDITOR_VERSION = "4.4.0"
MIL_TO_MM = 0.0254

EIA_RANK = {
    "0201": 1, "0402": 2, "0603": 3, "0805": 4,
    "1206": 5, "1210": 6, "1812": 7, "2220": 8,
}
NON_MLCC_HINTS = (
    "CP_", "RADIAL", "ELEC", "TANTAL", "ALU", "FILM", "AXIAL", "DISC", "TH_", "THT",
    "SUPERCAP", "TRIM", "POLYMER",
)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_block(src: str, start_idx: int) -> tuple:
    depth = 0
    in_str = False
    esc = False
    n = len(src)
    for j in range(start_idx, n):
        c = src[j]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return src[start_idx:j + 1], j + 1
    return src[start_idx:], n


def _point_to_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _acute_angle_diff_deg(a1: float, a2: float) -> float:
    """Return smallest angle in [0, 90] between two undirected line directions (degrees)."""
    d = abs((a1 - a2) % 180.0)
    return min(d, 180.0 - d)


def _detect_eia_size(fp_name: str, val: str, pad_span_mm: float | None) -> str | None:
    u = f"{fp_name} {val}".upper()
    for code in ("2220", "1812", "1210", "1206", "0805", "0603", "0402", "0201"):
        if re.search(rf'(?:^|[^0-9]){code}(?:$|[^0-9])', u):
            return code
    # Fallback from physical center-to-center pad span
    if pad_span_mm is not None:
        if pad_span_mm >= 4.2:
            return "1812"
        if pad_span_mm >= 2.6:
            return "1206"
        if pad_span_mm >= 1.7:
            return "0805"
        if pad_span_mm >= 1.25:
            return "0603"
        if pad_span_mm >= 0.75:
            return "0402"
        return "0201"
    return None


def _parse_edge_cuts(txt: str) -> list:
    """Return list of edge segments (x1, y1, x2, y2, angle_deg) from Edge.Cuts."""
    segs = []
    # gr_line / gr_rect / gr_arc on Edge.Cuts
    for m in re.finditer(r'\(gr_(?:line|rect|arc)\s+', txt):
        blk, _ = _extract_block(txt, m.start())
        if not re.search(r'\(layer\s+"?Edge\.Cuts"?\)', blk):
            continue
        if blk.startswith("(gr_rect"):
            ms = re.search(r'\(start\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            me = re.search(r'\(end\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            if ms and me:
                x1, y1 = float(ms.group(1)), float(ms.group(2))
                x2, y2 = float(me.group(1)), float(me.group(2))
                for a, b in [((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))]:
                    if math.hypot(b[0] - a[0], b[1] - a[1]) > 0.05:
                        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180.0
                        segs.append((a[0], a[1], b[0], b[1], ang))
        elif blk.startswith("(gr_line"):
            ms = re.search(r'\(start\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            me = re.search(r'\(end\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            if ms and me:
                x1, y1 = float(ms.group(1)), float(ms.group(2))
                x2, y2 = float(me.group(1)), float(me.group(2))
                if math.hypot(x2 - x1, y2 - y1) > 0.05:
                    ang = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180.0
                    segs.append((x1, y1, x2, y2, ang))
        elif blk.startswith("(gr_arc"):
            ms = re.search(r'\(start\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            mm = re.search(r'\(mid\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            me = re.search(r'\(end\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            if ms and mm and me:
                p1 = (float(ms.group(1)), float(ms.group(2)))
                pm = (float(mm.group(1)), float(mm.group(2)))
                p2 = (float(me.group(1)), float(me.group(2)))
                for a, b in [(p1, pm), (pm, p2)]:
                    if math.hypot(b[0] - a[0], b[1] - a[1]) > 0.05:
                        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180.0
                        segs.append((a[0], a[1], b[0], b[1], ang))
    return segs


def _parse_easyeda_epru_dfa(pcb_path: str) -> tuple:
    """Extract (edges, mlccs, mounting_holes, fiducials, test_points, total_fps, inverted_silk) from EasyEDA Pro .epro2/.epru."""
    if zipfile.is_zipfile(pcb_path):
        with zipfile.ZipFile(pcb_path, "r") as zf:
            cands = [n for n in zf.namelist() if n.lower().endswith(".epru")]
            if not cands:
                raise ValueError(f"Archive contains no .epru file: {pcb_path}")
            cands.sort(key=lambda n: zf.getinfo(n).file_size, reverse=True)
            raw_lines = zf.read(cands[0]).decode("utf-8", errors="ignore").splitlines()
    else:
        with open(pcb_path, encoding="utf-8", errors="ignore") as fh:
            raw_lines = fh.read().splitlines()

    docs = []
    cur_doc = None
    for line in raw_lines:
        if "||" not in line:
            continue
        h_str, rest = line.split("||", 1)
        b_str = rest[:-1] if rest.endswith("|") else rest
        try:
            hdr = json.loads(h_str)
            body = json.loads(b_str) if b_str else {}
        except Exception:
            continue
        if hdr.get("type") == "DOCHEAD":
            cur_doc = {"head": body, "records": []}
            docs.append(cur_doc)
        elif cur_doc is not None:
            cur_doc["records"].append((hdr, body))

    pcb_docs = [d for d in docs if d["head"].get("docType") == "PCB"]
    if not pcb_docs:
        raise ValueError(f"No PCB document inside {pcb_path}")
    pcb = pcb_docs[0]
    fp_map = {
        str(d["head"].get("uuid", "")): d
        for d in docs
        if d["head"].get("docType") == "FOOTPRINT" and d["head"].get("uuid")
    }
    fp_titles = {}
    for uid, d in fp_map.items():
        for fh, fb in d["records"]:
            if fh.get("type") == "META" and fb.get("title"):
                fp_titles[uid] = str(fb.get("title"))
                break

    comp_attr_map = {}
    designator_rot = {}
    edges = []
    for hdr, body in pcb["records"]:
        rt = hdr.get("type")
        if rt == "ATTR":
            pid, key = body.get("parentId"), body.get("key")
            if pid and key:
                comp_attr_map.setdefault(str(pid), {})[str(key)] = str(body.get("value", "") or "")
                if key == "Designator" and body.get("valueVisible", True):
                    designator_rot[str(pid)] = float(body.get("angle", 0.0)) % 360.0
        elif rt == "POLY" and int(body.get("layerId", 0)) == 11:
            toks = body.get("path", [])
            if isinstance(toks, list) and toks:
                toks = toks[0] if isinstance(toks[0], list) else toks
                pts = []
                if len(toks) >= 5 and toks[0] == "R" and all(isinstance(v, (int, float)) for v in toks[1:5]):
                    x0, y0 = float(toks[1]) * MIL_TO_MM, float(toks[2]) * MIL_TO_MM
                    w, h = float(toks[3]) * MIL_TO_MM, float(toks[4]) * MIL_TO_MM
                    rot = float(toks[5]) if len(toks) >= 6 and isinstance(toks[5], (int, float)) else 0.0
                    rad = math.radians(rot)
                    ca, sa = math.cos(rad), math.sin(rad)
                    for lx, ly in ((0.0, 0.0), (w, 0.0), (w, -h), (0.0, -h)):
                        pts.append((x0 + lx * ca - ly * sa, y0 + lx * sa + ly * ca))
                else:
                    i = 0
                    while i < len(toks):
                        t = toks[i]
                        if isinstance(t, (int, float)) and i + 1 < len(toks) and isinstance(toks[i + 1], (int, float)):
                            pts.append((float(t) * MIL_TO_MM, float(toks[i + 1]) * MIL_TO_MM))
                            i += 2
                        elif t == "ARC" and i + 3 < len(toks):
                            if isinstance(toks[i + 2], (int, float)) and isinstance(toks[i + 3], (int, float)):
                                pts.append((float(toks[i + 2]) * MIL_TO_MM, float(toks[i + 3]) * MIL_TO_MM))
                            i += 4
                        else:
                            i += 1
                if len(pts) >= 3:
                    for idx in range(len(pts)):
                        a, b = pts[idx], pts[(idx + 1) % len(pts)]
                        if math.hypot(b[0] - a[0], b[1] - a[1]) > 0.05:
                            ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180.0
                            edges.append((a[0], a[1], b[0], b[1], ang))
        elif rt == "LINE" and int(body.get("layerId", 0)) == 11:
            x1, y1 = float(body.get("startX", 0.0)) * MIL_TO_MM, float(body.get("startY", 0.0)) * MIL_TO_MM
            x2, y2 = float(body.get("endX", 0.0)) * MIL_TO_MM, float(body.get("endY", 0.0)) * MIL_TO_MM
            if math.hypot(x2 - x1, y2 - y1) > 0.05:
                ang = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180.0
                edges.append((x1, y1, x2, y2, ang))

    mlccs = []
    mounting_holes = []
    fiducials = 0
    test_points = 0
    total_fps = 0
    inverted_silk = 0

    for hdr, body in pcb["records"]:
        rt = hdr.get("type")
        if rt == "HOLE":
            d = float(body.get("diameter", 0.0)) * MIL_TO_MM
            if d >= 2.0:
                mounting_holes.append({
                    "ref": f"HOLE_{hdr.get('id', '')}",
                    "x": float(body.get("centerX", 0.0)) * MIL_TO_MM,
                    "y": float(body.get("centerY", 0.0)) * MIL_TO_MM,
                    "drill_mm": round(d, 2),
                })
            continue
        if rt == "PAD":
            pnum = str(body.get("num", "") or "").strip()
            pnum_u = pnum.upper()
            hole = body.get("hole") if isinstance(body.get("hole"), dict) else {}
            d = max(float(hole.get("width", 0.0)), float(hole.get("height", 0.0))) * MIL_TO_MM
            px = float(body.get("centerX", 0.0)) * MIL_TO_MM
            py = float(body.get("centerY", 0.0)) * MIL_TO_MM
            if d >= 2.0 or re.match(r'^(?:MH|MK)\d+', pnum_u):
                mounting_holes.append({"ref": pnum or f"PAD_{hdr.get('id', '')}", "x": px, "y": py, "drill_mm": round(d or 3.2, 2)})
            elif re.match(r'^FID\d*', pnum_u) or "FIDUCIAL" in pnum_u or "MARK" in pnum_u:
                fiducials += 1
            elif re.match(r'^TP\d+', pnum_u):
                test_points += 1
            continue
        if rt != "COMPONENT":
            continue
        cid = str(hdr.get("id", ""))
        attrs = body.get("attrs", {}) if isinstance(body.get("attrs"), dict) else {}
        extra = comp_attr_map.get(cid, {})
        ref = str(extra.get("Designator") or attrs.get("Designator", "") or "").strip()
        val = str(extra.get("Name") or attrs.get("Name") or extra.get("Value") or attrs.get("Value") or extra.get("Manufacturer Part") or attrs.get("Manufacturer Part") or "").strip()
        if not val:
            dn = extra.get("DeviceName") or attrs.get("DeviceName") or ""
            if isinstance(dn, dict):
                val = str(dn.get("name", "") or "").strip()
            elif isinstance(dn, str) and dn.strip().startswith("{"):
                try:
                    val = str((json.loads(dn) or {}).get("name", "") or "").strip()
                except Exception:
                    val = ""
            elif isinstance(dn, str):
                val = dn.strip()
        fp_uuid = str(extra.get("Footprint") or attrs.get("Footprint", "") or "")
        fp_name = fp_titles.get(fp_uuid, fp_uuid)
        fx = float(body.get("x", 0.0)) * MIL_TO_MM
        fy = float(body.get("y", 0.0)) * MIL_TO_MM
        frot = float(body.get("angle", 0.0))
        clayer = int(body.get("layerId") or 1)
        flyr = "Top Layer" if clayer == 1 else "Bottom Layer"
        total_fps += 1

        if cid in designator_rot:
            ang = designator_rot[cid]
            if any(abs(ang - bad) < 5.0 for bad in (180.0, 270.0)):
                inverted_silk += 1

        ref_u = ref.upper()
        fp_u = fp_name.upper()
        if "FIDUCIAL" in fp_u or "MARK" in fp_u or re.match(r'^FID\d*', ref_u):
            fiducials += 1
        if "TESTPOINT" in fp_u or "TEST_POINT" in fp_u or "TEST-POINT" in fp_u or re.match(r'^TP\d+', ref_u):
            test_points += 1

        smd_pads = []
        hole_drills = []
        fp_doc = fp_map.get(fp_uuid)
        if fp_doc:
            rad = math.radians(frot)
            ca, sa = math.cos(rad), math.sin(rad)
            for fh, fb in fp_doc["records"]:
                ft = fh.get("type")
                if ft == "PAD":
                    px_mil, py_mil = float(fb.get("centerX", 0.0)), float(fb.get("centerY", 0.0))
                    if clayer == 2:
                        py_mil = -py_mil
                    rx, ry = px_mil * ca - py_mil * sa, px_mil * sa + py_mil * ca
                    wx, wy = fx + rx * MIL_TO_MM, fy + ry * MIL_TO_MM
                    hole = fb.get("hole") if isinstance(fb.get("hole"), dict) else {}
                    hmax = max(float(hole.get("width", 0.0)), float(hole.get("height", 0.0))) * MIL_TO_MM
                    if hmax > 0:
                        if hmax >= 2.0:
                            hole_drills.append((wx, wy, hmax))
                    else:
                        smd_pads.append((wx, wy))
                elif ft == "HOLE":
                    px_mil, py_mil = float(fb.get("centerX", 0.0)), float(fb.get("centerY", 0.0))
                    if clayer == 2:
                        py_mil = -py_mil
                    rx, ry = px_mil * ca - py_mil * sa, px_mil * sa + py_mil * ca
                    wx, wy = fx + rx * MIL_TO_MM, fy + ry * MIL_TO_MM
                    d = float(fb.get("diameter", 0.0)) * MIL_TO_MM
                    if d >= 2.0:
                        hole_drills.append((wx, wy, d))

        if "MOUNTINGHOLE" in fp_u or "M3" in fp_u or re.match(r'^(?:MH|MK)\d+', ref_u):
            best_d = max((h[2] for h in hole_drills), default=3.2)
            mounting_holes.append({"ref": ref or fp_name, "x": fx, "y": fy, "drill_mm": round(best_d, 2)})
        elif len(hole_drills) == 1 and len(smd_pads) == 0 and hole_drills[0][2] >= 2.1:
            mounting_holes.append({"ref": ref or fp_name, "x": hole_drills[0][0], "y": hole_drills[0][1], "drill_mm": round(hole_drills[0][2], 2)})

        is_cap = bool(re.match(r'^C\d+', ref_u)) and len(smd_pads) == 2
        if is_cap and not any(k in fp_u or k in val.upper() for k in NON_MLCC_HINTS):
            p1, p2 = smd_pads[0], smd_pads[1]
            span = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            body_angle = math.degrees(math.atan2(p2[1] - p1[1], p2[0] - p1[0])) % 180.0
            eia = _detect_eia_size(fp_name, val, span)
            mlccs.append({
                "ref": ref, "value": val, "layer": flyr, "eia": eia or "unknown",
                "rank": EIA_RANK.get(eia or "", 0),
                "x": round(fx, 3), "y": round(fy, 3),
                "body_angle_deg": round(body_angle, 1),
                "pad_span_mm": round(span, 2),
            })

    return edges, mlccs, mounting_holes, fiducials, test_points, total_fps, inverted_silk


def audit_dfa(pcb_path: str) -> dict:
    if not os.path.isfile(pcb_path):
        raise FileNotFoundError(f"PCB file not found: {pcb_path}")
    low = pcb_path.lower()
    if low.endswith((".epro2", ".epru", ".zip")):
        edges, mlccs, mounting_holes, fiducials, test_points, total_fps, inverted_silk = _parse_easyeda_epru_dfa(pcb_path)
    else:
        with open(pcb_path, encoding="utf-8", errors="ignore") as fh:
            txt = fh.read()
        edges = _parse_edge_cuts(txt)

        mlccs = []
        mounting_holes = []
        fiducials = 0
        test_points = 0
        total_fps = 0
        inverted_silk = 0

        for m in re.finditer(r'\((?:footprint|module)\s+"?([^"\s\)]+)"?', txt):
            blk, _ = _extract_block(txt, m.start())
            fp_name = m.group(1)
            m_at = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)', blk)
            if not m_at:
                continue
            fx, fy = float(m_at.group(1)), float(m_at.group(2))
            frot = float(m_at.group(3) or 0.0)
            m_ly = re.search(r'\(layer\s+"?([^"\s\)]+)"?\)', blk)
            flyr = m_ly.group(1) if m_ly else "F.Cu"
            m_ref = re.search(r'\((?:fp_text\s+reference|property\s+"Reference")\s+"?([^"\s\)]+)"?', blk)
            m_val = re.search(r'\((?:fp_text\s+value|property\s+"Value")\s+"([^"]*)"', blk)
            ref = m_ref.group(1).strip() if m_ref else ""
            val = m_val.group(1).strip() if m_val else ""
            total_fps += 1

            # Silkscreen readability check (0/90 deg rule on visible reference text)
            m_ref_blk = re.search(r'\((?:fp_text\s+reference|property\s+"Reference")\s+', blk)
            if m_ref_blk:
                rblk, _ = _extract_block(blk, m_ref_blk.start())
                if "(hide" not in rblk and "hide" not in rblk.split("\n")[0]:
                    mr_at = re.search(r'\(at\s+[-\d.]+\s+[-\d.]+\s+([-\d.]+)\)', rblk)
                    if mr_at:
                        ang = float(mr_at.group(1)) % 360.0
                        if any(abs(ang - bad) < 5.0 for bad in (180.0, 270.0)):
                            inverted_silk += 1

            ref_u = ref.upper()
            fp_u = fp_name.upper()
            if "FIDUCIAL" in fp_u or re.match(r'^FID\d*', ref_u):
                fiducials += 1
            if "TESTPOINT" in fp_u or "TEST_POINT" in fp_u or re.match(r'^TP\d+', ref_u):
                test_points += 1

            # Extract pads inside footprint
            smd_pads = []
            hole_drills = []
            for pm in re.finditer(r'\(pad\s+"?([^"\s\)]*)"?\s+(?:locked\s+)?(smd|thru_hole|np_thru_hole)', blk):
                pblk, _ = _extract_block(blk, pm.start())
                ptype = pm.group(2)
                pat = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)', pblk)
                if not pat:
                    continue
                lx, ly = float(pat.group(1)), float(pat.group(2))
                rad = math.radians(-frot)
                wx = fx + lx * math.cos(rad) - ly * math.sin(rad)
                wy = fy + lx * math.sin(rad) + ly * math.cos(rad)
                if ptype == "smd":
                    smd_pads.append((wx, wy))
                else:
                    md = re.search(r'\(drill\s+(?:oval\s+)?([-\d.]+)', pblk)
                    drill = float(md.group(1)) if md else 0.0
                    if drill >= 2.0:
                        hole_drills.append((wx, wy, drill))

            # Mounting hole detection
            if "MOUNTINGHOLE" in fp_u or re.match(r'^(?:H|MH|MK)\d+', ref_u):
                best_d = max((h[2] for h in hole_drills), default=3.2)
                mounting_holes.append({"ref": ref or fp_name, "x": fx, "y": fy, "drill_mm": best_d})
            elif len(hole_drills) == 1 and len(smd_pads) == 0 and hole_drills[0][2] >= 2.1:
                mounting_holes.append({"ref": ref or fp_name, "x": hole_drills[0][0], "y": hole_drills[0][1], "drill_mm": hole_drills[0][2]})

            # SMD MLCC capacitor detection
            is_cap = bool(re.match(r'^C\d+', ref_u)) and len(smd_pads) == 2
            if is_cap and not any(k in fp_u or k in val.upper() for k in NON_MLCC_HINTS):
                p1, p2 = smd_pads[0], smd_pads[1]
                span = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                body_angle = math.degrees(math.atan2(p2[1] - p1[1], p2[0] - p1[0])) % 180.0
                eia = _detect_eia_size(fp_name, val, span)
                mlccs.append({
                    "ref": ref, "value": val, "layer": flyr, "eia": eia or "unknown",
                    "rank": EIA_RANK.get(eia or "", 0),
                    "x": round(fx, 3), "y": round(fy, 3),
                    "body_angle_deg": round(body_angle, 1),
                    "pad_span_mm": round(span, 2),
                })

    # Evaluate MLCC flex-crack stress risks against Edge.Cuts and Mounting Holes
    edge_p0 = []
    edge_p1 = []
    edge_perp_warn = []
    screw_p0 = []
    screw_p1 = []

    large_mlccs = [c for c in mlccs if c["rank"] >= 3]  # >= 0603
    brittle_mlccs = [c for c in mlccs if c["rank"] >= 4]  # >= 0805

    for c in large_mlccs:
        # 1. Nearest Edge.Cuts distance & angle
        if edges:
            best_d = 1e9
            best_ang = 0.0
            for x1, y1, x2, y2, eang in edges:
                d = _point_to_seg_dist(c["x"], c["y"], x1, y1, x2, y2)
                if d < best_d:
                    best_d = d
                    best_ang = eang
            adiff = _acute_angle_diff_deg(c["body_angle_deg"], best_ang)
            c["edge_dist_mm"] = round(best_d, 2)
            c["edge_angle_diff_deg"] = round(adiff, 1)
            is_perp = adiff >= 60.0
            if c["rank"] >= 4 and best_d < 1.2:
                edge_p0.append({**c, "reason": f"{c['eia']} MLCC only {best_d:.2f} mm from board edge (<1.2 mm P0 fracture zone)"})
            elif c["rank"] >= 4 and best_d < 3.0 and is_perp:
                edge_p1.append({**c, "reason": f"{c['eia']} MLCC PERPENDICULAR ({adiff:.0f} deg) to board edge at {best_d:.2f} mm (<3.0 mm V-Cut flex zone)"})
            elif c["rank"] >= 4 and best_d < 2.0:
                edge_p1.append({**c, "reason": f"{c['eia']} MLCC within {best_d:.2f} mm of board edge (<2.0 mm V-Cut keepout)"})
            elif c["rank"] == 3 and best_d < 1.5 and is_perp:
                edge_perp_warn.append({**c, "reason": f"0603 MLCC perpendicular ({adiff:.0f} deg) at {best_d:.2f} mm from edge"})
        else:
            c["edge_dist_mm"] = None
            c["edge_angle_diff_deg"] = None

        # 2. Nearest Mounting Hole distance (screw-boss torque stress zone)
        if mounting_holes:
            best_mh = min(mounting_holes, key=lambda h: math.hypot(c["x"] - h["x"], c["y"] - h["y"]))
            dm = math.hypot(c["x"] - best_mh["x"], c["y"] - best_mh["y"])
            # ISO 7089 washer radius ~= drill * 1.1; Murata recommends keeping large MLCCs outside washer + 1.5-2.0 mm
            p0_lim = best_mh["drill_mm"] * 0.5 + 1.8  # ~3.4 mm for M3
            p1_lim = best_mh["drill_mm"] * 0.5 + 3.0  # ~4.6 mm for M3
            c["screw_dist_mm"] = round(dm, 2)
            c["nearest_hole"] = best_mh["ref"]
            if c["rank"] >= 4 and dm < p0_lim:
                screw_p0.append({**c, "reason": f"{c['eia']} MLCC {dm:.2f} mm from {best_mh['ref']} (drill {best_mh['drill_mm']:.1f} mm) — inside screw-torque crack zone"})
            elif c["rank"] >= 3 and dm < p1_lim:
                screw_p1.append({**c, "reason": f"{c['eia']} MLCC {dm:.2f} mm from {best_mh['ref']} (<{p1_lim:.1f} mm Murata screw flex keepout)"})

    findings = []
    if edge_p0:
        findings.append({"severity": "P0", "rule_id": "DFA-MLCC-001", "message": f"{len(edge_p0)} large (>=0805) MLCC(s) < 1.2 mm from board/V-Cut edge: {[x['ref'] for x in edge_p0[:6]]}"})
    if screw_p0:
        findings.append({"severity": "P0", "rule_id": "DFA-MLCC-001", "message": f"{len(screw_p0)} large (>=0805) MLCC(s) inside screw-washer torque fracture zone: {[x['ref'] for x in screw_p0[:6]]}"})
    if edge_p1:
        findings.append({"severity": "P1", "rule_id": "DFA-MLCC-001", "message": f"{len(edge_p1)} large (>=0805) MLCC(s) perpendicular or <2.0 mm in V-Cut flex zone: {[(x['ref'], x['eia'], x['edge_dist_mm']) for x in edge_p1[:6]]}"})
    if screw_p1:
        findings.append({"severity": "P1", "rule_id": "DFA-MLCC-001", "message": f"{len(screw_p1)} >=0603 MLCC(s) inside Murata screw flex keepout (<4.6 mm from M3): {[(x['ref'], x['eia'], x['screw_dist_mm']) for x in screw_p1[:6]]}"})
    if edge_perp_warn:
        findings.append({"severity": "P2", "rule_id": "DFA-MLCC-001", "message": f"{len(edge_perp_warn)} 0603 MLCC(s) perpendicular at <1.5 mm from board edge"})
    if total_fps >= 30 and fiducials < 3:
        findings.append({"severity": "P2", "rule_id": "DFA-PANEL-001", "message": f"Only {fiducials} board-level fiducial(s) found (SMT line requires >= 3 asymmetric fiducials on panel rails or PCB)"})
    if total_fps >= 30 and test_points == 0:
        findings.append({"severity": "P2", "rule_id": "DFA-ICT-001", "message": "Zero explicit TestPoint (TP*) footprints found for bring-up / ICT / flying-probe testing"})

    p0_cnt = sum(1 for f in findings if f["severity"] == "P0")
    p1_cnt = sum(1 for f in findings if f["severity"] == "P1")

    return {
        "auditor_version": AUDITOR_VERSION,
        "source_path": os.path.abspath(pcb_path),
        "sha256": sha256_file(pcb_path),
        "summary": {
            "footprints": total_fps,
            "edge_cut_segments": len(edges),
            "mounting_holes": len(mounting_holes),
            "mlcc_total": len(mlccs),
            "mlcc_ge_0603": len(large_mlccs),
            "mlcc_ge_0805": len(brittle_mlccs),
            "mlcc_edge_p0": len(edge_p0),
            "mlcc_edge_p1": len(edge_p1),
            "mlcc_screw_p0": len(screw_p0),
            "mlcc_screw_p1": len(screw_p1),
            "fiducials": fiducials,
            "test_points": test_points,
            "inverted_silk_refs": inverted_silk,
            "p0_count": p0_cnt,
            "p1_count": p1_cnt,
        },
        "findings": findings,
        "flagged_mlccs": {
            "edge_p0": edge_p0,
            "edge_p1": edge_p1,
            "screw_p0": screw_p0,
            "screw_p1": screw_p1,
        },
    }


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Cross-EDA (KiCad + EasyEDA Pro) Mass-Production DFA & MLCC Flex-Crack Auditor")
    ap.add_argument("path", help="Path to .kicad_pcb, .epro2, or .epru file")
    ap.add_argument("--json", action="store_true", help="Output full JSON report")
    args = ap.parse_args(argv)

    try:
        rep = audit_dfa(args.path)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        s = rep["summary"]
        print(
            f"[DFA-AUDIT] {os.path.basename(rep['source_path'])} | FPs={s['footprints']} Edges={s['edge_cut_segments']} MHs={s['mounting_holes']} | "
            f"MLCC={s['mlcc_total']} (>=0805:{s['mlcc_ge_0805']}) | EdgeP0/P1={s['mlcc_edge_p0']}/{s['mlcc_edge_p1']} "
            f"ScrewP0/P1={s['mlcc_screw_p0']}/{s['mlcc_screw_p1']} | Fid={s['fiducials']} TP={s['test_points']} InvSilk={s['inverted_silk_refs']}"
        )
        for f in rep["findings"]:
            print(f"  [{f['severity']}] {f['rule_id']}: {f['message']}")
    return 0 if rep["summary"]["p0_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
