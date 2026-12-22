def pytest_addoption(parser):
    group = parser.getgroup("chinook evaluation")
    group.addoption("--held-out", action="store_true",
                    help="run eval/held_out.yaml instead of eval/questions.yaml")
    group.addoption("--skill", action="store_true",
                    help="add skills/chinook-sql/SKILL.md to the prompt")
    group.addoption("--label", default="",
                    help="short note saved with the results, e.g. baseline")
