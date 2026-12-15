import requests


class OllamaBackend:
    """Talks to a model running locally in Ollama."""

    def __init__(self, model="qwen2.5-coder:3b", url="http://localhost:11434"):
        self.model = model
        self.url = url

    def generate(self, system, user):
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
        reply.raise_for_status()
        return reply.json()["message"]["content"]


def get_backend(name="ollama"):
    if name == "ollama":
        return OllamaBackend()
    raise ValueError(f"Unknown backend: {name}")


if __name__ == "__main__":
    backend = get_backend()
    print(backend.generate("You write SQL only.", "Count the rows in a table called cust."))