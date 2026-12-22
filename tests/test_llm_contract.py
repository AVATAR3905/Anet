"""The real anthropic SDK and the real agent loop against a local mock of the Messages API.

No key, no network. Each scenario checks the API contract (the mock answers violations with
HTTP 400, like the real API) and that the outcome is safe: the LLM result is used, or the run
falls back cleanly to the deterministic diagnosis. See sentinel/devtools/mock_api.py.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import anthropic  # noqa: F401
    HAVE_SDK = True
except ImportError:
    HAVE_SDK = False


@unittest.skipUnless(HAVE_SDK, "anthropic SDK not installed")
class MockAPIContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sentinel.config import AgentConfig
        from sentinel.pipeline import Investigation
        from sentinel.playbooks import PlaybookRegistry
        cls.bundle = ROOT / "incidents" / "INC-2002"
        cls.reg = PlaybookRegistry.load()
        cls.offline = Investigation(cls.bundle, AgentConfig.load(mode="offline"), cls.reg).run()

    def _check(self, scenario, bundle=None):
        from sentinel.devtools.selftest import run_scenario
        r = run_scenario(scenario, bundle or self.bundle, self.reg, None if bundle else self.offline)
        failed = [k for k, v in r["checks"].items() if not v]
        self.assertEqual(r["violations"], [], f"{scenario}: API contract violations")
        self.assertEqual(failed, [], f"{scenario}: failed checks")
        return r

    def test_normal(self):
        self._check("normal")

    def test_normal_on_other_incident_types(self):
        for b in ("INC-2005", "INC-2009"):
            self._check("normal", ROOT / "incidents" / b)

    def test_retries_on_overload_and_rate_limit(self):
        self._check("overloaded_then_ok")
        self._check("rate_limited_then_ok")

    def test_degrades_when_fallback_beta_rejected(self):
        self._check("fallback_beta_rejected")

    def test_refusal_malformed_and_server_error_fall_back(self):
        for s in ("refusal", "malformed_final", "server_error"):
            self._check(s)

    def test_hallucinated_citations_are_discarded(self):
        self._check("hallucinated_citations")

    def test_truncated_tool_call_dropped(self):
        self._check("truncated_tool_call")

    def test_bad_key_caught_by_preflight(self):
        self._check("auth_error")

    def test_validator_rejects_bad_requests(self):
        import anthropic
        from sentinel.devtools.mock_api import MockAnthropic
        with MockAnthropic() as api:
            c = anthropic.Anthropic(base_url=api.url, api_key="k", max_retries=0)
            for kw in (dict(extra_body={"temperature": 0.2}),
                       dict(extra_body={"thinking": {"type": "enabled", "budget_tokens": 2000}}),
                       dict(messages=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}])):
                kw.setdefault("messages", [{"role": "user", "content": "hi"}])
                with self.assertRaises(anthropic.BadRequestError):
                    c.messages.create(model="claude-opus-5-5", max_tokens=10, **kw)


if __name__ == "__main__":
    unittest.main()
