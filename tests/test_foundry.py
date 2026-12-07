import json
import os
import unittest
from unittest.mock import patch

from netlab.agent import TOOLS
from netlab.foundry import Foundry


class FoundryTests(unittest.TestCase):
    def test_reasoning_deployment_receives_measurement_through_responses(self):
        call = {"type": "function_call", "id": "fc_01", "call_id": "call_01",
                "name": "get_topology", "arguments": "{}"}
        reasoning = {"type": "reasoning", "id": "rs_01", "summary": [],
                     "encrypted_content": "opaque-content"}
        responses = iter([
            (400, {"error": {"param": "reasoning_effort",
                             "message": "Function tools with reasoning_effort are not supported. Use /v1/responses."}}),
            (200, {"model": "gpt-6.2-astra", "status": "completed", "output": [reasoning, call]}),
            (200, {"model": "gpt-6.2-astra", "status": "completed", "output": [
                {"type": "message", "role": "assistant",
                 "content": [{"type": "output_text", "text": '{"status":"healthy"}'}]},
            ]}),
        ])
        requests = []

        class Connection:
            def __init__(self, hostname, timeout):
                self.status, self.result = next(responses)

            def request(self, method, path, body, headers):
                requests.append((path, json.loads(body)))

            def getresponse(self):
                return self

            def read(self, size):
                return json.dumps(self.result).encode()

            def close(self):
                pass

        with patch.dict(os.environ, {"NETLAB_FOUNDRY_ENDPOINT": "https://lab.openai.azure.com",
                                    "NETLAB_FOUNDRY_DEPLOYMENT": "test-deployment",
                                    "NETLAB_FOUNDRY_API_KEY": "test-value",
                                    "NETLAB_FOUNDRY_TOKEN": ""}), patch(
                                        "netlab.foundry.http.client.HTTPSConnection", Connection
                                    ):
            foundry = Foundry()
            messages = [{"role": "system", "content": "Use tools"},
                        {"role": "user", "content": "Diagnose"}]
            first = foundry.complete(messages, TOOLS, 10)
            self.assertEqual(first["tool_calls"][0]["id"], "call_01")
            messages.append({"role": "assistant", **first})
            messages.append({"role": "tool", "tool_call_id": "call_01", "content": '{"hosts":["h1"]}'})
            final = foundry.complete(messages, TOOLS, 10)

        self.assertEqual(json.loads(final["content"]), {"status": "healthy"})
        self.assertEqual([path for path, _ in requests], [
            "/openai/v1/chat/completions", "/openai/v1/responses", "/openai/v1/responses",
        ])
        self.assertFalse(requests[1][1]["store"])
        self.assertEqual(requests[1][1]["tools"][0]["name"], "get_topology")
        self.assertEqual(requests[2][1]["input"][-3:], [reasoning, call, {
            "type": "function_call_output", "call_id": "call_01", "output": '{"hosts":["h1"]}',
        }])

    def test_transient_failures_are_retried_once(self):
        statuses = iter([500, 200, "timeout", 200, 503, 503])

        class Connection:
            def __init__(self, hostname, timeout):
                self.status = next(statuses)

            def request(self, method, path, body, headers):
                if self.status == "timeout":
                    raise TimeoutError

            def getresponse(self):
                return self

            def read(self, size):
                return json.dumps({"model": "m", "choices": [{"message": {"content": "ok"}}]}).encode()

            def close(self):
                pass

        settings = {"NETLAB_FOUNDRY_ENDPOINT": "https://lab.openai.azure.com",
                    "NETLAB_FOUNDRY_DEPLOYMENT": "d", "NETLAB_FOUNDRY_API_KEY": "k"}
        with patch("netlab.foundry.http.client.HTTPSConnection", Connection):
            foundry = Foundry(settings)
            messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
            self.assertEqual(foundry.complete(messages, TOOLS, 10)["content"], "ok")
            self.assertEqual(foundry.complete(messages, TOOLS, 10)["content"], "ok")
            with self.assertRaisesRegex(ValueError, "HTTP 503"):
                foundry.complete(messages, TOOLS, 10)
