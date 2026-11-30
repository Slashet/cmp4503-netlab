import json
import unittest

from netlab.agent import diagnose


class DiagnosisTests(unittest.TestCase):
    def test_model_uses_live_measurement_as_evidence(self):
        def complete(messages, tools, timeout):
            if messages[-1]["role"] == "user":
                return {"tool_calls": [{"id": "call1", "type": "function", "function": {
                    "name": "ping", "arguments": '{"source":"h1","destination":"h2","count":3}'
                }}]}
            self.assertEqual(messages[-1]["tool_call_id"], "call1")
            evidence = json.loads(messages[-1]["content"])
            self.assertEqual(evidence["result"]["received"], 3)
            return {"content": json.dumps({
                "status": "healthy", "fault_type": "none", "suspected_location": [],
                "evidence": [evidence["id"]], "explanation": "Üç yanıt alındı.",
                "next_check": None,
            })}

        def measure(request):
            self.assertEqual(request, {"action": "ping", "source": "h1",
                                       "destination": "h2", "count": 3})
            return {"sent": 3, "received": 3, "average_rtt_ms": 0.3, "loss_percent": 0}

        result = diagnose("h1", "h2", complete, measure)
        self.assertEqual(result["diagnosis"]["status"], "healthy")
        self.assertEqual(len(result["measurements"]), 1)
        self.assertEqual(result["measurements"][0]["tool"], "ping")

    def test_unknown_tool_cannot_reach_lab(self):
        def complete(messages, tools, timeout):
            if messages[-1]["role"] == "user":
                return {"tool_calls": [{"id": "call1", "type": "function", "function": {
                    "name": "fault.apply", "arguments": "{}"
                }}]}
            evidence = json.loads(messages[-1]["content"])
            self.assertIn("error", evidence)
            return {"content": json.dumps({
                "status": "fault_found", "fault_type": "link_failure",
                "suspected_location": [], "evidence": [evidence["id"]],
                "explanation": "Varsayım", "next_check": None,
            })}

        def measure(request):
            self.fail(f"Bilinmeyen araç lab’a ulaştı: {request}")

        result = diagnose("h1", "h2", complete, measure)
        self.assertEqual(result["diagnosis"]["status"], "inconclusive")
