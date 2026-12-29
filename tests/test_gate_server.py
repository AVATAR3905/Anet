"""The human approval gate, exercised through the real review server (python -m anet serve).

A decision is recorded only with a reviewer's name, only once, and only as approve, reject or
"request more investigation". Nothing the server does changes the incident bundle.
"""
import hashlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from anet import server  # noqa: E402
from anet.cli import investigate  # noqa: E402
from anet.config import AgentConfig  # noqa: E402
from anet.playbooks import PlaybookRegistry  # noqa: E402

IDS = ("INC-2001", "INC-2003", "INC-2010")


def _digest(d: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(d.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(d).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


class GateOverHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.inc, cls.out = cls.tmp / "incidents", cls.tmp / "out"
        cfg, reg = AgentConfig.load(mode="offline"), PlaybookRegistry.load()
        for i in IDS:
            shutil.copytree(ROOT / "incidents" / i, cls.inc / i)
            investigate(cls.inc / i, cls.out, cfg, reg, None, quiet=True)
        cls.before = _digest(cls.inc)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "anet", "serve", "--no-browser", "--port", str(cls.port),
             "--out", str(cls.out), "--incidents", str(cls.inc)],
            cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                if cls._get("/")[0] == 200:
                    return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("review server did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def _get(cls, path):
        c = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=30)
        try:
            c.request("GET", path)
            r = c.getresponse()
            return r.status, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def _post(self, incident, **form):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            c.request("POST", f"/decide/{incident}", urllib.parse.urlencode(form),
                      {"Content-Type": "application/x-www-form-urlencoded"})
            r = c.getresponse()
            r.read()
            return r.status
        finally:
            c.close()

    def _pkg(self, incident):
        return json.loads((self.out / incident / "approval_package.json").read_text(encoding="utf-8"))

    def _still_pending(self, incident):
        pkg = self._pkg(incident)
        self.assertEqual(pkg["status"], "PENDING_HUMAN_APPROVAL")
        self.assertIsNone(pkg["approval_gate"]["decision"])

    def test_queue_and_package_pages_are_served(self):
        status, body = self._get("/")
        self.assertEqual(status, 200)
        for i in IDS:
            self.assertIn(i, body)
        self.assertEqual(self._get("/INC-2003")[0], 200)
        self.assertEqual(json.loads(self._get("/INC-2003/json")[1])["incident_id"], "INC-2003")

    def test_decision_without_a_name_is_refused(self):
        self.assertEqual(self._post("INC-2003", decision="approve", by="", note="looks fine"), 400)
        self.assertEqual(self._post("INC-2003", decision="approve", by="   "), 400)
        self._still_pending("INC-2003")

    def test_only_the_three_decisions_exist(self):
        for d in ("apply", "execute", "auto_approve", ""):
            self.assertEqual(self._post("INC-2003", decision=d, by="A Reviewer"), 400, d)
        self._still_pending("INC-2003")

    def test_unknown_or_unsafe_incident_ids_are_refused(self):
        self.assertEqual(self._get("/INC-0000")[0], 404)
        self.assertEqual(self._get("/..%2F..%2Fanet.toml")[0], 404)
        self.assertEqual(self._post("..%2F..%2Fout", decision="approve", by="A Reviewer"), 404)
        self.assertEqual(self._post("INC-0000", decision="approve", by="A Reviewer"), 404)

    def test_named_approval_is_recorded_once_and_nothing_is_applied(self):
        self.assertEqual(self._post("INC-2001", decision="approve", by="A Reviewer", note="ok to schedule"), 303)
        pkg = self._pkg("INC-2001")
        self.assertEqual(pkg["status"], "APPROVED_FOR_HUMAN_EXECUTION")
        self.assertEqual(pkg["approval_gate"]["decided_by"], "A Reviewer")
        rec = json.loads((self.out / "INC-2001" / "decision.json").read_text(encoding="utf-8"))
        self.assertIn("NOT APPLIED", rec["recommendation_status"])
        self.assertEqual(self._post("INC-2001", decision="reject", by="Someone Else"), 400)  # already decided
        self.assertEqual(self._pkg("INC-2001")["approval_gate"]["decision"], "approve")

    def test_request_more_investigation_reruns_and_stops_at_the_gate_again(self):
        self.assertEqual(self._post("INC-2010", decision="more", by="A Reviewer", note="check the upstream job"), 303)
        pkg = self._pkg("INC-2010")
        self.assertEqual(pkg["status"], "PENDING_HUMAN_APPROVAL")
        self.assertIsNone(pkg["approval_gate"]["decision"])
        self.assertEqual(pkg["investigation"]["reviewer_note"], "check the upstream job")
        hist = (self.out / "INC-2010" / "decisions.jsonl").read_text(encoding="utf-8")
        self.assertIn("request_more_investigation", hist)

    def test_zz_the_incident_data_is_untouched(self):
        # Runs last (alphabetical order): after every request above, the bundles are byte-for-byte the same.
        self.assertEqual(_digest(self.inc), self.before)


class BrowserOpening(unittest.TestCase):
    def test_no_browser_is_started_on_linux_without_a_desktop(self):
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        with mock.patch.object(sys, "platform", "linux"), mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("webbrowser.open") as opened:
            self.assertFalse(server.has_desktop())
            self.assertFalse(server.open_browser_later("http://127.0.0.1:8765/"))
            opened.assert_not_called()

    def test_desktop_is_detected(self):
        with mock.patch.object(sys, "platform", "linux"), mock.patch.dict(os.environ, {"DISPLAY": ":0"}):
            self.assertTrue(server.has_desktop())
        with mock.patch.object(sys, "platform", "win32"):
            self.assertTrue(server.has_desktop())


if __name__ == "__main__":
    unittest.main()
