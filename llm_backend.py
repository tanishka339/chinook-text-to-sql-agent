import os
import re
import time

import requests


class OllamaBackend:
    """Talks to a model running locally in Ollama."""

    needs_warmup = True     # the first call also loads the model into memory

    def __init__(self, model="qwen2.5-coder:3b", url="http://localhost:11434"):
        self.model = model
        self.url = url
        self.stats = {}     # facts about the last call, for the trace log

    def generate(self, system, user):
        self.stats = {}
        reply = requests.post(
            f"{self.url}/api/chat",
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "stream": False,
                "options": {"temperature": 0, "num_ctx": 8192},
            },
            timeout=600,
        )
        if not reply.ok:    # Ollama puts the real reason in the reply, e.g. not enough memory
            raise requests.HTTPError(f"Ollama error {reply.status_code}: {reply.text[:500]}",
                                     response=reply)
        data = reply.json()
        self.stats = {
            "prompt_tokens": data.get("prompt_eval_count"),
            "reply_tokens": data.get("eval_count"),
            "load_s": round(data.get("load_duration", 0) / 1e9, 2),     # Ollama counts nanoseconds
            "stopped_because": data.get("done_reason"),
        }
        return data["message"]["content"]


class GeminiBackend:
    """Talks to Google's Gemini API over the internet.

    It sends the question and the semantic layer text, never query results.
    Google may use free-tier content to improve its products, so use this with
    Chinook only, never with client data.
    """

    needs_warmup = False    # and a warm-up call would use up free requests

    def __init__(self, model="gemini-3.8-flash", tries=5):
        self.key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not self.key:
            raise RuntimeError("Set the Gemini key first: set GEMINI_API_KEY=...")
        # Checked here because requests would print a malformed key in its error message.
        if not re.fullmatch(r"[\w.~+/=-]+", self.key, re.ASCII):
            raise RuntimeError("GEMINI_API_KEY has a character that cannot be in a key. "
                               "Set it again without quotes or spaces.")
        self.model = model
        self.tries = tries
        self.waited = 0     # seconds the last call spent waiting for a rate limit
        self.stats = {}     # facts about the last call, for the trace log

    def generate(self, system, user):
        self.stats = {}
        self.waited = 0
        for attempt in range(1, self.tries + 1):
            # The key goes in a header, not the URL, so it cannot show up in error messages.
            # No temperature: Google advises against setting it for these models.
            reply = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                headers={"x-goog-api-key": self.key},
                json={
                    "system_instruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}],
                },
                timeout=600,
            )
            if reply.ok:
                data = reply.json()
                usage = data.get("usageMetadata", {})
                self.stats = {
                    "prompt_tokens": usage.get("promptTokenCount"),
                    "reply_tokens": usage.get("candidatesTokenCount"),
                    "waited_s": self.waited,
                    "stopped_because": (data.get("candidates") or [{}])[0].get("finishReason"),
                }
                return self.read_text(data)
            # 429 = too many requests, 503 = busy. Waiting helps, unless the daily limit is used up.
            # Google writes that limit as "PerDay" in one place and "per day" in another.
            daily = re.search(r"per[\s_-]*day", reply.text, re.IGNORECASE)
            can_retry = reply.status_code in (429, 503) and not daily
            if not can_retry or attempt == self.tries:
                raise requests.HTTPError(f"Gemini error {reply.status_code}: {reply.text[:500]}",
                                         response=reply)
            pause = 15 * attempt
            print(f"  Gemini is limiting requests, waiting {pause} s")
            time.sleep(pause)
            self.waited += pause

    @staticmethod
    def read_text(data):
        candidate = (data.get("candidates") or [{}])[0]
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text:
            reason = candidate.get("finishReason") or data.get("promptFeedback")
            raise requests.RequestException(f"Gemini returned no text ({reason})")
        return text


def get_backend(name="ollama", model=None):
    """Ollama stays the default. `model` overrides the backend's usual model."""
    options = {"model": model} if model else {}
    if name == "ollama":
        return OllamaBackend(**options)
    if name == "gemini":
        return GeminiBackend(**options)
    raise ValueError(f"Unknown backend: {name}")


if __name__ == "__main__":
    backend = get_backend()
    print(backend.generate("You write SQL only.", "Count the rows in a table called cust."))