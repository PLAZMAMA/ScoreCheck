"""Direct HTTPS APIs. No key persistence, redirects, or third-party gateways."""

import base64
import json
import os
import re
import urllib.error
import urllib.request

PROVIDERS = {
    "OpenAI": (
        "https://api.openai.com/v1",
        "OPENAI_API_KEY",
        "gpt-4.1",
        "https://platform.openai.com/api-keys",
    ),
    "Google": (
        "https://generativelanguage.googleapis.com/v1beta",
        "GEMINI_API_KEY",
        "gemini-2.5-flash",
        "https://aistudio.google.com/apikey",
    ),
    "Anthropic": (
        "https://api.anthropic.com/v1",
        "ANTHROPIC_API_KEY",
        "claude-sonnet-4-6",
        "https://platform.claude.com/settings/keys",
    ),
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Client:
    def __init__(self, provider, key, model, limit):
        self.provider = provider
        self.url, env, _, _ = PROVIDERS[provider]
        self.key = key.strip() or os.getenv(env, "")
        if not self.key:
            raise ValueError("Enter an API key or set " + env)
        if not self.key.isascii() or any(c.isspace() for c in self.key):
            raise ValueError("Check your API key.")
        self.model = model.strip().removeprefix("models/")
        self.limit = int(limit)
        if not 1024 <= self.limit <= 128000:
            raise ValueError("Choose 1024–128000 output tokens.")

    def request(self, path, data=None):
        headers = {"Content-Type": "application/json"}
        if self.provider == "OpenAI":
            headers["Authorization"] = "Bearer " + self.key
        elif self.provider == "Google":
            headers["x-goog-api-key"] = self.key
        else:
            headers.update({"x-api-key": self.key, "anthropic-version": "2023-06-01"})
        req = urllib.request.Request(
            self.url + path,
            None if data is None else json.dumps(data).encode(),
            headers,
        )
        try:
            with urllib.request.build_opener(NoRedirect).open(
                req, timeout=600 if data else 25
            ) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read())["error"]["message"]
            except (ValueError, KeyError, TypeError):
                msg = e.reason
            raise RuntimeError(
                f"{self.provider} HTTP {e.code} — "
                + str(msg).replace(self.key, "[hidden]")[:600]
            ) from None

    def models(self):
        if self.provider == "Google":
            return sorted(
                m["name"].removeprefix("models/")
                for m in self.request("/models?pageSize=1000")["models"]
                if "generateContent" in m.get("supportedGenerationMethods", [])
            )
        return sorted(m["id"] for m in self.request("/models")["data"])

    def generate(self, prompt, files):
        if not re.fullmatch(r"[A-Za-z0-9_.:-]+", self.model):
            raise ValueError("Select a vision model ID.")
        images = [base64.b64encode(p.read_bytes()).decode() for p in files]
        if self.provider == "OpenAI":
            parts = [{"type": "input_text", "text": prompt}] + [
                {"type": "input_image", "image_url": "data:image/png;base64," + im}
                for im in images
            ]
            res = self.request(
                "/responses",
                {
                    "model": self.model,
                    "input": [{"role": "user", "content": parts}],
                    "max_output_tokens": self.limit,
                    "store": False,
                },
            )
            result = "".join(
                c["text"]
                for msg in res.get("output", [])
                for c in msg.get("content", [])
                if c["type"] == "output_text"
            )
            truncated = res.get("status") == "incomplete"
        elif self.provider == "Anthropic":
            parts = [{"type": "text", "text": prompt}] + [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": im},
                }
                for im in images
            ]
            res = self.request(
                "/messages",
                {
                    "model": self.model,
                    "max_tokens": self.limit,
                    "messages": [{"role": "user", "content": parts}],
                },
            )
            result = "".join(c["text"] for c in res["content"] if c["type"] == "text")
            truncated = res.get("stop_reason") == "max_tokens"
        else:
            parts = [{"text": prompt}] + [
                {"inlineData": {"mimeType": "image/png", "data": im}} for im in images
            ]
            res = self.request(
                "/models/" + self.model + ":generateContent",
                {
                    "contents": [{"role": "user", "parts": parts}],
                    "generationConfig": {"maxOutputTokens": self.limit},
                },
            )
            candidate = next(iter(res.get("candidates", [])), {})
            result = "".join(
                c.get("text", "")
                for c in candidate.get("content", {}).get("parts", [])
                if not c.get("thought")
            )
            truncated = candidate.get("finishReason") == "MAX_TOKENS"
        if truncated:
            raise ValueError(
                "Output truncated. Increase the output budget or use a shorter PDF."
            )
        if not result:
            raise ValueError(
                "No text response. Check model vision support, output budget and provider limits."
            )
        return result
