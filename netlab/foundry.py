import http.client
import json
import os
import re
from urllib.parse import urlsplit


class ProviderError(ValueError):
    pass


class Foundry:
    def __init__(self):
        endpoint = os.environ.get("NETLAB_FOUNDRY_ENDPOINT", "")
        self.deployment = os.environ.get("NETLAB_FOUNDRY_DEPLOYMENT", "")
        self.key = os.environ.get("NETLAB_FOUNDRY_API_KEY")
        self.token = os.environ.get("NETLAB_FOUNDRY_TOKEN")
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
        self.path = (path if path.endswith("/openai/v1") else path + "/openai/v1") + "/chat/completions"
        self.model = None

    def complete(self, messages, tools, timeout):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        else:
            headers["api-key"] = self.key
        body = {
            "model": self.deployment, "messages": messages, "tools": tools,
            "tool_choice": "required" if len(messages) == 2 else "auto",
            "parallel_tool_calls": False,
            "max_completion_tokens": 1600,
        }
        connection = http.client.HTTPSConnection(self.hostname, timeout=min(8, timeout))
        try:
            connection.request("POST", self.path, json.dumps(body), headers)
            response = connection.getresponse()
            if response.status != 200:
                raise ProviderError(f"Foundry HTTP {response.status}.")
            payload = response.read(128 * 1024 + 1)
            if len(payload) > 128 * 1024:
                raise ProviderError("Foundry yanıt boyutu sınırı aşıldı.")
            result = json.loads(payload)
            self.model = result.get("model")
            return result["choices"][0]["message"]
        except (OSError, http.client.HTTPException) as error:
            raise ProviderError(f"Foundry bağlantısı tamamlanamadı ({type(error).__name__}).") from error
        except (KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError) as error:
            raise ProviderError("Foundry yanıtı okunamadı.") from error
        finally:
            connection.close()
