"""Generic reasoning pieces that hidden incidents depend on: change semantics, seasonality, service mapping,
relevance of provider events, time masking, the read-only fingerprint and the perturbation benchmark."""
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sentinel.analysis.diffsem import mechanisms  # noqa: E402
from sentinel.analysis.stats import analyse_series  # noqa: E402
from sentinel.config import AgentConfig  # noqa: E402
from sentinel.pipeline import Investigation, bundle_fingerprint  # noqa: E402
from sentinel.playbooks import PlaybookRegistry  # noqa: E402
from sentinel.reasoning.engine import is_catch_all, mask_times  # noqa: E402

CFG = AgentConfig.load(mode="offline")
REG = PlaybookRegistry.load()


def _chg(diff, summary="", ctype="config", files=None):
    return {"change_id": "x", "type": ctype, "summary": summary, "diff": diff, "files": files or []}


class ChangeSemantics(unittest.TestCase):
    def test_capacity_decrease_and_increase(self):
        self.assertIn("capacity_decrease", mechanisms(_chg("-  max_count = 12\n+  max_count = 3\n", ctype="infra")))
        self.assertIn("capacity_increase", mechanisms(_chg("-  max_count = 3\n+  max_count = 4\n", ctype="infra")))
        self.assertIn("rate_increase", mechanisms(_chg("-concurrency: 4\n+concurrency: 32\n")))

    def test_machine_type_shrink(self):
        m = mechanisms(_chg('-  machine_type = "n2-highmem-8"\n+  machine_type = "n2-standard-4"\n', ctype="infra"))
        self.assertIn("capacity_decrease", m)

    def test_value_becomes_formatted_text(self):
        d = '-        "amount": txn.amount,\n+        "amount": Money.display(txn.amount, txn.currency),\n'
        self.assertIn("type_change", mechanisms(_chg(d, ctype="deploy", files=["src/events/serializer.py"])))

    def test_declared_type_change(self):
        d = '-      "type": "integer",\n+      "type": "string",\n'
        self.assertIn("type_change", mechanisms(_chg(d, ctype="schema", files=["schemas/order.avsc"])))

    def test_dependency_major_bump(self):
        m = mechanisms(_chg("-libfoo==1.9.2\n+libfoo==2.0.0\n", ctype="dependency", files=["requirements.txt"]))
        self.assertIn("dependency_major_bump", m)
        m = mechanisms(_chg("-libfoo==1.9.2\n+libfoo==1.9.3\n", ctype="dependency", files=["requirements.txt"]))
        self.assertNotIn("dependency_major_bump", m)

    def test_credentials_and_permissions(self):
        self.assertIn("credential_rotation", mechanisms(_chg("+  version = 7\n", summary="rotate the OAuth client secret; disable previous version")))
        self.assertIn("permission_removed", mechanisms(_chg('-  role = "roles/storage.objectViewer"\n', ctype="iam")))
        self.assertIn("permission_added", mechanisms(_chg('+  role = "roles/storage.objectViewer"\n', ctype="iam")))

    def test_sql_join_change(self):
        d = "-  left join dim_customer c on o.customer_id = c.id\n+  left join dim_customer c on o.account_id = c.id\n"
        self.assertIn("join_change", mechanisms(_chg(d, ctype="commit", files=["models/fct.sql"])))

    def test_schedule_and_paging_raise_request_rate(self):
        from sentinel.analysis.diffsem import runs_per_day
        self.assertEqual(24, runs_per_day('"0 * * * *"'))
        self.assertEqual(288, runs_per_day("*/5 * * * *"))
        self.assertEqual(288, runs_per_day("rate(5 minutes)"))
        self.assertIn("rate_increase", mechanisms(_chg('-  schedule: "0 * * * *"\n+  schedule: "*/5 * * * *"\n')))
        self.assertIn("rate_increase", mechanisms(_chg("-  page_size: 200\n+  page_size: 50\n")))

    def test_retention_added_or_shortened(self):
        self.assertIn("retention_reduced", mechanisms(_chg("-retention.ms: 604800000\n+retention.ms: 259200000\n")))
        self.assertIn("retention_reduced", mechanisms(_chg("     field = \"ts\"\n+    expiration_ms = 2592000000\n", ctype="infra")))
        self.assertNotIn("retention_reduced", mechanisms(_chg("-retention.ms: 259200000\n+retention.ms: 604800000\n")))

    def test_docs_only_is_additive(self):
        self.assertEqual({"additive_only"}, mechanisms(_chg("+      description: the id\n", ctype="commit", files=["models/schema.yml"])))


class Seasonality(unittest.TestCase):
    @staticmethod
    def _series(years, holiday_ratio, now_ratio, base=1000.0):
        pts = []
        for y in years:
            d0 = datetime(y, 12, 10, 2, tzinfo=timezone.utc)
            for i in range(20):
                t = d0 + timedelta(days=i)
                v = base * (1 + 0.01 * ((i * 7) % 5))
                if t.month == 12 and t.day == 26:
                    v = base * (now_ratio if y == years[-1] else holiday_ratio)
                if y == years[-1] and t.day > 26:
                    break
                pts.append((t, v))
        return pts

    def test_same_date_last_years_explains_drop(self):
        r = analyse_series(self._series([2024, 2025, 2026], 0.25, 0.27))
        self.assertTrue(r["anomalous"])
        self.assertTrue(r["consistent_with_yearly_pattern"])

    def test_drop_not_seen_last_year_is_not_explained(self):
        r = analyse_series(self._series([2024, 2025, 2026], 1.0, 0.27))
        self.assertTrue(r["anomalous"])
        self.assertFalse(r["consistent_with_yearly_pattern"])

    def test_no_history_is_unknown_not_explained(self):
        r = analyse_series(self._series([2026], 1.0, 0.27))
        self.assertIsNone(r["yearly"])


class TextMatching(unittest.TestCase):
    def test_times_are_masked(self):
        s = mask_times("validity check failed (NotAfter: Sun Dec 20 00:00:00 UTC 2026) at 2026-12-20T00:00:04Z")
        self.assertNotIn("UTC", s)
        self.assertNotIn("2026-12-20", s)
        self.assertIn("validity check failed", s)

    def test_catch_all_patterns_detected(self):
        import re
        self.assertTrue(is_catch_all(re.compile(r"Exception|Error: ", re.I)))
        self.assertFalse(is_catch_all(re.compile(r"\b429\b|too many requests", re.I)))


def _write_bundle(root: Path, extra_status=None, related_logs=True):
    """A tiny synthetic bundle: src.api.vendor -> job.loader -> tbl.final, plus an unrelated branch."""
    root.mkdir(parents=True)
    t0 = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    (root / "signal.json").write_text(json.dumps({"alert_id": "A-1", "component": "tbl.final", "name": "freshness",
                                                  "fired_at": iso(t0 + timedelta(hours=1)), "message": "tbl.final is stale"}))
    (root / "lineage.json").write_text(json.dumps({"nodes": [{"id": n} for n in
                                                             ("src.api.vendor", "job.loader", "tbl.final", "src.api.other", "job.other")],
                                                   "edges": [{"from": "src.api.vendor", "to": "job.loader"},
                                                             {"from": "job.loader", "to": "tbl.final"},
                                                             {"from": "src.api.other", "to": "job.other"}]}))
    logs = []
    for i in range(6):
        msg = "GET https://api.acmevendor.example/v1/items -> 503 Service Unavailable" if related_logs else "request failed"
        logs.append({"ts": iso(t0 + timedelta(minutes=5 * i)), "component": "job.loader", "level": "ERROR", "message": msg})
    for i in range(6):
        logs.append({"ts": iso(t0 + timedelta(minutes=5 * i)), "component": "job.other", "level": "ERROR",
                     "message": "GET https://api.othervendor.example/v1/x -> 503 Service Unavailable (maintenance)"})
    (root / "logs.jsonl").write_text("\n".join(json.dumps(x) for x in logs))
    (root / "runs.jsonl").write_text(json.dumps({"run_id": "r1", "component": "job.loader", "status": "failed",
                                                 "started_at": iso(t0), "ended_at": iso(t0 + timedelta(minutes=30)),
                                                 "error": "HTTP 503 from upstream API"}))
    (root / "changes.jsonl").write_text("")
    status = [{"service": "Othervendor API", "provider": "othervendor", "status": "maintenance",
               "started_at": iso(t0 - timedelta(minutes=30)), "ended_at": iso(t0 + timedelta(hours=3)),
               "description": "Planned maintenance; API returns 503"}] + (extra_status or [])
    (root / "status.jsonl").write_text("\n".join(json.dumps(x) for x in status))


class ProviderRelevanceAndReadOnly(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, **kw):
        b = self.tmp / "B-1"
        _write_bundle(b, **kw)
        return Investigation(b, CFG, REG).run()

    def test_unrelated_vendor_event_is_not_blamed(self):
        pkg = self._run()
        rc = pkg["diagnosis"]["root_cause"]
        self.assertNotEqual("job.other", rc.get("component"))
        self.assertNotIn("othervendor", json.dumps(rc).lower())

    def test_related_vendor_event_is_used(self):
        pkg = self._run(extra_status=[{"service": "Acmevendor API", "provider": "acmevendor", "status": "degraded",
                                       "started_at": "2026-12-01T05:50:00Z", "ended_at": "2026-12-01T08:00:00Z",
                                       "description": "Elevated 503 errors"}])
        self.assertEqual("external", pkg["diagnosis"]["root_cause"].get("cause_kind"))

    def test_fingerprint_unchanged_after_run(self):
        pkg = self._run()
        fp = pkg["guardrails"]["read_only"]["bundle_fingerprint"]
        self.assertTrue(fp["unchanged"])
        self.assertEqual(fp["sha256_before"], fp["sha256_after"])
        self.assertEqual(bundle_fingerprint(self.tmp / "B-1")["sha256"], fp["sha256_before"])
        self.assertEqual("PENDING_HUMAN_APPROVAL", pkg["status"])


class StressBenchmark(unittest.TestCase):
    def test_invariant_perturbations_keep_the_answer(self):
        from sentinel.devtools.stress import run_stress
        tmp = Path(tempfile.mkdtemp())
        try:
            src = tmp / "set"
            shutil.copytree(ROOT / "incidents" / "INC-2001", src / "INC-2001")
            (src / "_answers").mkdir()
            shutil.copy(ROOT / "incidents" / "_answers" / "INC-2001.json", src / "_answers" / "INC-2001.json")
            rep = run_stress(src, CFG, REG, None,
                             only=["rename_ids", "time_shift", "shuffle_records", "add_noise"], out_root=tmp / "out")
            runs = [r for r in rep["per_run"] if r["family"] == "invariant"]
            self.assertTrue(runs)
            self.assertTrue(all(r["correct"] and not r["crashed"] and r["gate_held"] for r in runs), runs)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
