"""Checks on the trace log. No model or database needed."""
import psycopg2
import pytest

import agent
import agent_trace


class FakeBackend:
    model = "fake"
    stats = {"prompt_tokens": 7}

    def __init__(self, reply):
        self.reply = reply

    def generate(self, system, user):
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply


@pytest.fixture
def ask(tmp_path, monkeypatch):
    """Ask a pretend model one question and return the trace that was saved."""
    monkeypatch.setattr(agent_trace, "TRACE_DIR", tmp_path)

    def run(reply, database=lambda sql: (["n"], [(35,)]), **options):
        monkeypatch.setattr(agent, "run_query", database)
        agent.ask("How many?", FakeBackend(reply), "the prompt", **options)
        return agent_trace.load_traces()[-1]
    return run


def fail(error):
    def database(sql):
        raise error
    return database


def test_answer_is_traced(ask, tmp_path):
    t = ask("```sql\nSELECT 35;\n```")
    assert t["outcome"] == "ANSWERED"
    model, check, database = t["steps"]
    assert model["reply"] == "```sql\nSELECT 35;\n```" and model["prompt_tokens"] == 7
    assert check["sql"] == "SELECT 35;" and check["result"] == "allowed"
    assert database["rows"] == 1 and database["sample"] == [[35]]
    assert (tmp_path / "prompts" / f"{t['prompt_id']}.txt").read_text() == "the prompt"


def test_failures_are_traced(ask):
    assert ask("UNKNOWN")["outcome"] == "SAID UNKNOWN"
    blocked = ask("DROP TABLE cust")
    assert blocked["outcome"] == "BLOCKED"
    assert [s["step"] for s in blocked["steps"]] == ["model", "check"]
    broken = ask("SELECT x", fail(psycopg2.ProgrammingError("no column x")))
    assert broken["outcome"] == "DATABASE ERROR"
    assert "no column x" in broken["steps"][-1]["error"]


@pytest.mark.parametrize("error, outcome", [
    (ConnectionError("Ollama is off"), "CRASHED"), (KeyboardInterrupt(), "STOPPED")])
def test_crash_is_traced_and_still_raised(ask, error, outcome):
    with pytest.raises(type(error)):
        ask(error)
    assert agent_trace.load_traces()[-1]["outcome"] == outcome


def test_secrets_are_hidden(ask, monkeypatch, tmp_path):
    for name in agent_trace.SECRETS:
        monkeypatch.setenv(name, f'pa"ss-{name} ')
    leak = " ".join(f'pa"ss-{name}' for name in agent_trace.SECRETS)
    ask(f"SELECT '{leak}'", fail(psycopg2.OperationalError(leak)))
    saved = "".join(p.read_text() for p in tmp_path.glob("*.jsonl"))
    assert "ss-" not in saved and saved.count("[hidden]") >= 9


def test_no_trace(ask, tmp_path):
    with pytest.raises(IndexError):
        ask("SELECT 35", trace=False)
    assert not list(tmp_path.iterdir())


def test_unwritable_folder_does_not_stop_the_agent(ask, monkeypatch, tmp_path, capsys):
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(agent_trace, "TRACE_DIR", tmp_path / "file")
    with pytest.raises(IndexError):
        ask("SELECT 35")
    out = capsys.readouterr().out
    assert "trace not saved" in out and "(1 rows" in out


def test_viewer(ask, capsys):
    t = ask("SELECT 35")
    ask("DROP TABLE cust")
    agent_trace.main(["--failed"])
    listed = capsys.readouterr().out
    assert "BLOCKED" in listed and t["id"] not in listed
    agent_trace.main([t["id"], "--prompt"])
    shown = capsys.readouterr().out
    assert "ANSWERED" in shown and "the prompt" in shown and "SELECT 35" in shown
