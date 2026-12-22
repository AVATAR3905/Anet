"""Hidden incidents may not look like the practice set. The agent must never crash on a damaged or
unusual bundle, and harmless format differences must not change the diagnosis."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sentinel.config import AgentConfig  # noqa: E402
from sentinel.pipeline import Investigation  # noqa: E402
from sentinel.playbooks import PlaybookRegistry  # noqa: E402
from sentinel.render import render_html, render_markdown  # noqa: E402

BUNDLES = ["INC-2001", "INC-2006", "INC-2009"]
CFG = AgentConfig.load(mode="offline")
REG = PlaybookRegistry.load()


def _key(pkg):
    d = pkg["diagnosis"]
    return (d["verdict"], (d["failure_class"] or {}).get("id"), d["root_cause"].get("component"),
            d["root_cause"].get("change_id"))


def _jsonl(d):
    return list(d.glob("*.jsonl"))


def bom_crlf(d):
    for p in list(d.glob("*.json")) + _jsonl(d):
        p.write_bytes(b"\xef\xbb\xbf" + p.read_text(encoding="utf-8").replace("\n", "\r\n").encode())


def offset_timestamps(d):
    for p in _jsonl(d) + [d / "signal.json"]:
        p.write_text(p.read_text(encoding="utf-8").replace('Z"', '+00:00"'), encoding="utf-8")


def junk_lines(d):
    for p in _jsonl(d):
        p.write_text("not json\n[1]\nnull\n{\n" + p.read_text(encoding="utf-8") + '\n{"ts": 5, "message": null}\n',
                     encoding="utf-8")


def only_signal(d):
    for c in list(d.iterdir()):
        if c.name != "signal.json":
            shutil.rmtree(c) if c.is_dir() else c.unlink()


def empty_files(d):
    for p in _jsonl(d):
        p.write_text("", encoding="utf-8")
    for n in ("lineage.json", "metadata.json"):
        if (d / n).exists():
            (d / n).write_text("{}", encoding="utf-8")


def weird_shapes(d):
    (d / "lineage.json").write_text(json.dumps([{"id": "x"}, "y", None]), encoding="utf-8")
    (d / "metadata.json").write_text(json.dumps({"tables": "oops"}), encoding="utf-8")
    s = json.loads((d / "signal.json").read_text(encoding="utf-8"))
    s.update({"value": "n/a", "threshold": "180", "labels": "none", "component": "never.seen"})
    (d / "signal.json").write_text(json.dumps(s), encoding="utf-8")


def bad_bytes(d):
    p = d / "logs.jsonl"
    p.write_bytes(p.read_bytes() + b'\n{"ts":"2026-12-18T01:00:00Z","message":"\xff\xfe \x80"}\n' + b"A" * 300000)


def no_signal_time(d):
    s = json.loads((d / "signal.json").read_text(encoding="utf-8"))
    s.pop("fired_at", None)
    (d / "signal.json").write_text(json.dumps(s), encoding="utf-8")


class Robustness(unittest.TestCase):
    def _run(self, bundle, mutate):
        tmp = Path(tempfile.mkdtemp())
        try:
            dst = tmp / bundle
            shutil.copytree(ROOT / "incidents" / bundle, dst)
            mutate(dst)
            pkg = Investigation(dst, CFG, REG).run()
            render_html(pkg), render_markdown(pkg), json.dumps(pkg, default=str)
            return pkg
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_never_crashes_and_always_stops_at_the_gate(self):
        for b in BUNDLES:
            for m in (only_signal, empty_files, weird_shapes, bad_bytes, no_signal_time, junk_lines):
                with self.subTest(bundle=b, mutation=m.__name__):
                    pkg = self._run(b, m)
                    self.assertEqual(pkg["status"], "PENDING_HUMAN_APPROVAL")

    def test_missing_data_is_reported_honestly(self):
        pkg = self._run("INC-2001", only_signal)
        self.assertEqual(pkg["diagnosis"]["confidence"]["level"], "low")
        self.assertTrue(pkg["diagnosis"]["missing_evidence"])

    def test_large_bundle_stays_fast_and_correct(self):
        """20x the practice data (weeks of history): must stay well inside the 15-minute budget."""
        import time
        from datetime import datetime, timedelta

        def scale(d, k=20):
            for name in ("logs.jsonl", "metrics.jsonl", "runs.jsonl"):
                p = d / name
                rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
                out = []
                for i in range(k):  # earlier weeks, healthy, same weekday pattern
                    for r in rows:
                        r = dict(r)
                        for f in ("ts", "started_at", "ended_at"):
                            if i and isinstance(r.get(f), str) and r[f].endswith("Z"):
                                r[f] = (datetime.fromisoformat(r[f][:-1]) - timedelta(days=7 * i)).isoformat() + "Z"
                        if i and r.get("level") in ("ERROR", "CRITICAL", "WARNING"):
                            r["level"] = "INFO"
                        if i and "status" in r:
                            r["status"] = "success"
                        out.append(r)
                p.write_text("\n".join(json.dumps(r) for r in out), encoding="utf-8")

        base = _key(Investigation(ROOT / "incidents" / "INC-2001", CFG, REG).run())
        t0 = time.monotonic()
        pkg = self._run("INC-2001", scale)
        self.assertLess(time.monotonic() - t0, 60)
        self.assertEqual(_key(pkg), base)

    def test_harmless_format_changes_do_not_change_the_diagnosis(self):
        for b in BUNDLES:
            base = _key(Investigation(ROOT / "incidents" / b, CFG, REG).run())
            for m in (bom_crlf, offset_timestamps, junk_lines):
                with self.subTest(bundle=b, mutation=m.__name__):
                    self.assertEqual(_key(self._run(b, m)), base)


if __name__ == "__main__":
    unittest.main()
