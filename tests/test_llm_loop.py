"""Exercises the LLM investigator loop with a scripted fake client (no network, no credentials).

Checks: tools go through the read-only gateway, write attempts by the model are blocked, the
spotlighted results carry evidence IDs, the structured diagnosis is grounded, and fabricated
quotes are removed and penalised.
"""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import anthropic  # noqa: F401
    HAVE_SDK = True
except ImportError:
    HAVE_SDK = False

from sentinel.config import AgentConfig  # noqa: E402
from sentinel.pipeline import Investigation  # noqa: E402
from sentinel.playbooks import PlaybookRegistry  # noqa: E402


class FakeMessages:
    def __init__(self, script):
        self.script = script
        self.requests = []

    def create(self, **kw):
        self.requests.append(kw)
        step = self.script[min(len(self.requests) - 1, len(self.script) - 1)]
        return step(kw)


def usage():
    return NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0)


def tool_turn(name, args):
    return lambda kw: NS(stop_reason="tool_use", model="claude-opus-5-5", usage=usage(),
                         content=[NS(type="text", text=f"Checking {name}"),
                                  NS(type="tool_use", id=f"tu_{name}", name=name, input=args)])


@unittest.skipUnless(HAVE_SDK, "anthropic SDK not installed")
class LLMLoop(unittest.TestCase):
    def _run(self, final):
        from sentinel.reasoning.llm import ClaudeInvestigator
        cfg = AgentConfig.load(mode="llm")
        inv_llm = ClaudeInvestigator.__new__(ClaudeInvestigator)
        import anthropic
        inv_llm.anthropic, inv_llm.config, inv_llm.model, inv_llm._use_fallbacks = anthropic, cfg, cfg.model, True
        inv_llm._use_cache_control = True
        fake = FakeMessages([tool_turn("list_changes", {}), tool_turn("restart_job", {"job": "x"}),
                             lambda kw: NS(stop_reason="end_turn", model=cfg.model, usage=usage(),
                                           content=[NS(type="text", text="done")]),
                             lambda kw: NS(stop_reason="end_turn", model=cfg.model, usage=usage(),
                                           content=[NS(type="text", text=json.dumps(final(kw)))])])
        inv_llm.client = NS(beta=NS(messages=fake), messages=fake)
        inv = Investigation(ROOT / "incidents" / "INC-2002", cfg, PlaybookRegistry.load(), llm=inv_llm)
        return inv, inv.run(), fake

    def _final(self, quote):
        def f(kw):
            assert kw["output_config"]["format"]["type"] == "json_schema"
            return {"verdict": "incident", "failure_class": "auth_permission_connectivity",
                    "root_cause_statement": "IAM change removed the loader's write permission",
                    "root_cause_component": "infra.iam.sa_bq_loader", "root_cause_change_id": "e5b7a30",
                    "root_cause_evidence": ["E-001"],
                    "causal_chain": [{"role": "root_cause", "component": "infra.iam.sa_bq_loader",
                                      "claim": "permission removed", "evidence": ["E-001"], "quote": quote}],
                    "claims": [], "rival_hypothesis_assessment": "", "confidence": 0.8, "agrees_with_prior": True,
                    "missing_evidence": [], "recommendation_notes": "", "injection_attempts_noticed": [],
                    "narrative": "n"}
        return f

    def test_loop_uses_gateway_blocks_writes_and_uses_fallbacks(self):
        inv, pkg, fake = self._run(self._final(""))
        self.assertEqual(pkg["usage"]["blocked_write_attempts"], 1)
        self.assertGreaterEqual(pkg["usage"]["llm_calls"], 4)
        self.assertEqual(fake.requests[0]["fallbacks"], "default")
        self.assertIn("server-side-fallback-2026-07-01", fake.requests[0]["betas"])
        self.assertNotIn("thinking", fake.requests[0])
        self.assertEqual(fake.requests[0]["output_config"]["effort"], "high")
        # tool results are spotlighted as untrusted data
        results = [b for m in fake.requests[-1]["messages"] if isinstance(m["content"], list)
                   for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
        self.assertIn("<untrusted_data", results[0]["content"])
        self.assertTrue(results[1].get("is_error"))  # restart_job refused
        self.assertIn("read-only", results[1]["content"])
        self.assertEqual(pkg["status"], "PENDING_HUMAN_APPROVAL")
        self.assertEqual(pkg["diagnosis"]["root_cause"]["change_id"], "e5b7a30")

    def test_fabricated_quote_is_removed_and_penalised(self):
        _, good, _ = self._run(self._final(""))
        _, bad, _ = self._run(self._final("the admin dropped the table on purpose"))
        self.assertTrue(bad["guardrails"]["grounding"]["unsupported_claims"])
        self.assertLess(bad["diagnosis"]["confidence"]["score"], good["diagnosis"]["confidence"]["score"])


if __name__ == "__main__":
    unittest.main()
