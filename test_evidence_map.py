"""Unit and end-to-end checks for the release gate."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import evidence_map as em

ROOT = Path(__file__).resolve().parent


def req(rid, *parents, required=True, revision=2):
    return {
        "id": rid, "revision": revision, "checks": [rid + "-check"],
        "depends_on": list(parents), "required": required,
    }


def result(rid, outcome="pass", revision=2):
    return {"check": rid + "-check", "revision": revision, "outcome": outcome}


def analyze(requirements, results):
    return em.analyze({"requirements": requirements}, {"results": results})


class EvidenceTests(unittest.TestCase):
    def test_duplicate_records_are_rejected(self):
        with self.assertRaisesRegex(em.InvalidInput, "duplicate evidence"):
            analyze([req("a")], [result("a"), result("a", "fail")])

    def test_optional_missing_does_not_block(self):
        rows = analyze([req("a"), req("b", required=False)], [result("a")])
        self.assertTrue(rows["release_ready"])
        self.assertEqual(rows["requirements"][1]["status"], "missing")

    def test_optional_requirement_blocks_required_dependent(self):
        rows = analyze([req("a", "b"), req("b", required=False)], [result("a")])
        self.assertFalse(rows["release_ready"])
        self.assertEqual(rows["requirements"][0]["blocked_by"], ["b"])

    def test_diamond_dedupes_root_blockers(self):
        spec = [req("d", "b", "c"), req("c", "a"), req("a"), req("b", "a")]
        rows = analyze(spec, [result(x) for x in ("b", "c", "d")])["requirements"]
        self.assertEqual(rows[-1]["blocked_by"], ["a"])
        self.assertEqual(rows[-1]["own_status"], "covered")

    def test_blocked_item_can_have_own_failure(self):
        rows = analyze([req("c", "b"), req("b", "a"), req("a")], [
            result("b", "fail"), result("c"),
        ])["requirements"]
        self.assertEqual(rows[1]["own_status"], "failed")
        self.assertEqual(rows[2]["blocked_by"], ["a", "b"])

    def test_stale_result_does_not_satisfy_new_revision(self):
        row = analyze([req("a")], [result("a", revision=1)])["requirements"][0]
        self.assertEqual(row["status"], "stale")

    def test_future_evidence_is_unused(self):
        report = analyze([req("a")], [result("a", revision=3)])
        self.assertEqual(report["requirements"][0]["status"], "missing")
        self.assertEqual(report["unused_evidence"], [{"check": "a-check", "revision": 3}])

    def test_current_failure_beats_a_prior_pass(self):
        row = analyze([req("a")], [result("a", revision=1), result("a", "fail")])
        self.assertEqual(row["requirements"][0]["status"], "failed")

    def test_cycle_or_unknown_ref_is_rejected(self):
        with self.assertRaisesRegex(em.InvalidInput, "cycle"):
            analyze([req("a", "b"), req("b", "a")], [])
        with self.assertRaisesRegex(em.InvalidInput, "unknown"):
            analyze([req("a", "b")], [])

    def test_order_is_deterministic(self):
        spec = [req("a", "b", "c"), req("b"), req("c")]
        results = [result("a"), result("b", "fail")]
        self.assertEqual(analyze(spec, results), analyze(spec[::-1], results[::-1]))

    def test_empty_gate_spec_is_rejected(self):
        with self.assertRaisesRegex(em.InvalidInput, "at least one required"):
            analyze([req("a", required=False)], [])

    def test_cli_before_and_after(self):
        for name, status in (("before", 1), ("after", 0)):
            run = subprocess.run([sys.executable, str(ROOT / "evidence_map.py"),
                                  str(ROOT / "examples/spec.json"),
                                  str(ROOT / f"examples/{name}.json"), "--json"],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, status, run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["release_ready"], status == 0)
            if status:
                last = next(r for r in report["requirements"] if r["id"] == "REPORT-DELIVERY")
                self.assertEqual(last["blocked_by"], ["CSV-EXPORT"])

    def test_cli_reports_malformed_json_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "bad.json"
            bad.write_text("{", encoding="utf-8")
            run = subprocess.run([sys.executable, str(ROOT / "evidence_map.py"), str(bad), str(bad)],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 2)
            self.assertIn("Input error", run.stderr)


if __name__ == "__main__":
    unittest.main()
