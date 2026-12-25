#!/usr/bin/env python3
"""Validate rules/pcb-design-rules.json schema, IDs, severity, evidence levels, and entrypoints."""
import json
import os
import re
import sys

ALLOWED_SEVERITIES = {"P0_BLOCK", "P1_GATE", "P2_ADVISORY"}
ALLOWED_STATUSES = {"verified", "conditional", "provisional", "blocked_until_context"}
ALLOWED_EVIDENCE = {"standard", "vendor_evm", "measured_pcb", "eda_doc", "heuristic"}
REQUIRED_FIELDS = {
    "id", "domain", "title", "severity", "status",
    "evidence_level", "source_refs", "quantitative_gate", "rationale"
}


def validate_rules_file(rules_path: str) -> list:
    errors = []
    if not os.path.isfile(rules_path):
        return [f"Rules file not found: {rules_path}"]
    try:
        with open(rules_path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        return [f"Invalid JSON: {exc}"]

    for key in ("schema_version", "skill_version", "source_priority", "rules"):
        if key not in data:
            errors.append(f"Missing top-level field: {key}")
    rules = data.get("rules", [])
    if not isinstance(rules, list) or not rules:
        errors.append("'rules' must be a non-empty list")
        return errors

    skill_root = os.path.dirname(os.path.dirname(os.path.abspath(rules_path)))
    seen_ids = set()
    for idx, rule in enumerate(rules):
        rid = rule.get("id", f"<index:{idx}>")
        missing = REQUIRED_FIELDS - set(rule.keys())
        if missing:
            errors.append(f"{rid}: missing required fields {sorted(missing)}")
        if not re.match(r"^[A-Z0-9]+-[A-Z0-9]+-\d{3}$", str(rid)):
            errors.append(f"{rid}: invalid rule ID format (expected XXX-YYY-000)")
        if rid in seen_ids:
            errors.append(f"{rid}: duplicate rule ID")
        seen_ids.add(rid)
        if rule.get("severity") not in ALLOWED_SEVERITIES:
            errors.append(f"{rid}: invalid severity '{rule.get('severity')}'")
        if rule.get("status") not in ALLOWED_STATUSES:
            errors.append(f"{rid}: invalid status '{rule.get('status')}'")
        if rule.get("evidence_level") not in ALLOWED_EVIDENCE:
            errors.append(f"{rid}: invalid evidence_level '{rule.get('evidence_level')}'")
        if not isinstance(rule.get("source_refs"), list) or not rule["source_refs"]:
            errors.append(f"{rid}: source_refs must be a non-empty list")
        if not isinstance(rule.get("quantitative_gate"), dict) or not rule["quantitative_gate"]:
            errors.append(f"{rid}: quantitative_gate must be a non-empty object")
        ep = rule.get("check_entrypoint")
        if ep:
            script_rel = ep.split()[0]
            if not os.path.isfile(os.path.join(skill_root, script_rel)):
                errors.append(f"{rid}: check_entrypoint not found: {script_rel}")
    return errors


def main():
    default_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "rules",
        "pcb-design-rules.json",
    )
    target = sys.argv[1] if len(sys.argv) > 1 else default_path
    errs = validate_rules_file(target)
    if errs:
        for e in errs:
            print(f"[FAIL] {e}", file=sys.stderr)
        sys.exit(1)
    data = json.load(open(target, encoding="utf-8"))
    print(
        f"RULES VALIDATED OK: {len(data['rules'])} rules "
        f"(schema {data['schema_version']}, skill {data['skill_version']})"
    )


if __name__ == "__main__":
    main()
