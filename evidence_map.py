#!/usr/bin/env python3
"""Build a deterministic release-evidence report from a spec and test run."""

import argparse
import heapq
import json
from pathlib import Path
import sys


class InvalidInput(ValueError):
    """Input files do not satisfy the documented contract."""


def records(doc, key):
    if not isinstance(doc, dict) or not isinstance(doc.get(key), list):
        raise InvalidInput(f"expected a '{key}' array")
    return doc[key]


def identifier(value, field):
    if not isinstance(value, str) or not value or value.strip() != value:
        raise InvalidInput(f"{field} must be a nonempty string without outer whitespace")
    return value


def revision(value, field):
    if type(value) is not int or value < 1:
        raise InvalidInput(f"{field} must be a positive integer")
    return value


def identifiers(value, field):
    if not isinstance(value, list):
        raise InvalidInput(f"{field} must be an array")
    result = [identifier(item, field) for item in value]
    if len(set(result)) != len(result):
        raise InvalidInput(f"{field} contains duplicates")
    return sorted(result)


def parse_spec(doc):
    result = {}
    for item in records(doc, "requirements"):
        if not isinstance(item, dict):
            raise InvalidInput("each requirement must be an object")
        rid = identifier(item.get("id"), "requirement id")
        if rid in result:
            raise InvalidInput(f"duplicate requirement: {rid}")
        checks = identifiers(item.get("checks"), f"{rid}.checks")
        if not checks:
            raise InvalidInput(f"{rid}.checks cannot be empty")
        required = item.get("required", True)
        if type(required) is not bool:
            raise InvalidInput(f"{rid}.required must be a boolean")
        result[rid] = {
            "revision": revision(item.get("revision"), f"{rid}.revision"),
            "checks": checks,
            "depends_on": identifiers(item.get("depends_on", []), f"{rid}.depends_on"),
            "required": required,
        }
    if not result or not any(item["required"] for item in result.values()):
        raise InvalidInput("spec must specify at least one required requirement")
    return result


def parse_evidence(doc):
    result = {}
    for item in records(doc, "results"):
        if not isinstance(item, dict):
            raise InvalidInput("each result must be an object")
        check = identifier(item.get("check"), "result check")
        observed = revision(item.get("revision"), f"{check}.revision")
        outcome = item.get("outcome")
        if outcome not in ("pass", "fail"):
            raise InvalidInput(f"{check}.outcome must be 'pass' or 'fail'")
        key = (check, observed)
        if key in result:
            raise InvalidInput(f"duplicate evidence for {check} at revision {observed}")
        result[key] = outcome
    return result


def dependency_order(spec):
    children = {rid: [] for rid in spec}
    remaining = {}
    for rid, item in spec.items():
        parents = item["depends_on"]
        remaining[rid] = len(parents)
        for parent in parents:
            if parent not in spec:
                raise InvalidInput(f"{rid} depends on unknown requirement {parent}")
            children[parent].append(rid)
    ready = [rid for rid, count in remaining.items() if count == 0]
    heapq.heapify(ready)
    order = []
    while ready:
        parent = heapq.heappop(ready)
        order.append(parent)
        for child in children[parent]:
            remaining[child] -= 1
            if remaining[child] == 0:
                heapq.heappush(ready, child)
    if len(order) != len(spec):
        unresolved = ", ".join(sorted(set(spec) - set(order)))
        raise InvalidInput(f"dependency cycle prevents resolving: {unresolved}")
    return order


def classify(check, expected, evidence, revisions):
    key = (check, expected)
    if key in evidence:
        state = "covered" if evidence[key] == "pass" else "failed"
    elif any(seen < expected for seen in revisions.get(check, ())):
        state = "stale"
    else:
        state = "missing"
    return {"check": check, "state": state}


def analyze(spec_doc, evidence_doc):
    spec = parse_spec(spec_doc)
    evidence = parse_evidence(evidence_doc)
    revisions = {}
    for check, observed in evidence:
        revisions.setdefault(check, set()).add(observed)
    evaluated = {}
    direct = {}
    for rid in dependency_order(spec):
        req = spec[rid]
        outcomes = [classify(c, req["revision"], evidence, revisions) for c in req["checks"]]
        states = {row["state"] for row in outcomes}
        own = next((s for s in ("failed", "missing", "stale") if s in states), "covered")
        ancestors = set().union(*(direct[p] for p in req["depends_on"]))
        direct[rid] = ancestors | ({rid} if own != "covered" else set())
        evaluated[rid] = {
            "id": rid,
            "required": req["required"],
            "revision": req["revision"],
            "status": "blocked" if ancestors else own,
            "own_status": own,
            "blocked_by": sorted(ancestors),
            "checks": outcomes,
        }
    rows = [evaluated[rid] for rid in sorted(evaluated)]
    not_ready = [row["id"] for row in rows if row["required"] and row["status"] != "covered"]
    consumed = {(c, r["revision"]) for r in spec.values() for c in r["checks"]}
    return {
        "release_ready": not not_ready,
        "not_ready": not_ready,
        "requirements": rows,
        "unused_evidence": [
            {"check": c, "revision": rev} for c, rev in sorted(set(evidence) - consumed)
        ],
    }


def format_text(report):
    lines = ["Release: " + ("READY" if report["release_ready"] else "NOT READY")]
    for row in report["requirements"]:
        tag = "required" if row["required"] else "optional"
        detail = f"  [{tag}, revision {row['revision']}]"
        if row["blocked_by"]:
            detail += f"  (own: {row['own_status']}; blocked by: {', '.join(row['blocked_by'])})"
        lines.append(f"{row['id']}: {row['status']}{detail}")
        lines.extend(f"    {c['check']}: {c['state']}" for c in row["checks"])
    if report["unused_evidence"]:
        lines.append(f"Unused result records: {len(report['unused_evidence'])}")
    return "\n".join(lines)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InvalidInput(f"{path}: {exc}") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path, help="requirement and dependency manifest")
    parser.add_argument("evidence", type=Path, help="test outcome file")
    parser.add_argument("--json", action="store_true", help="emit a machine-readable report")
    args = parser.parse_args(argv)
    try:
        report = analyze(read_json(args.spec), read_json(args.evidence))
    except InvalidInput as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else format_text(report))
    return 0 if report["release_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
