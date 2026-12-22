def pytest_addoption(parser):
    group = parser.getgroup("chinook evaluation")
    group.addoption("--held-out", action="store_true",
                    help="run the held-out questions, only after tuning")
    group.addoption("--semantic", action="store_true",
                    help="run the semantic layer question bank instead of the general questions")
    group.addoption("--skill", action="store_true",
                    help="add skills/chinook-sql/SKILL.md to the prompt")
    group.addoption("--backend", default="ollama", choices=["ollama", "gemini"],
                    help="which model backend to use (default: ollama)")
    group.addoption("--model", default=None,
                    help="another model for that backend, e.g. qwen2.5-coder:7b")
    group.addoption("--label", default="",
                    help="short note saved with the results, e.g. baseline")
