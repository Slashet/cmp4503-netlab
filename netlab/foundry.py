import http.client
import json
import os
import re
import time
from urllib.parse import urlsplit


class ProviderError(ValueError):
    def __init__(self, message, *, requires_responses=False, transient=False):
        super().__init__(message)
        self.requires_responses = requires_responses
        self.transient = transient


class Foundry:
    def __init__(self, settings=None):
        settings = os.environ if settings is None else settings
        endpoint = settings.get("NETLAB_FOUNDRY_ENDPOINT", "")
        self.deployment = settings.get("NETLAB_FOUNDRY_DEPLOYMENT", "")
        self.key = settings.get("NETLAB_FOUNDRY_API_KEY")
        self.token = settings.get("NETLAB_FOUNDRY_TOKEN")
        if not (endpoint and self.deployment and (self.key or self.token)):
            raise ProviderError("Foundry uç noktası, deployment ve kimlik bilgisi gerekli.")
        url = urlsplit(endpoint)
        hostname = url.hostname or ""
        valid_host = re.fullmatch(r"[a-z0-9][a-z0-9-]*\.(?:openai\.azure\.com|"
                                  r"services\.ai\.azure\.com|cognitiveservices\.azure\.com)", hostname)
        path = url.path.rstrip("/")
        if (url.scheme != "https" or not valid_host or url.username or url.port not in (None, 443)
                or url.query or url.fragment
                or not re.fullmatch(r"(?:/api/projects/[A-Za-z0-9_.-]+)?(?:/openai/v1)?", path)):
            raise ProviderError("Geçerli bir HTTPS Azure Foundry OpenAI uç noktası gerekli.")
        self.hostname = hostname
        self.path = path if path.endswith("/openai/v1") else path + "/openai/v1"
        self.model = None
        self.use_responses = False
        self.response_turns = {}

    def complete(self, messages, tools, timeout):
        deadline = time.monotonic() + timeout
        try:
            return self.complete_once(messages, tools, timeout)
        except ProviderError as error:
            # Azure occasionally times out or answers 5xx; retry once within the diagnosis budget.
            remaining = deadline - time.monotonic()
            if not error.transient or remaining < 2:
                raise
            return self.complete_once(messages, tools, remaining)

    def complete_once(self, messages, tools, timeout):
        started = time.monotonic()
        tool_choice = "required" if len(messages) == 2 else "auto"
        try:
            if not self.use_responses:
                try:
                    result = self.post("chat/completions", {
                        "model": self.deployment, "messages": messages, "tools": tools,
                        "tool_choice": tool_choice, "parallel_tool_calls": False,
                        "max_completion_tokens": 1600,
                    }, min(8, timeout))
                except ProviderError as error:
                    if not error.requires_responses:
                        raise
                    self.use_responses = True
                else:
                    self.model = result.get("model")
                    return result["choices"][0]["message"]
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                raise ProviderError("Foundry isteği süre sınırına ulaştı.")
            return self.complete_responses(messages, tools, tool_choice, min(18, remaining))
        except (KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError) as error:
            raise ProviderError("Foundry yanıtı okunamadı.") from error

    def complete_responses(self, messages, tools, tool_choice, timeout):
        if len(messages) == 2:
            self.response_turns.clear()
        input_items = []
        for index, message in enumerate(messages):
            if message["role"] == "assistant":
                input_items.extend(self.response_turns[index])
            elif message["role"] == "tool":
                input_items.append({"type": "function_call_output",
                                    "call_id": message["tool_call_id"], "output": message["content"]})
            else:
                input_items.append(message)

        result = self.post("responses", {
            "model": self.deployment, "input": input_items,
            "tools": [{"type": "function", **tool["function"]} for tool in tools],
            "tool_choice": tool_choice, "parallel_tool_calls": False,
            "max_output_tokens": 2048, "reasoning": {"effort": "low"},
            "store": False, "include": ["reasoning.encrypted_content"],
        }, timeout)
        self.model = result.get("model")
        if result["status"] != "completed":
            raise ProviderError("Foundry Responses yanıtı tamamlanmadı.")
        output = result["output"]
        self.response_turns[len(messages)] = output
        calls, content = [], []
        for item in output:
            if item["type"] == "function_call":
                calls.append({"id": item["call_id"], "type": "function",
                              "function": {"name": item["name"], "arguments": item["arguments"]}})
            elif item["type"] == "message":
                content.extend(part["text"] for part in item["content"] if part["type"] == "output_text")
        return {"content": "\n".join(content) or None, "tool_calls": calls}

    def post(self, route, body, timeout):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        else:
            headers["api-key"] = self.key
        connection = http.client.HTTPSConnection(self.hostname, timeout=timeout)
        try:
            connection.request("POST", f"{self.path}/{route}", json.dumps(body), headers)
            response = connection.getresponse()
            if response.status != 200:
                requires_responses = False
                if response.status == 400 and route == "chat/completions":
                    try:
                        error = json.loads(response.read(16384)).get("error", {})
                        message = error.get("message", "").lower()
                        requires_responses = (error.get("param") == "reasoning_effort"
                                              and "function tools" in message and "/v1/responses" in message)
                    except (ValueError, AttributeError):
                        pass
                raise ProviderError(f"Foundry HTTP {response.status}.", requires_responses=requires_responses,
                                    transient=response.status >= 500)
            payload = response.read(128 * 1024 + 1)
            if len(payload) > 128 * 1024:
                raise ProviderError("Foundry yanıt boyutu sınırı aşıldı.")
            return json.loads(payload)
        except (OSError, http.client.HTTPException) as error:
            raise ProviderError(f"Foundry bağlantısı tamamlanamadı ({type(error).__name__}).",
                                transient=True) from error
        finally:
            connection.close()
