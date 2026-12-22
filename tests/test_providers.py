"""Any agent can be connected: provider presets, OpenAI-compatible servers, and your own class.
No keys or network needed: the OpenAI-compatible adapter runs against a local mock server."""
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sentinel.config import AgentConfig  # noqa: E402
from sentinel.pipeline import Investigation  # noqa: E402
from sentinel.playbooks import PlaybookRegistry  # noqa: E402
from sentinel.reasoning import providers  # noqa: E402

REG = PlaybookRegistry.load()
BUNDLE = ROOT / "incidents" / "INC-2002"


class ProviderSelection(unittest.TestCase):
    def test_plugin_agent_runs_through_the_gateway(self):
        cfg = AgentConfig.load(mode="llm", provider="examples.agents.my_agent:MyAgent")
        agent = providers.create(cfg)
        self.assertIsNone(agent.preflight())
        pkg = Investigation(BUNDLE, cfg, REG, llm=agent).run()
        self.assertEqual(pkg["agent"]["mode"], "llm")
        self.assertEqual(pkg["agent"]["provider"], "example:my_agent")
        self.assertEqual(pkg["status"], "PENDING_HUMAN_APPROVAL")
        self.assertFalse(pkg["guardrails"]["grounding"]["unsupported_claims"])
        offline = Investigation(BUNDLE, AgentConfig.load(mode="offline"), REG).run()
        self.assertEqual(pkg["diagnosis"]["root_cause"]["component"], offline["diagnosis"]["root_cause"]["component"])

    def test_plugin_errors_are_clear(self):
        for prov, needle in (("no.such.module:Agent", "cannot load"),
                             ("examples.agents.my_agent:Nope", "cannot load"),
                             ("sentinel.config:AgentConfig", "lacks"),
                             ("bogus", "unknown provider")):
            with self.subTest(prov=prov), self.assertRaises(providers.ProviderError) as cm:
                providers.create(AgentConfig.load(mode="llm", provider=prov))
            self.assertIn(needle, str(cm.exception))

    def test_presets_require_a_model_and_a_key(self):
        with self.assertRaises(providers.ProviderError) as cm:
            providers.create(AgentConfig.load(mode="llm", provider="openai"))
        self.assertIn("--model", str(cm.exception))
        import os
        old = os.environ.pop("OPENAI_API_KEY", None)
        try:
            with self.assertRaises(providers.ProviderError) as cm:
                providers.create(AgentConfig.load(mode="llm", provider="openai", model="some-model"))
            self.assertIn("OPENAI_API_KEY", str(cm.exception))
        finally:
            if old is not None:
                os.environ["OPENAI_API_KEY"] = old
        # local servers need no key
        agent = providers.create(AgentConfig.load(mode="llm", provider="ollama", model="some-model"))
        self.assertEqual(agent.base_url, "http://localhost:11434/v1")
        with self.assertRaises(providers.ProviderError):
            providers.create(AgentConfig.load(mode="llm", provider="openai-compatible", model="m"))  # no base_url

    def test_unreachable_server_falls_back_to_offline_quickly(self):
        from sentinel.cli import make_llm
        cfg = AgentConfig.load(mode="auto", provider="openai-compatible", base_url="http://127.0.0.1:9/v1",
                               model="m", llm_max_retries=0)
        t0 = time.monotonic()
        self.assertIsNone(make_llm(cfg, quiet=True))
        self.assertLess(time.monotonic() - t0, 20)
        with self.assertRaises(SystemExit):
            make_llm(AgentConfig.load(mode="llm", provider="openai-compatible", base_url="http://127.0.0.1:9/v1",
                                      model="m", llm_max_retries=0), quiet=True)


class OpenAICompatibleContract(unittest.TestCase):
    """The adapter against a mock Chat Completions server: contract checked, every scenario safe."""

    @classmethod
    def setUpClass(cls):
        cls.offline = Investigation(BUNDLE, AgentConfig.load(mode="offline"), REG).run()

    def test_all_scenarios(self):
        from sentinel.devtools.mock_openai import SCENARIOS
        from sentinel.devtools.selftest import run_openai_scenario
        for s in SCENARIOS:
            with self.subTest(scenario=s):
                r = run_openai_scenario(s, BUNDLE, REG, self.offline)
                self.assertEqual(r["violations"], [])
                self.assertEqual([k for k, v in r["checks"].items() if not v], [])

    def test_validator_rejects_bad_requests(self):
        import json
        import urllib.error
        import urllib.request
        from sentinel.devtools.mock_openai import MockOpenAI
        bad = [
            {"messages": [{"role": "user", "content": "hi"},
                          {"role": "assistant", "content": None, "tool_calls": [
                              {"id": "c1", "type": "function", "function": {"name": "t", "arguments": "{}"}}]},
                          {"role": "user", "content": "next"}]},
            {"messages": [{"role": "user", "content": "hi"}, {"role": "tool", "tool_call_id": "x", "content": "r"}]},
            {"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}]},
        ]
        with MockOpenAI() as api:
            for body in bad:
                body["model"] = "mock-model"
                req = urllib.request.Request(api.url + "/chat/completions", data=json.dumps(body).encode(),
                                             headers={"content-type": "application/json", "authorization": "Bearer k"})
                with self.assertRaises(urllib.error.HTTPError):
                    urllib.request.urlopen(req)


if __name__ == "__main__":
    unittest.main()
