#!/usr/bin/env python3
"""
Reusable EasyEDA Pro (.epro2 / .epru) engineering workflow helper (v5.0.0-m4).
Unifies battle-tested primitives distilled from real 4-layer boards:
  1. `audit-all`        : Run sch_auditor + placement_auditor + route_auditor + dfa_auditor + Archetype Guards
                          with Unified Commercial Readiness Composite Score (0-100) & --strict-commercial gate.
  2. `plan-nc-keepouts` : Scan unconnected (NC) plated TH pads piercing inner planes & emit exact EasyEDA Pro
                          `pcb_PrimitiveRegion.create(..., [7])` JS snippet (Rule PLANE-NC-001).
  3. `render-layer`     : Render genuine independent Top/Bottom/Inner copper PNG directly from .epro2/.epru
                          and optionally assert SHA-256 != Top screenshot (prevents silent UI hide-layer bugs).
"""
import argparse
import hashlib
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import dfa_auditor as da
import placement_auditor as pa
import route_auditor as ra
import sch_auditor as sa


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_audit_all(
    epro_path: str,
    pcb_board_path: str | None = None,
    as_json: bool = False,
    min_place_score: float = 75.0,
    strict_commercial: bool = False,
) -> int:
    sch_rep = sa.audit_schematic(epro_path, pcb_board_path=pcb_board_path)
    eff_min_place = max(min_place_score, 85.0) if strict_commercial else min_place_score
    place_rep = pa.audit_placement(epro_path, min_score=eff_min_place)
    bd = ra.load_board(epro_path)
    route_rep = ra.audit_board(bd)
    dfa_rep = da.audit_dfa(epro_path)

    sch_ok = sch_rep["summary"]["p0_count"] == 0
    place_ok = bool(place_rep["summary"]["passed"])
    route_ok = bool(route_rep["summary"]["gate_passed"])
    dfa_ok = dfa_rep["summary"]["p0_count"] == 0

    sch_sc = float(sch_rep["summary"]["score"])
    place_sc = float(place_rep["summary"]["score"])
    aesth_sc = float(route_rep["summary"]["route_aesthetics"]["score"])
    pwr_sc = float(route_rep["summary"]["power_copper"]["score"])
    dfa_sc = float(max(0, 100 - 25 * dfa_rep["summary"]["p0_count"] - 8 * dfa_rep["summary"]["p1_count"]))

    # Unified Commercial Readiness Score (Full-Stack 5-dim weighted + Physical 4-dim)
    composite_full = round(0.25 * sch_sc + 0.25 * place_sc + 0.25 * aesth_sc + 0.15 * pwr_sc + 0.10 * dfa_sc)
    composite_phys = round(0.35 * place_sc + 0.35 * aesth_sc + 0.20 * pwr_sc + 0.10 * dfa_sc)
    grade_full = "A+" if composite_full >= 95 else ("A" if composite_full >= 88 else ("B" if composite_full >= 78 else ("C" if composite_full >= 65 else "D")))
    grade_phys = "A+" if composite_phys >= 95 else ("A" if composite_phys >= 88 else ("B" if composite_phys >= 78 else ("C" if composite_phys >= 65 else "D")))

    arch = route_rep["summary"]["archetype_guards"]
    tvs_pct = place_rep["summary"].get("tvs_first_in_line_pct")
    commercial_failures = []
    if strict_commercial:
        if place_sc < 85:
            commercial_failures.append(f"placement_score={int(place_sc)} (<85)")
        if aesth_sc < 85:
            commercial_failures.append(f"route_aesthetics_score={int(aesth_sc)} (<85)")
        if pwr_sc < 85:
            commercial_failures.append(f"power_copper_score={int(pwr_sc)} (<85)")
        if composite_full < 88:
            commercial_failures.append(f"composite_score={composite_full} (<88)")
        if arch["fe_digital_crossings"] > 0:
            commercial_failures.append(f"fe_digital_crossings={arch['fe_digital_crossings']} (>0)")
        if tvs_pct is not None and tvs_pct < 100.0:
            commercial_failures.append(f"tvs_first_in_line_pct={tvs_pct}% (<100%)")

    overall = sch_ok and place_ok and route_ok and dfa_ok and (len(commercial_failures) == 0)

    summary = {
        "source": os.path.abspath(epro_path),
        "overall_passed": overall,
        "strict_commercial": strict_commercial,
        "commercial_readiness": {
            "composite_score": composite_full,
            "composite_grade": grade_full,
            "physical_score": composite_phys,
            "physical_grade": grade_phys,
            "commercial_failures": commercial_failures,
        },
        "schematic": {
            "passed": sch_ok,
            "score": sch_rep["summary"]["score"],
            "grade": sch_rep["summary"]["grade"],
            "p0": sch_rep["summary"]["p0_count"],
            "p1": sch_rep["summary"]["p1_count"],
        },
        "placement": {
            "passed": place_ok,
            "score": place_rep["summary"]["score"],
            "grade": place_rep["summary"]["grade"],
            "connector_edge_pct": place_rep["summary"]["connector_edge_pct"],
            "intruding_headers": place_rep["summary"]["intruding_headers"],
            "density_cv": place_rep["summary"]["density_cv"],
            "max_col_share_pct": place_rep["summary"]["max_col_share_pct"],
            "crossing_density_norm": place_rep["summary"]["crossing_density_norm"],
            "decap_le_4p5mm_pct": place_rep["summary"]["decap_le_4p5mm_pct"],
            "xtal_smps_min_mm": place_rep["summary"]["xtal_smps_min_mm"],
            "tvs_checked": place_rep["summary"].get("tvs_checked", 0),
            "tvs_first_in_line_pct": tvs_pct,
            "p0": place_rep["summary"]["p0_count"],
            "p1": place_rep["summary"]["p1_count"],
        },
        "routing": {
            "passed": route_ok,
            "total_segments": route_rep["summary"]["total_segments"],
            "free_90": route_rep["summary"]["free_space_right_angles"],
            "acute": route_rep["summary"]["free_space_acute_foldbacks"],
            "dangling_stubs": route_rep["summary"]["dangling_stubs"],
            "short_jogs_pct": route_rep["summary"]["short_jogs_pct"],
            "fragments_lt_0_5mm_pct": route_rep["summary"]["fragments_lt_0_5mm_pct"],
            "unprotected_nc_th_pads": route_rep["summary"]["unprotected_nc_th_pads"],
            "power_copper_score": route_rep["summary"]["power_copper"]["score"],
            "power_copper_grade": route_rep["summary"]["power_copper"]["grade"],
            "outer_power_polygons": route_rep["summary"]["power_copper"]["outer_power_polygons"],
            "unpoured_skinny_pwr_trunk_pct": route_rep["summary"]["power_copper"]["unpoured_skinny_pwr_trunk_pct"],
            "route_aesthetics_score": route_rep["summary"]["route_aesthetics"]["score"],
            "route_aesthetics_grade": route_rep["summary"]["route_aesthetics"]["grade"],
            "detour_p90": route_rep["summary"]["route_aesthetics"]["detour_p90"],
            "bus_parallel_pct": route_rep["summary"]["route_aesthetics"]["bus_parallel_pct"],
            "orth_ratio_pct": route_rep["summary"]["route_aesthetics"]["orth_ratio_pct"],
            "via_align_pct": route_rep["summary"]["route_aesthetics"]["via_align_pct"],
            "gate_failures": route_rep["summary"]["gate_failures"],
        },
        "archetype_guards": arch,
        "dfa": {
            "passed": dfa_ok,
            "score": int(dfa_sc),
            "footprints": dfa_rep["summary"]["footprints"],
            "mounting_holes": dfa_rep["summary"]["mounting_holes"],
            "fiducials": dfa_rep["summary"]["fiducials"],
            "test_points": dfa_rep["summary"]["test_points"],
            "mlcc_total": dfa_rep["summary"]["mlcc_total"],
            "p0": dfa_rep["summary"]["p0_count"],
            "p1": dfa_rep["summary"]["p1_count"],
            "inverted_silk_refs": dfa_rep["summary"]["inverted_silk_refs"],
        },
    }
    if as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        tag = "PASS" if overall else "FAIL"
        mode_s = " [STRICT-COMMERCIAL]" if strict_commercial else ""
        print(f"[AUDIT-ALL {tag}{mode_s}] {os.path.basename(epro_path)} | Composite={composite_full}/100 ({grade_full}) | Physical={composite_phys}/100 ({grade_phys})")
        print(f"  SCH   : {'PASS' if sch_ok else 'FAIL'} | {summary['schematic']['score']}/100 ({summary['schematic']['grade']}) | P0={summary['schematic']['p0']} P1={summary['schematic']['p1']}")
        pl = summary["placement"]
        esd_s = f"{pl['tvs_first_in_line_pct']}%({pl['tvs_checked']})" if pl["tvs_checked"] else "N/A"
        print(f"  PLACE : {'PASS' if place_ok else 'FAIL'} | {pl['score']}/100 ({pl['grade']}) | EdgeConn={pl['connector_edge_pct']}% Int={pl['intruding_headers']} ColMax={pl['max_col_share_pct']}% XingN={pl['crossing_density_norm']} Decap={pl['decap_le_4p5mm_pct']}% ESD={esd_s} P0={pl['p0']} P1={pl['p1']}")
        print(f"  ROUTE : {'PASS' if route_ok else 'FAIL'} | segs={summary['routing']['total_segments']} frags={summary['routing']['fragments_lt_0_5mm_pct']}% jogs={summary['routing']['short_jogs_pct']}% free90={summary['routing']['free_90']} dangling={summary['routing']['dangling_stubs']} ncTH={summary['routing']['unprotected_nc_th_pads']}")
        print(f"  AESTH : {summary['routing']['route_aesthetics_score']}/100 ({summary['routing']['route_aesthetics_grade']}) | DetP90={summary['routing']['detour_p90']}x BusPar={summary['routing']['bus_parallel_pct']}% Orth={summary['routing']['orth_ratio_pct']}% ViaAln={summary['routing']['via_align_pct']}%")
        print(f"  POWER : {summary['routing']['power_copper_score']}/100 ({summary['routing']['power_copper_grade']}) | OuterPolys={summary['routing']['outer_power_polygons']} UnpouredSkinnyPwr={summary['routing']['unpoured_skinny_pwr_trunk_pct']}%")
        print(f"  ARCH  : FE_DigXing={arch['fe_digital_crossings']} FE_PwrRefXing={arch['fe_power_ref_crossings']} | ChSpread={arch['worst_channel_raw_ratio']}x (MaxDet={arch['worst_channel_detour']}x Asym={arch['asymmetric_channel_groups']})")
        if summary["routing"]["gate_failures"]:
            print(f"          route_failures={summary['routing']['gate_failures']}")
        if commercial_failures:
            print(f"          commercial_failures={commercial_failures}")
        print(f"  DFA   : {'PASS' if dfa_ok else 'FAIL'} | {summary['dfa']['score']}/100 | FPs={summary['dfa']['footprints']} MHs={summary['dfa']['mounting_holes']} Fid={summary['dfa']['fiducials']} TP={summary['dfa']['test_points']} MLCC={summary['dfa']['mlcc_total']} P0={summary['dfa']['p0']} P1={summary['dfa']['p1']} InvSilk={summary['dfa']['inverted_silk_refs']}")
    return 0 if overall else 1


def cmd_plan_nc_keepouts(epro_path: str, margin_mm: float = 0.8) -> int:
    bd = ra.load_board(epro_path)
    inner_layers = sorted({z.get("layer_id") for z in bd.get("zones", []) if z.get("layer_id", 0) >= 15})
    if not inner_layers:
        inner_layers = [15, 16]

    nc_th = []
    for p in bd["pads"]:
        if p.get("type") != "THT" or p.get("net", "").strip():
            continue
        hole = float(p.get("hole", 0.0))
        max_pad = max(float(p.get("w", 0.0)), float(p.get("h", 0.0)))
        if hole <= 0.0 or max_pad <= hole + 0.05:
            continue
        if re.match(r'^(?:MH|H|FID|BOARD)\d*', str(p.get("ref", "")).upper()):
            continue
        nc_th.append(p)

    print(f"// Found {len(nc_th)} plated NC through-hole pad(s) requiring NO_POURS keepouts on layers {inner_layers}")
    print("const MM = 39.37007874;")
    for p in nc_th:
        kw = round(float(p["w"]) + 2.0 * margin_mm, 3)
        kh = round(float(p["h"]) + 2.0 * margin_mm, 3)
        x_left = round(float(p["x"]) - 0.5 * kw, 3)
        y_top = round(float(p["y"]) + 0.5 * kh, 3)
        for lid in inner_layers:
            nm = f"{p['ref']}_P{p['pad']}_NC_KEEPOUT_L{lid}"
            print(
                f"await eda.pcb_PrimitiveRegion.create({lid}, eda.pcb_MathPolygon.createPolygon("
                f"['R', +({x_left}*MM).toFixed(2), +({y_top}*MM).toFixed(2), +({kw}*MM).toFixed(2), +({kh}*MM).toFixed(2), 0, +(0.4*MM).toFixed(2)]), "
                f"[7], \"{nm}\", 6, false);"
            )
    return 0


def cmd_render_layer(epro_path: str, layer: str, out_png: str, compare_top: str | None = None) -> int:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, FancyBboxPatch, Rectangle

    bd = ra.load_board(epro_path)
    layer_map = {"top": "Top Layer", "bottom": "Bottom Layer", "inner1": "Inner1", "inner2": "Inner2"}
    target_layer = layer_map[layer.lower()]

    xs = [p["x"] for p in bd["pads"]] + [s["x1"] for s in bd["segments"]] + [s["x2"] for s in bd["segments"]]
    ys = [p["y"] for p in bd["pads"]] + [s["y1"] for s in bd["segments"]] + [s["y2"] for s in bd["segments"]]
    minx, maxx = (min(xs) - 5.0, max(xs) + 5.0) if xs else (0.0, 100.0)
    miny, maxy = (min(ys) - 5.0, max(ys) + 5.0) if ys else (0.0, 80.0)

    fig, ax = plt.subplots(figsize=(12.0, 8.2), dpi=180)
    fig.patch.set_facecolor("#0d1117")
    ax.set_facecolor("#0d1117")

    cnt = 0
    for s in bd["segments"]:
        if s["layer"] == target_layer:
            cnt += 1
            col = "#38bdf8" if "REF" in s["net"].upper() else ("#f59e0b" if ra.classify_net(s["net"]) == "POWER" else ("#ef4444" if target_layer == "Top Layer" else "#60a5fa"))
            ax.plot([s["x1"], s["x2"]], [s["y1"], s["y2"]], color=col, linewidth=max(1.2, s["width"] * 4.5), solid_capstyle="round", zorder=4)

    for reg in bd.get("regions", []):
        if reg.get("bbox"):
            x0, y0, x1, y1 = reg["bbox"]
            ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor="none", edgecolor="#22d3ee", linestyle="--", linewidth=1.0, zorder=2))

    for p in bd["pads"]:
        if p["type"] == "THT" or p["layer"] in ("ALL", target_layer):
            if p["type"] == "THT":
                rad = max(p["w"], p["h"], p["hole"]) / 2.0
                ax.add_patch(Circle((p["x"], p["y"]), rad, facecolor="#94a3b8" if p["w"] > p["hole"] + 0.05 else "#0d1117", edgecolor="#cbd5e1", linewidth=0.6, zorder=5))
                if p["hole"] > 0:
                    ax.add_patch(Circle((p["x"], p["y"]), p["hole"] / 2.0, facecolor="#0d1117", edgecolor="none", zorder=6))
            else:
                ax.add_patch(Rectangle((p["x"] - p["w"] / 2.0, p["y"] - p["h"] / 2.0), p["w"], p["h"], facecolor="#dc2626" if target_layer == "Top Layer" else "#2563eb", edgecolor="#fca5a5", linewidth=0.3, zorder=3))

    for v in bd["vias"]:
        is_gnd = ra.classify_net(v["net"]) == "GND"
        ax.add_patch(Circle((v["x"], v["y"]), v["diameter"] / 2.0, facecolor="#475569" if is_gnd else "#facc15", edgecolor="none", zorder=6))
        ax.add_patch(Circle((v["x"], v["y"]), v["hole"] / 2.0, facecolor="#0d1117", edgecolor="none", zorder=7))

    ax.set_xlim(minx, maxx)
    ax.set_ylim(miny, maxy)
    ax.set_aspect("equal")
    ax.set_title(f"{os.path.basename(epro_path)} — {target_layer} Dedicated Copper View ({cnt} segs, {len(bd['vias'])} vias)", color="#f8fafc", fontsize=10.5, fontweight="bold", pad=10)
    ax.tick_params(colors="#94a3b8", labelsize=8)
    for sp in ax.spines.values():
        sp.set_color("#334155")
    plt.tight_layout(pad=1.0)
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    plt.savefig(out_png, dpi=180, facecolor=fig.get_facecolor())
    plt.close(fig)

    out_sha = sha256_file(out_png)
    print(f"[RENDER-LAYER] Saved {out_png} ({target_layer}, {cnt} segs, sha256={out_sha[:12]})")
    if compare_top and os.path.isfile(compare_top):
        top_sha = sha256_file(compare_top)
        if out_sha == top_sha:
            print("[ERROR] Rendered bottom image is byte-identical to Top image!", file=sys.stderr)
            return 1
        print(f"  Verified distinct from {os.path.basename(compare_top)} (top_sha={top_sha[:12]} != out_sha={out_sha[:12]})")
    return 0


def cmd_preflight(board_path: str, min_clr_mm: float = 0.145, as_json: bool = False) -> int:
    bd = ra.load_board(board_path)
    pf = ra.preflight_clearance_check(bd, min_clr_mm=min_clr_mm)
    pt = ra.audit_smd_passthrough(bd)
    pf["smd_foreign_passthroughs"] = len(pt)
    pf["smd_passthrough_samples"] = pt[:15]
    if as_json:
        print(json.dumps(pf, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if pf["passed"] else "FAIL"
        print(
            f"[PREFLIGHT {status}] {os.path.basename(board_path)} (min_clr={min_clr_mm}mm) | "
            f"ClearanceViols={pf['clearance_violations']} | Non45={pf['non_45_segments']} | "
            f"ForeignSMDPassthrough={len(pt)}"
        )
        for v in pf["violations"][:12]:
            print(f"  [CLR] {v['kind']} ({v['layer']}): {v['a']} vs {v['b']} clr={v['clr_mm']}mm @{v['at']}")
        for n45 in pf["non_45_samples"][:8]:
            print(f"  [NON45] {n45['net']} ({n45['layer']}) ang={n45['angle_deg']}deg {n45['p1']}->{n45['p2']}")
        for h in pt[:8]:
            print(f"  [RT-33] {h['ref']} ({h['layer']}): foreign net {h['net']} passes {h['center_dist_mm']}mm from center @{h['at_mm']}")
    return 0 if pf["passed"] else 1


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="EasyEDA Pro v4.5 reusable workflow helper")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("audit-all", help="Run unified SCH + PLACE + ROUTE + AESTH + POWER + ARCH + DFA signoff gate")
    p1.add_argument("board", help="Path to .epro2 or .epru")
    p1.add_argument("--pcb-board", default=None, help="Optional board.json for SCH-PARITY-001")
    p1.add_argument("--min-place-score", type=float, default=75.0, help="Minimum floorplan placement score (default 75, commercial target 85)")
    p1.add_argument("--strict-commercial", action="store_true", help="Enforce commercial >=85 PLACE/AESTH/POWER, >=88 Composite, 0 FE digital crossings, 100% ESD first-in-line")
    p1.add_argument("--json", action="store_true")

    p2 = sub.add_parser("plan-nc-keepouts", help="Generate EasyEDA Pro NO_POURS JS for plated NC TH pads")
    p2.add_argument("board", help="Path to .epro2 or .epru")
    p2.add_argument("--margin-mm", type=float, default=0.8)

    p3 = sub.add_parser("render-layer", help="Render independent copper layer verification PNG from .epro2/.epru")
    p3.add_argument("board", help="Path to .epro2 or .epru")
    p3.add_argument("--layer", choices=["top", "bottom", "inner1", "inner2"], default="bottom")
    p3.add_argument("--out", required=True, help="Output PNG path")
    p3.add_argument("--compare-top", default=None, help="Optional Top PNG to verify distinct SHA-256")

    p4 = sub.add_parser("preflight", help="Fast offline geometric copper-clearance, non-45 deg & foreign SMD passthrough preflight check")
    p4.add_argument("board", help="Path to .epro2, .epru, .kicad_pcb, or board.json")
    p4.add_argument("--min-clr-mm", type=float, default=0.145, help="Minimum copper edge-to-edge clearance in mm (default 0.145)")
    p4.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "audit-all":
        return cmd_audit_all(args.board, args.pcb_board, args.json, args.min_place_score, args.strict_commercial)
    if args.cmd == "plan-nc-keepouts":
        return cmd_plan_nc_keepouts(args.board, args.margin_mm)
    if args.cmd == "render-layer":
        return cmd_render_layer(args.board, args.layer, args.out, args.compare_top)
    if args.cmd == "preflight":
        return cmd_preflight(args.board, args.min_clr_mm, args.json)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
