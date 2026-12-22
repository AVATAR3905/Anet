"""An external agent connects over MCP (stdio), investigates with read-only tools and submits a
diagnosis; the result is an approval package that still waits for a human."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class McpClient:
    def __init__(self, bundle: str, out: Path):
        self.p = subprocess.Popen([sys.executable, "-m", "sentinel", "mcp", "--bundle", str(ROOT / "incidents" / bundle),
                                   "--out", str(out)], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        self.n = 0

    def send(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        self.p.stdin.write((json.dumps(msg) + "\n").encode())
        self.p.stdin.flush()
        if notify:
            return None
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("server closed: " + self.p.stderr.read().decode()[-2000:])
        resp = json.loads(line)
        assert resp.get("id") == self.n, resp
        return resp

    def call(self, name, args=None):
        return self.send("tools/call", {"name": name, "arguments": args or {}})["result"]

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=60)
        self.p.stdout.close()
        self.p.stderr.close()


class McpServer(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def test_external_agent_full_session(self):
        c = McpClient("INC-2002", self.out)
        try:
            init = c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "test-agent", "version": "1"}})["result"]
            self.assertEqual(init["protocolVersion"], "2025-06-18")
            self.assertIn("tools", init["capabilities"])
            c.send("notifications/initialized", notify=True)
            self.assertEqual(c.send("ping")["result"], {})
            tools = {t["name"]: t for t in c.send("tools/list")["result"]["tools"]}
            self.assertIn("get_brief", tools)
            self.assertIn("submit_diagnosis", tools)
            self.assertTrue(all(t["inputSchema"]["type"] == "object" for t in tools.values()))
            self.assertFalse([n for n in tools if any(w in n for w in ("restart", "delete", "apply", "write", "update"))])

            brief = c.call("get_brief")["content"][0]["text"]
            self.assertIn("Incident brief", brief)
            res = c.call("search_logs", {"min_level": "ERROR", "limit": 5})
            self.assertFalse(res["isError"])
            text = res["content"][0]["text"]
            self.assertIn("<untrusted_data", text)
            eid = text.split('evidence_id="')[1].split('"')[0]

            blocked = c.call("restart_job", {"job": "x"})          # a write: refused and counted
            self.assertTrue(blocked["isError"])
            self.assertIn("read-only", blocked["content"][0]["text"])
            self.assertEqual(c.send("no/such/method")["error"]["code"], -32601)

            sub = c.call("submit_diagnosis", {
                "verdict": "incident", "failure_class": "auth_permission_connectivity",
                "root_cause_statement": "IAM change removed the loader's permission",
                "root_cause_component": "made.up.component", "root_cause_change_id": "",
                "root_cause_evidence": [eid, "E-999"], "causal_chain": [], "claims": [],
                "rival_hypothesis_assessment": "", "confidence": 0.9, "agrees_with_prior": True,
                "missing_evidence": [], "recommendation_notes": "", "injection_attempts_noticed": [], "narrative": ""})
            msg = sub["content"][0]["text"]
            self.assertIn("PENDING_HUMAN_APPROVAL", msg)
            self.assertIn("E-999", msg)                 # reported as dropped
            self.assertIn("root_cause_component", msg)  # invented component dropped

            result = json.loads(c.call("get_result")["content"][0]["text"])
            self.assertEqual(result["status"], "PENDING_HUMAN_APPROVAL")
        finally:
            c.close()
        pkg = json.loads((self.out / "INC-2002" / "approval_package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["status"], "PENDING_HUMAN_APPROVAL")
        self.assertEqual(pkg["agent"]["provider"], "mcp")
        self.assertIn("test-agent", pkg["agent"]["model"])
        self.assertGreaterEqual(pkg["usage"]["blocked_write_attempts"], 1)
        self.assertNotEqual(pkg["diagnosis"]["root_cause"]["component"], "made.up.component")
        self.assertNotIn("E-999", pkg["diagnosis"]["root_cause"]["evidence"])
        decl = json.loads((self.out / "usage_declaration.json").read_text(encoding="utf-8"))
        self.assertTrue(any("MCP" in s for s in decl["external_services"]))

    def test_disconnect_before_submit_falls_back(self):
        c = McpClient("INC-2005", self.out)
        c.send("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "x"}})
        c.close()
        pkg = json.loads((self.out / "INC-2005" / "approval_package.json").read_text(encoding="utf-8"))
        self.assertTrue(pkg["agent"]["mode"].startswith("llm-fallback-offline"))
        self.assertEqual(pkg["status"], "PENDING_HUMAN_APPROVAL")


if __name__ == "__main__":
    unittest.main()
