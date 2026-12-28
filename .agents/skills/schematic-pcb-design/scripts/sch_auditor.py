#!/usr/bin/env python3
"""
Multi-format schematic architecture, hygiene & circuit-risk auditor (zero third-party dependencies).
Supports:
  - KiCad 6/7/8/9 hierarchical schematics (.kicad_sch)
  - KiCad 5 legacy hierarchical schematics (.sch)
  - EasyEDA Pro native schematics (.esch2, .epru, .epro2 archive, or directory containing *.esch2)

Exit codes:
  0: Zero P0 blocking findings
  1: One or more P0 blocking findings (unannotated refs, duplicate refs, 2-pin same-net shorts, missing footprints)
  2: Invalid or unreadable input path
"""
import argparse
import collections
import glob
import hashlib
import json
import math
import os
import re
import sys
import zipfile

AUDITOR_VERSION = "4.0.0"

MPN_KEYS = (
    "MPN", "PART", "MANF", "MFG", "MFR", "LCSC", "DIGIKEY", "MOUSER",
    "ORDER", "SUPPLIER", "SKU", "VENDOR", "PN", "BOM", "JLCPCB",
)

VOLT_RE = re.compile(r'\b\d+(?:\.\d+)?\s*(?:kV|V|VDC|VAC)\b', re.I)
DIEL_RE = re.compile(r'\b(?:C0G|NP0|X7R|X5R|X6S|X7S|X8R|Y5V|FILM|POLY|TANT)\b', re.I)
TOL_PWR_RE = re.compile(r'(?:\b\d+(?:\.\d+)?%|\b\d+/\d+\s*W\b|\b\d+(?:\.\d+)?\s*(?:mW|W)\b)', re.I)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_sexpr_block(src: str, start_idx: int) -> tuple:
    """Return (block_str, end_idx_exclusive) for balanced S-expression starting at start_idx."""
    depth = 0
    in_str = False
    esc = False
    n = len(src)
    for j in range(start_idx, n):
        ch = src[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return src[start_idx:j + 1], j + 1
    return src[start_idx:], n


def _strip_lib_symbols(txt: str) -> str:
    idx = txt.find("(lib_symbols")
    if idx == -1:
        return txt
    _, end_idx = _extract_sexpr_block(txt, idx)
    return txt[:idx] + txt[end_idx:]


def _is_ref_unannotated(ref: str) -> bool:
    return bool(re.search(r'\?$', (ref or "").strip()))


def _is_capacitor(ref: str, lib_id: str) -> bool:
    r = (ref or "").upper()
    l = (lib_id or "").upper()
    return (r.startswith("C") and len(r) >= 2 and r[1].isdigit()) or ":C" in l or ":CP" in l or "CAP" in l


def _is_resistor(ref: str, lib_id: str) -> bool:
    r = (ref or "").upper()
    l = (lib_id or "").upper()
    return (r.startswith("R") and len(r) >= 2 and r[1].isdigit()) or ":R" in l or "RES" in l


def _is_mechanical_or_virtual(ref: str, lib_id: str, val: str) -> bool:
    u = f"{ref} {lib_id} {val}".upper()
    if re.match(r'^(?:H|MH|FID|TP|NT|G|LOGO|MECH)\d', (ref or "").upper()):
        return True
    return any(k in u for k in ("MOUNTINGHOLE", "FIDUCIAL", "TESTPOINT", "NET_TIE", "NETTIE", "GRAPHIC", "LOGO", "MECHANICAL"))


def _audit_kicad_project(root_path: str) -> dict:
    folder = os.path.dirname(os.path.abspath(root_path))
    ext = os.path.splitext(root_path)[1].lower()
    is_modern = (ext == ".kicad_sch")

    all_files = sorted(f for f in os.listdir(folder) if f.lower().endswith(ext))
    root_name = os.path.basename(root_path)

    def resolve_ci(fname):
        for af in all_files:
            if af.lower() == fname.lower():
                return af
        return None

    visited = set()
    queue = [root_name]
    referenced_sheets = []
    sheet_pin_connections = 0

    while queue:
        cur = queue.pop(0)
        real_cur = resolve_ci(cur)
        if not real_cur or real_cur.lower() in visited:
            continue
        visited.add(real_cur.lower())
        referenced_sheets.append(real_cur)
        with open(os.path.join(folder, real_cur), encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        if is_modern:
            no_lib = _strip_lib_symbols(txt)
            for m in re.finditer(r'\(property\s+"Sheet\s*file"\s+"([^"]+)"', no_lib, re.I):
                queue.append(os.path.basename(m.group(1)))
            sheet_pin_connections += len(re.findall(r'\(pin\s+"[^"]+"\s+(?:input|output|bidirectional|tri_state|passive)', no_lib))
        else:
            for m in re.finditer(r'\$Sheet[\s\S]*?\$EndSheet', txt):
                blk = m.group(0)
                mf = re.search(r'^F1\s+"([^"]+)"', blk, re.M)
                if mf:
                    queue.append(os.path.basename(mf.group(1)))
                sheet_pin_connections += len(re.findall(r'^F[2-9]\d*\s+"', blk, re.M))

    orphan_files = [f for f in all_files if f.lower() not in visited]

    components = []
    power_symbols = 0
    pwr_flags = 0
    no_connects = 0
    hier_labels = []
    global_labels = []
    local_labels = []
    text_notes = 0

    # Track ref + unit per sheet instance to catch true duplicate designators (not multi-unit ICs)
    ref_unit_seen = collections.defaultdict(list)
    unannotated_refs = []

    for sh in referenced_sheets:
        with open(os.path.join(folder, sh), encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        if is_modern:
            no_lib = _strip_lib_symbols(txt)
            no_connects += len(re.findall(r'\(no_connect\s+\(at\s+', no_lib))
            hier_labels.extend(re.findall(r'\(hierarchical_label\s+"([^"]+)"', no_lib))
            global_labels.extend(re.findall(r'\(global_label\s+"([^"]+)"', no_lib))
            local_labels.extend(re.findall(r'\(label\s+"([^"]+)"', no_lib))
            text_notes += len(re.findall(r'\((?:text|text_box)\s+"', no_lib))

            for m in re.finditer(r'\(symbol\s+\(lib_id\s+"([^"]+)"\)', no_lib):
                blk, _ = _extract_sexpr_block(no_lib, m.start())
                lib_id = m.group(1)
                props = dict(re.findall(r'\(property\s+"([^"]+)"\s+"([^"]*)"', blk))
                ref = props.get("Reference", "").strip()
                val = props.get("Value", "").strip()
                fp = props.get("Footprint", "").strip()
                ds = props.get("Datasheet", "").strip()
                m_u = re.search(r'\(unit\s+(\d+)\)', blk)
                unit = int(m_u.group(1)) if m_u else 1
                # Multi-instance sheets in KiCad 6-9 store per-instance refs under (instances ...)
                inst_refs = re.findall(r'\(reference\s+"([^"]+)"\)', blk)
                eff_ref = inst_refs[0].strip() if inst_refs and not ref else ref

                if eff_ref.startswith("#FLG") or "PWR_FLAG" in lib_id.upper() or "PWR_FLAG" in val.upper():
                    pwr_flags += 1
                    continue
                if eff_ref.startswith("#") or lib_id.lower().startswith("power:"):
                    power_symbols += 1
                    continue
                if "(on_board no)" in blk or "(in_bom no)" in blk or "SIMULATION_SPICE" in lib_id.upper():
                    continue
                if not eff_ref and not val:
                    continue

                dnp = ("(dnp yes)" in blk) or ("DNP" in val.upper()) or any(
                    "DNP" in k.upper() and v.strip().lower() not in ("", "0", "no", "false")
                    for k, v in props.items()
                )
                has_mpn = any(
                    any(mk in k.upper() for mk in MPN_KEYS) and v.strip() and v.strip() != "~"
                    for k, v in props.items()
                )
                all_prop_txt = " ".join([val] + [v for k, v in props.items() if k not in ("Reference", "Footprint", "Datasheet")])

                components.append({
                    "sheet": sh, "ref": eff_ref, "unit": unit, "lib_id": lib_id, "value": val,
                    "footprint": fp, "datasheet": ds, "dnp": dnp, "has_mpn": has_mpn,
                    "prop_text": all_prop_txt, "multi_instance_count": max(1, len(set(inst_refs))),
                })
                if _is_ref_unannotated(eff_ref):
                    unannotated_refs.append((sh, eff_ref, val))
                elif eff_ref and len(set(inst_refs)) <= 1:
                    ref_unit_seen[(eff_ref, unit)].append(sh)
        else:
            no_connects += len(re.findall(r'^NoConn\s+', txt, re.M))
            hier_labels.extend(re.findall(r'^Text\s+HLabel[^\r\n]*\r?\n([^\r\n]+)', txt, re.M))
            global_labels.extend(re.findall(r'^Text\s+GLabel[^\r\n]*\r?\n([^\r\n]+)', txt, re.M))
            local_labels.extend(re.findall(r'^Text\s+Label[^\r\n]*\r?\n([^\r\n]+)', txt, re.M))
            text_notes += len(re.findall(r'^Text\s+Notes\s+', txt, re.M))

            for cm in re.finditer(r'\$Comp[\s\S]*?\$EndComp', txt):
                blk = cm.group(0)
                ml = re.search(r'^L\s+(\S+)\s+(\S+)', blk, re.M)
                lib_id = ml.group(1) if ml else ""
                l_ref = ml.group(2) if ml else ""
                mu = re.search(r'^U\s+(\d+)\s+', blk, re.M)
                unit = int(mu.group(1)) if mu else 1
                fields = {}
                for fm in re.finditer(r'^F\s+(\d+)\s+"([^"]*)"[^\r\n]*?(?:"([^"]*)")?\s*$', blk, re.M):
                    fields[int(fm.group(1))] = (fm.group(3) or f"F{fm.group(1)}", fm.group(2))
                f0_ref = fields.get(0, ("Reference", ""))[1].strip()
                ar_refs = [r.strip() for r in re.findall(r'^AR\s+[^\r\n]*Ref="([^"]+)"', blk, re.M) if r.strip() and not r.strip().endswith("?")]
                if f0_ref and not f0_ref.endswith("?"):
                    ref = f0_ref
                elif ar_refs:
                    ref = ar_refs[0]
                else:
                    ref = f0_ref or l_ref
                val = fields.get(1, ("Value", ""))[1].strip()
                fp = fields.get(2, ("Footprint", ""))[1].strip()
                ds = fields.get(3, ("Datasheet", ""))[1].strip()

                if ref.startswith("#FLG") or "PWR_FLAG" in lib_id.upper() or "PWR_FLAG" in val.upper():
                    pwr_flags += 1
                    continue
                if ref.startswith("#") or lib_id.lower().startswith("power:"):
                    power_symbols += 1
                    continue
                dnp = ("DNP" in val.upper()) or any("DNP" in fn.upper() and fv.strip() for fn, fv in fields.values())
                has_mpn = any(
                    fnum >= 4 and fv.strip() and fv.strip() != "~"
                    and (any(mk in fn.upper() for mk in MPN_KEYS) or len(fv.strip()) >= 4)
                    for fnum, (fn, fv) in fields.items()
                )
                all_prop_txt = " ".join([val] + [fv for fnum, (_, fv) in fields.items() if fnum >= 4])

                components.append({
                    "sheet": sh, "ref": ref, "unit": unit, "lib_id": lib_id, "value": val,
                    "footprint": fp, "datasheet": ds, "dnp": dnp, "has_mpn": has_mpn,
                    "prop_text": all_prop_txt, "multi_instance_count": 1,
                })
                if _is_ref_unannotated(ref):
                    unannotated_refs.append((sh, ref, val))
                elif ref:
                    ref_unit_seen[(ref, unit)].append(sh)

    # Deduplicate multi-unit ICs into unique physical parts for BOM percentages
    unique_parts = {}
    for c in components:
        key = (c["ref"], c["sheet"]) if not c["ref"] else (c["ref"],)
        if key not in unique_parts:
            unique_parts[key] = c
        else:
            # Merge metadata if another unit carries footprint/MPN
            if not unique_parts[key]["footprint"] and c["footprint"]:
                unique_parts[key]["footprint"] = c["footprint"]
            if not unique_parts[key]["has_mpn"] and c["has_mpn"]:
                unique_parts[key]["has_mpn"] = True
            if (not unique_parts[key]["datasheet"] or unique_parts[key]["datasheet"] == "~") and c["datasheet"] not in ("", "~"):
                unique_parts[key]["datasheet"] = c["datasheet"]

    parts = list(unique_parts.values())
    duplicate_refs = [
        {"ref": r, "unit": u, "sheets": shs}
        for (r, u), shs in ref_unit_seen.items()
        if len(shs) > 1
    ]

    return _finalize_audit(
        source_path=os.path.abspath(root_path),
        fmt="kicad_sch (v6-9)" if is_modern else "legacy .sch (v5)",
        referenced_sheets=referenced_sheets,
        orphan_files=orphan_files,
        sheet_pin_connections=sheet_pin_connections,
        parts=parts,
        all_instances=components,
        power_symbols=power_symbols,
        pwr_flags=pwr_flags,
        no_connects=no_connects,
        hier_labels=hier_labels,
        global_labels=global_labels,
        local_labels=local_labels,
        text_notes=text_notes,
        unannotated_refs=unannotated_refs,
        duplicate_refs=duplicate_refs,
        two_pin_shorts=[],
    )


def _transform_pt(px: float, py: float, cx: float, cy: float, rot_deg: float, mirror: bool) -> tuple:
    rad = math.radians(rot_deg or 0.0)
    ca, sa = math.cos(rad), math.sin(rad)
    rx = px * ca - py * sa
    ry = px * sa + py * ca
    if mirror:
        rx = -rx
    return (round(rx + cx, 2), round(ry + cy, 2))


def _pt_on_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float, tol: float = 0.6) -> bool:
    if min(x1, x2) - tol <= px <= max(x1, x2) + tol and min(y1, y2) - tol <= py <= max(y1, y2) + tol:
        dx, dy = x2 - x1, y2 - y1
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            return math.hypot(px - x1, py - y1) <= tol
        return abs(dy * px - dx * py + x2 * y1 - y2 * x1) / math.hypot(dx, dy) <= tol
    return False


def _parse_easyeda_v3_lines(lines) -> list:
    docs = []
    cur_head = None
    cur_recs = None
    for raw in lines:
        line = raw.strip()
        if not line or "||" not in line:
            continue
        o_s, i_s = line.split("||", 1)
        if i_s.endswith("|"):
            i_s = i_s[:-1]
        try:
            o = json.loads(o_s)
            i = json.loads(i_s) if i_s else ""
        except Exception:
            continue
        if o.get("type") == "DOCHEAD":
            cur_head = i if isinstance(i, dict) else {}
            cur_recs = {}
            docs.append((cur_head, cur_recs))
        elif cur_recs is not None:
            k = (o.get("type"), o.get("id", o.get("type")))
            tk = o.get("ticket", 0)
            if k not in cur_recs or tk >= cur_recs[k][0]:
                cur_recs[k] = (tk, i)
    return [
        (h, {k: v[1] for k, v in r.items() if v[1] != "" and v[1] is not None})
        for h, r in docs
    ]


def _audit_easyeda_esch2(path_or_dir: str) -> dict:
    """Audit EasyEDA Pro .esch2 / .epru / .epro2 archive or directory containing *.esch2 files."""
    sources = []  # list of (display_name, text_lines)
    primary_source = os.path.abspath(path_or_dir)

    if os.path.isdir(path_or_dir):
        files = sorted(glob.glob(os.path.join(path_or_dir, "**", "*.esch2"), recursive=True))
        if not files:
            raise FileNotFoundError(f"No .esch2 files found under {path_or_dir}")
        primary_source = os.path.abspath(files[0])
        for fp in files:
            with open(fp, encoding="utf-8", errors="ignore") as f:
                sources.append((os.path.basename(fp), f.readlines()))
    elif path_or_dir.lower().endswith(".epro2"):
        with zipfile.ZipFile(path_or_dir, "r") as zf:
            members = [n for n in zf.namelist() if n.lower().endswith((".epru", ".esch2", ".esch"))]
            if not members:
                raise ValueError(f"No .epru/.esch2 schematic stream inside archive: {path_or_dir}")
            for nm in sorted(members):
                text = zf.read(nm).decode("utf-8", errors="ignore")
                sources.append((nm, text.splitlines()))
    else:
        with open(path_or_dir, encoding="utf-8", errors="ignore") as f:
            sources.append((os.path.basename(path_or_dir), f.readlines()))

    parts = []
    sheet_names = []
    power_symbols = 0
    no_connects = 0
    local_labels = []
    text_notes = 0
    unannotated_refs = []
    ref_seen = collections.defaultdict(list)
    two_pin_shorts = []
    symbols = {}

    # First pass across all streams to collect SYMBOL definitions (cross-sheet symbols in .epro2/.epru)
    parsed_streams = []
    for src_name, lines in sources:
        docs = _parse_easyeda_v3_lines(lines)
        for head, recs in docs:
            if head.get("docType") == "SYMBOL":
                meta = recs.get(("META", "META"), {})
                pins = {}
                for (t, rid), d in recs.items():
                    if t == "PIN" and isinstance(d, dict):
                        pins[rid] = {"x": d.get("x", 0), "y": d.get("y", 0), "partId": d.get("partId", "")}
                uid = head.get("uuid")
                if uid:
                    symbols[uid] = {"title": meta.get("title", ""), "docType": meta.get("docType"), "pins": pins}
        parsed_streams.append((src_name, docs))

    page_idx = 0
    for src_name, docs in parsed_streams:
        for head, recs in docs:
            dt = head.get("docType")
            if dt not in ("SCH_PAGE", "SCH"):
                continue
            page_idx += 1
            meta = recs.get(("META", "META"), {})
            sname = meta.get("title") or (src_name if page_idx == 1 else f"{src_name}#page{page_idx}")
            sheet_names.append(sname)

            comps = {}
            attrs_by_parent = collections.defaultdict(dict)
            wire_lines = collections.defaultdict(list)
            for (t, rid), d in recs.items():
                if not isinstance(d, dict):
                    continue
                if t == "COMPONENT":
                    comps[rid] = d
                elif t == "ATTR":
                    pid = d.get("parentId")
                    k = d.get("key")
                    if pid and k:
                        attrs_by_parent[pid][k] = str(d.get("value", ""))
                elif t == "LINE":
                    lg = d.get("lineGroup")
                    if lg:
                        wire_lines[lg].append(d)
                elif t == "TEXT":
                    text_notes += 1

            # Collect wire segments and build union-find for connected electrical nodes (including same-name netflags)
            seg_list = []
            for wid, segs in wire_lines.items():
                for s in segs:
                    x1, y1, x2, y2 = s.get("startX", 0), s.get("startY", 0), s.get("endX", 0), s.get("endY", 0)
                    if abs(x2 - x1) > 1e-4 or abs(y2 - y1) > 1e-4:
                        seg_list.append((wid, x1, y1, x2, y2))

            parent_uf = {}

            def uf_find(x):
                parent_uf.setdefault(x, x)
                while parent_uf[x] != x:
                    parent_uf[x] = parent_uf[parent_uf[x]]
                    x = parent_uf[x]
                return x

            def uf_union(a, b):
                ra, rb = uf_find(a), uf_find(b)
                if ra != rb:
                    parent_uf[ra] = rb

            # Connect segments sharing an endpoint or T-junction
            for idx_a, (wa, x1, y1, x2, y2) in enumerate(seg_list):
                uf_find(("W", wa))
                for idx_b in range(idx_a + 1, len(seg_list)):
                    wb, u1, v1, u2, v2 = seg_list[idx_b]
                    if wa == wb:
                        continue
                    if (
                        _pt_on_seg(u1, v1, x1, y1, x2, y2)
                        or _pt_on_seg(u2, v2, x1, y1, x2, y2)
                        or _pt_on_seg(x1, y1, u1, v1, u2, v2)
                        or _pt_on_seg(x2, y2, u1, v1, u2, v2)
                    ):
                        uf_union(("W", wa), ("W", wb))

            # Track netflag/netport points to merge wires sharing the same net name
            for cid, c in comps.items():
                a = attrs_by_parent.get(cid, {})
                sym = symbols.get(a.get("Symbol", ""), {})
                sym_dt = sym.get("docType")
                ctype = str(c.get("componentType", "")).upper()
                ref = a.get("Designator", "").strip()
                val = a.get("Name", a.get("Value", "")).strip()

                # Skip sheet frames (docType == 20)
                if sym_dt == 20 or "DRAWING-SYMBOL" in sym.get("title", "").upper():
                    continue

                is_net_sym = (sym_dt in (18, 19)) or ("NETFLAG" in ctype) or ("NETPORT" in ctype) or (not ref)
                if is_net_sym:
                    net_nm = (a.get("Net") or val or sym.get("title", "")).strip()
                    if net_nm:
                        local_labels.append(net_nm)
                        if any(k in net_nm.upper() for k in ("GND", "VSS", "VCC", "VDD", "3V3", "5V", "12V")):
                            power_symbols += 1
                        cx, cy = c.get("x", 0), c.get("y", 0)
                        rot = c.get("rotation", 0)
                        mir = bool(c.get("isMirror", False))
                        for p in sym.get("pins", {}).values():
                            wx, wy = _transform_pt(p["x"], p["y"], cx, cy, rot, mir)
                            for wa, x1, y1, x2, y2 in seg_list:
                                if _pt_on_seg(wx, wy, x1, y1, x2, y2):
                                    uf_union(("N", net_nm), ("W", wa))
                    continue

                fp = a.get("Footprint", a.get("FootprintName", "")).strip()
                mpn = a.get("Manufacturer Part", a.get("Supplier Part", a.get("MPN", ""))).strip()
                dnp = "DNP" in val.upper() or a.get("Add into BOM", "").lower() == "no"
                part_rec = {
                    "sheet": sname, "ref": ref, "unit": 1, "lib_id": sym.get("title", ctype), "value": val,
                    "footprint": fp, "datasheet": a.get("Datasheet", ""), "dnp": dnp,
                    "has_mpn": bool(mpn), "prop_text": " ".join(a.values()), "multi_instance_count": 1,
                }
                parts.append(part_rec)
                if _is_ref_unannotated(ref):
                    unannotated_refs.append((sname, ref, val))
                else:
                    ref_seen[(ref, 1)].append(sname)

                # Check 2-terminal passives (R/C/L/D/FB, incl. named refs like Cff/Rfb) for same-net pass-through short!
                ref_u = ref.upper()
                is_passive_ref = bool(re.match(r'^(?:R|C|L|D|FB)\d+', ref_u)) or (
                    bool(re.match(r'^(?:R|C|L|D|FB)[A-Z]{1,4}\d*$', ref_u))
                    and not ref_u.startswith(("CN", "CON", "CLK", "LED", "LCD", "DB", "DC"))
                )
                if is_passive_ref and sym.get("pins"):
                    act_pins = [
                        p for p in sym["pins"].values()
                        if not (c.get("partId") and p["partId"] and p["partId"] != c.get("partId"))
                    ]
                    if len(act_pins) == 2 and seg_list:
                        cx, cy = c.get("x", 0), c.get("y", 0)
                        rot = c.get("rotation", 0)
                        mir = bool(c.get("isMirror", False))
                        pin_roots = []
                        for p in act_pins:
                            wx, wy = _transform_pt(p["x"], p["y"], cx, cy, rot, mir)
                            hit_roots = set()
                            for wa, x1, y1, x2, y2 in seg_list:
                                if _pt_on_seg(wx, wy, x1, y1, x2, y2):
                                    hit_roots.add(uf_find(("W", wa)))
                            pin_roots.append(hit_roots)
                        if pin_roots[0] and pin_roots[1] and (pin_roots[0] & pin_roots[1]):
                            two_pin_shorts.append(f"{sname}:{ref}({val})")

    duplicate_refs = [
        {"ref": r, "unit": u, "sheets": shs}
        for (r, u), shs in ref_seen.items()
        if len(shs) > 1
    ]

    return _finalize_audit(
        source_path=primary_source,
        fmt="easyeda_pro (.epro2)" if primary_source.lower().endswith(".epro2") else "easyeda_pro (.esch2)",
        referenced_sheets=sheet_names or [s[0] for s in sources],
        orphan_files=[],
        sheet_pin_connections=0,
        parts=parts,
        all_instances=parts,
        power_symbols=power_symbols,
        pwr_flags=0,
        no_connects=no_connects,
        hier_labels=[],
        global_labels=[],
        local_labels=local_labels,
        text_notes=text_notes,
        unannotated_refs=unannotated_refs,
        duplicate_refs=duplicate_refs,
        two_pin_shorts=two_pin_shorts,
    )


def _detect_label_typos(labels: list) -> list:
    """Detect probable 1-char typo pairs among distinct non-indexed net labels."""
    uniq = sorted(set(lb.strip() for lb in labels if lb and len(lb.strip()) >= 6))
    # Ignore pure indexed/channel variants like DATA0/DATA1, RX_P/RX_N, AUX1_A/AUX1_C, USB_DM/USB_DP
    def skeleton(s):
        u = s.upper()
        u = re.sub(r'[0-9]+', '#', u)
        u = re.sub(r'(?:[+-]|_[PNM]|_[A-F]|_TX|_RX)$', '_#', u)
        return u

    known_valid_pairs = {
        frozenset({"CAS", "RAS"}), frozenset({"DM", "DQ"}), frozenset({"SCK", "SCL"}),
        frozenset({"CE", "LE"}), frozenset({"LD", "LE"}), frozenset({"CK", "CKE"}),
        frozenset({"MISO", "MOSI"}), frozenset({"SDA", "SCL"}), frozenset({"DM", "DP"}),
    }

    by_len = collections.defaultdict(list)
    for lb in uniq:
        by_len[len(lb)].append(lb)

    suspects = []
    for length, group in by_len.items():
        if len(group) > 120:
            continue
        for i in range(len(group)):
            a = group[i]
            sa = skeleton(a)
            for j in range(i + 1, len(group)):
                b = group[j]
                if sa == skeleton(b):
                    continue
                diffs = [(k, a[k], b[k]) for k in range(length) if a[k].upper() != b[k].upper()]
                if len(diffs) == 1:
                    idx, ca, cb = diffs[0]
                    pair = {ca.upper(), cb.upper()}
                    if pair in (
                        {"P", "N"}, {"P", "M"}, {"R", "T"}, {"A", "B"}, {"L", "R"}, {"H", "L"},
                        {"I", "O"}, {"X", "Y"}, {"U", "D"}, {"M", "S"}, {"C", "D"}, {"G", "Y"},
                    ):
                        continue
                    if ca.isdigit() or cb.isdigit():
                        continue
                    ta = re.split(r'[^A-Z0-9]+', a.upper())
                    tb = re.split(r'[^A-Z0-9]+', b.upper())
                    if len(ta) == len(tb):
                        diff_toks = [frozenset({x.rstrip('0123456789'), y.rstrip('0123456789')}) for x, y in zip(ta, tb) if x != y]
                        if diff_toks and all(dt in known_valid_pairs for dt in diff_toks):
                            continue
                    suspects.append((a, b))
                    if len(suspects) >= 10:
                        return suspects
    return suspects


def _finalize_audit(
    source_path: str, fmt: str, referenced_sheets: list, orphan_files: list,
    sheet_pin_connections: int, parts: list, all_instances: list,
    power_symbols: int, pwr_flags: int, no_connects: int,
    hier_labels: list, global_labels: list, local_labels: list,
    text_notes: int, unannotated_refs: list, duplicate_refs: list, two_pin_shorts: list,
) -> dict:
    # Electrical BOM parts (exclude pure mechanical/fiducial/testpoint/net-tie for footprint/MPN strict check)
    elec_parts = [p for p in parts if not _is_mechanical_or_virtual(p["ref"], p["lib_id"], p["value"])]
    total_parts = len(parts)
    n_elec = max(len(elec_parts), 1)

    fp_filled = sum(1 for p in elec_parts if p["footprint"])
    mpn_filled = sum(1 for p in elec_parts if p["has_mpn"])
    ds_filled = sum(1 for p in elec_parts if p["datasheet"] and p["datasheet"] != "~")
    dnp_count = sum(1 for p in parts if p["dnp"])

    caps = [p for p in elec_parts if _is_capacitor(p["ref"], p["lib_id"])]
    cap_rated = sum(1 for p in caps if VOLT_RE.search(p["prop_text"]) or DIEL_RE.search(p["prop_text"]))
    ress = [p for p in elec_parts if _is_resistor(p["ref"], p["lib_id"])]
    res_rated = sum(1 for p in ress if TOL_PWR_RE.search(p["prop_text"]))

    fp_pct = round(100.0 * fp_filled / n_elec, 1) if elec_parts else 100.0
    mpn_pct = round(100.0 * mpn_filled / n_elec, 1) if elec_parts else 100.0
    ds_pct = round(100.0 * ds_filled / n_elec, 1) if elec_parts else 100.0
    cap_rated_pct = round(100.0 * cap_rated / len(caps), 1) if caps else None
    res_rated_pct = round(100.0 * res_rated / len(ress), 1) if ress else None

    findings = []  # {"severity": P0/P1/P2, "rule_id": ..., "message": ...}

    # 1. P0 Checks
    if unannotated_refs:
        findings.append({
            "severity": "P0", "rule_id": "SCH-ERC-001",
            "message": f"{len(unannotated_refs)} unannotated designator(s) ending with '?': {[r for _, r, _ in unannotated_refs[:6]]}",
        })
    if duplicate_refs:
        findings.append({
            "severity": "P0", "rule_id": "SCH-ERC-001",
            "message": f"{len(duplicate_refs)} duplicate designator(s) on same unit: {[d['ref'] for d in duplicate_refs[:6]]}",
        })
    if elec_parts and fp_pct < 95.0:
        missing_fp = [p["ref"] for p in elec_parts if not p["footprint"]][:8]
        findings.append({
            "severity": "P0", "rule_id": "SCH-BOM-001",
            "message": f"Footprint binding incomplete ({fp_pct}%, missing {len(elec_parts)-fp_filled} electrical parts, e.g. {missing_fp})",
        })
    if two_pin_shorts:
        findings.append({
            "severity": "P0", "rule_id": "SCH-ERC-001",
            "message": f"{len(two_pin_shorts)} two-terminal passive(s) shorted to the same net: {two_pin_shorts[:6]}",
        })

    # 2. P1 Hierarchy & Engineering Hygiene Checks
    if orphan_files:
        findings.append({
            "severity": "P1", "rule_id": "SCH-HIER-001",
            "message": f"{len(orphan_files)} orphan unreferenced schematic file(s) in project folder: {orphan_files}",
        })
    n_sheets = len(referenced_sheets)
    n_hier = len(hier_labels)
    n_glob = len(global_labels)
    if n_sheets >= 3 and n_hier == 0 and n_glob >= 20:
        findings.append({
            "severity": "P1", "rule_id": "SCH-HIER-001",
            "message": f"Multi-sheet global-label soup: {n_sheets} sheets use {n_glob} global labels with 0 hierarchical labels (root sheet lacks bus block diagram)",
        })
    if elec_parts and mpn_pct < 50.0:
        findings.append({
            "severity": "P1", "rule_id": "SCH-BOM-001",
            "message": f"Low BOM/MPN traceability ({mpn_pct}% of {len(elec_parts)} electrical components have MPN/Supplier fields)",
        })
    if len(caps) >= 5 and cap_rated_pct is not None and cap_rated_pct < 30.0:
        findings.append({
            "severity": "P2", "rule_id": "SCH-DERATE-001",
            "message": f"Only {cap_rated_pct}% of {len(caps)} capacitors annotate voltage rating or dielectric (C0G/X7R) on schematic",
        })

    # 3. Domain Circuit-Risk Triggers (Real-World Pitfalls from Domains 1-8)
    all_text = " ".join(f"{p['lib_id']} {p['value']} {p['prop_text']}" for p in parts).upper()
    all_labels_u = " ".join(hier_labels + global_labels + local_labels).upper()

    # 3a. TXB010x + I2C oscillation trap (handles suffixes like TXB0104RUTR and underscores like I2C_SDA / I2C1_SCL)
    if re.search(r'(?:^|[^A-Z0-9])TXB010[12468]', all_text) and re.search(
        r'(?:^|[^A-Z0-9])(?:I2C\d*|SDA\d*|SCL\d*|TWI\d*)(?:$|[^A-Z0-9])', all_labels_u
    ):
        findings.append({
            "severity": "P1", "rule_id": "SCH-LEVEL-001",
            "message": "TXB010x push-pull auto-direction translator detected alongside I2C nets — verify TXB010x is NEVER placed on open-drain I2C or pulled-up buses (causes oscillation; use TXS/PCA9306/NMOS)",
        })
    # 3b. USB-C Receptacle without 5.1k Rd check
    if re.search(r'USB_C_RECEPTACLE|TYPE-?C', all_text) and not re.search(
        r'(?:^|[^A-Z0-9])(?:5\.1K|5K1|5\.11K|5100|5K10)(?:$|[^A-Z0-9])', all_text
    ):
        if not re.search(r'TPS6598|TPS2575|STUSB4500|FUSB302|AP3377|TUSB320|CYPD|CH224', all_text):
            findings.append({
                "severity": "P1", "rule_id": "EMB-USBC-001",
                "message": "USB-C receptacle detected without standalone PD controller and without visible 5.1k Rd pull-down resistors on CC1/CC2",
            })
    # 3c. Pandore Errata Guard: multi-element resistor arrays / digital isolators / RJ45
    pin_func_risks = []
    if re.search(r'YC124|YC164|EXB28|R_PACK|R_NETWORK|4X\d', all_text):
        pin_func_risks.append("multi-element resistor array (verify 1<->8/2<->7/3<->6/4<->5 pairing)")
    if re.search(r'ISO164[01]|ISO77\d\d|ISO78\d\d|ADUM\d\d\d\d|SI86\d\d|ISOW78', all_text):
        pin_func_risks.append("digital/I2C isolator (verify pin-function & direction across both sides)")
    if re.search(r'RJ45|8P8C|MAGJACK|RJE58|HR911105', all_text):
        pin_func_risks.append("RJ45/MagJack (verify TIA-568 1-2, 3-6, 4-5, 7-8 pairing, never sequential 3-4/5-6)")
    if pin_func_risks:
        findings.append({
            "severity": "P2", "rule_id": "SCH-PINFUNC-001",
            "message": "Mandatory pin-function netlist audit targets present: " + "; ".join(pin_func_risks),
        })

    # 3d. Probable 1-char label typos
    typo_pairs = _detect_label_typos(hier_labels + global_labels)
    if typo_pairs:
        findings.append({
            "severity": "P2", "rule_id": "SCH-ERC-001",
            "message": f"Possible single-char net label typo pair(s) to double-check: {typo_pairs[:4]}",
        })

    # 4. Transparent 0-100 Engineering Hygiene Score
    score = 100
    p0_cnt = sum(1 for f in findings if f["severity"] == "P0")
    p1_cnt = sum(1 for f in findings if f["severity"] == "P1")
    score -= p0_cnt * 20
    score -= (5 if orphan_files else 0)
    score -= (12 if (n_sheets >= 3 and n_hier == 0 and n_glob >= 20) else 0)
    score -= (10 if (elec_parts and mpn_pct < 50.0) else (5 if (elec_parts and mpn_pct < 85.0) else 0))
    score -= (5 if (n_sheets >= 2 and text_notes == 0) else 0)
    score -= (5 if (len(caps) >= 5 and cap_rated_pct is not None and cap_rated_pct < 30.0) else 0)
    score = max(0, min(100, score))
    grade = "A+" if score >= 95 else ("A" if score >= 88 else ("B" if score >= 75 else ("C" if score >= 60 else "D")))

    return {
        "auditor_version": AUDITOR_VERSION,
        "source_path": source_path,
        "sha256": sha256_file(source_path),
        "format": fmt,
        "summary": {
            "referenced_sheets": n_sheets,
            "orphan_sch_files": len(orphan_files),
            "orphan_names": orphan_files,
            "unique_parts": total_parts,
            "electrical_parts": len(elec_parts),
            "symbol_instances": len(all_instances),
            "power_symbols": power_symbols,
            "pwr_flags": pwr_flags,
            "no_connects": no_connects,
            "hier_labels": n_hier,
            "global_labels": n_glob,
            "local_labels": len(local_labels),
            "sheet_pin_connections": sheet_pin_connections,
            "footprint_pct": fp_pct,
            "mpn_bom_pct": mpn_pct,
            "datasheet_pct": ds_pct,
            "cap_count": len(caps),
            "cap_rated_pct": cap_rated_pct,
            "res_count": len(ress),
            "res_rated_pct": res_rated_pct,
            "dnp_marked": dnp_count,
            "text_notes": text_notes,
            "p0_count": p0_cnt,
            "p1_count": p1_cnt,
            "score": score,
            "grade": grade,
        },
        "findings": findings,
    }


def audit_schematic(path: str) -> dict:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Path not found: {path}")
    if os.path.isdir(path):
        esch = glob.glob(os.path.join(path, "**", "*.esch2"), recursive=True)
        if esch:
            return _audit_easyeda_esch2(path)
        raise ValueError(f"Directory contains no .esch2 files; for KiCad pass the root .kicad_sch or .sch file: {path}")
    ext = os.path.splitext(path)[1].lower()
    if ext in (".kicad_sch", ".sch"):
        return _audit_kicad_project(path)
    if ext in (".esch2", ".epru", ".epro2"):
        return _audit_easyeda_esch2(path)
    raise ValueError(f"Unsupported schematic format '{ext}' (expected .kicad_sch, .sch, .esch2, .epru, or .epro2)")


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Multi-format schematic architecture & circuit-risk auditor")
    parser.add_argument("path", help="Root .kicad_sch, legacy .sch, .esch2 file, or EasyEDA project directory")
    parser.add_argument("--json", action="store_true", help="Print full JSON report")
    parser.add_argument("--compact", action="store_true", help="Print one-line summary + findings")
    args = parser.parse_args(argv)

    try:
        rep = audit_schematic(args.path)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        s = rep["summary"]
        print(
            f"[SCH-AUDIT] {os.path.basename(rep['source_path'])} ({rep['format']}) | "
            f"Score={s['score']}/100 ({s['grade']}) | sheets={s['referenced_sheets']} (orphans={s['orphan_sch_files']}) | "
            f"parts={s['unique_parts']} (elec={s['electrical_parts']}) | PWR_FLAG={s['pwr_flags']} NC={s['no_connects']} | "
            f"H/G/L={s['hier_labels']}/{s['global_labels']}/{s['local_labels']} | "
            f"FP={s['footprint_pct']}% MPN={s['mpn_bom_pct']}% CapRated={s['cap_rated_pct']}% | notes={s['text_notes']}"
        )
        for f in rep["findings"]:
            print(f"  [{f['severity']}] {f['rule_id']}: {f['message']}")
    return 0 if rep["summary"]["p0_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
