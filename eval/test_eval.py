"""Automated Chinook evaluation. Run from the repo folder:

    pytest                                 development questions
    pytest --label baseline                the same, with a note saved in the results
    pytest --skill --label with-skill      the same, with the SKILL.md in the prompt
    pytest --model qwen2.5-coder:7b        another local model
    pytest --backend gemini                Google's Gemini API (Chinook data only)
    pytest --semantic                      the semantic layer question bank
    pytest --held-out                      held-out questions, only after tuning
                                           (add --semantic for the bank's own held-out set)
    pytest -k answer_key                   check the saved answers only, no model needed

It builds on smoke_tests.py: the agent's SQL runs on chinook_cryptic and its
results are compared with saved answers. Every run writes one JSON file and one
line in history.csv, both in eval/results/.
"""
import csv
import hashlib
import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

import psycopg2
import pytest
import requests
import yaml

from agent import SKILL_PATH, YAML_PATH, build_system, extract_sql, validate
from agent_trace import SAMPLE_ROWS, Trace
from compare import is_correct
from llm_backend import get_backend
from smoke_tests import connect, query

HERE = Path(__file__).parent
RESULTS = HERE / "results"


def load_cases(name):
    return yaml.safe_load((HERE / name).read_text(encoding="utf-8"))


def question_file(config):
    """The file of questions this run uses."""
    prefix = "semantic_" if config.getoption("semantic") else ""
    return prefix + ("held_out.yaml" if config.getoption("held_out") else "questions.yaml")


def pytest_generate_tests(metafunc):
    if "case" in metafunc.fixturenames:
        cases = load_cases(question_file(metafunc.config))
        needs = {test_answer_key: "key_sql", test_known_mistake: "wrong_sql",
                 test_meanings: "meanings"}.get(metafunc.function)
        if needs:
            cases = [c for c in cases if needs in c]
        metafunc.parametrize("case", cases, ids=[c["id"] for c in cases])


def fingerprint(path):
    """Short code that changes when the file changes, so runs can be compared fairly."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:10]


def git_commit():
    try:
        return subprocess.run(["git", "describe", "--always", "--dirty"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


@pytest.fixture(scope="session", autouse=True)
def database_ready():
    """Stop the whole run with one message if the databases cannot be reached."""
    if not os.environ.get("AGENT_RO_PASSWORD"):
        pytest.exit("Set the database password first: set AGENT_RO_PASSWORD=...", returncode=1)
    for dbname in ("chinook_original", "chinook_cryptic"):
        try:
            connect(dbname).close()
        except ConnectionError as e:
            pytest.exit(f"{e}\nIf the password is wrong, set AGENT_RO_PASSWORD again, "
                        "with no quotes and no space at the end.", returncode=1)


@pytest.fixture(scope="session")
def run(request):
    """Set up the model once, collect one record per question, save them at the end."""
    use_skill = request.config.getoption("skill")
    questions = question_file(request.config)
    system = build_system(("verified", "draft"), use_skill)
    problem = None
    try:
        backend = get_backend(request.config.getoption("backend"), request.config.getoption("model"))
        if backend.needs_warmup:
            backend.generate("Reply with OK.", "OK")    # load the model, so it is not timed
    except RuntimeError as e:
        problem = str(e)
    except requests.ConnectionError:
        problem = f"Cannot reach the model at {backend.url}. Is Ollama running?"
    except requests.RequestException as e:
        problem = f"The model is running but could not answer. {e}"
    if problem:     # raised out here, so pytest does not also print the original error
        pytest.fail(problem, pytrace=False)

    started = datetime.now()
    records = []
    yield backend, system, records
    if not records:
        return

    summary = {
        "started": started.isoformat(timespec="seconds"),
        "label": request.config.getoption("label"),
        "model": backend.model,
        "skill": use_skill,
        "questions": questions,
        "passed": sum(r["outcome"] == "PASS" for r in records),
        "total": len(records),
        "compiled": sum(r["compiles"] is True for r in records),
        "avg_generate_s": round(sum(r["generate_s"] for r in records) / len(records), 2),
        "commit": git_commit(),
        "yaml_version": fingerprint(YAML_PATH),
        "skill_version": fingerprint(SKILL_PATH) if use_skill else "",
        "questions_version": fingerprint(HERE / questions),
        "prompt_chars": len(system),
    }
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{started:%Y-%m-%d_%H%M%S}.json"
    path.write_text(json.dumps({"summary": summary, "cases": records}, indent=2,
                               default=str, ensure_ascii=False), encoding="utf-8")
    history = RESULTS / "history.csv"
    is_new = not history.exists()
    with history.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary))
        if is_new:
            writer.writeheader()
        writer.writerow(summary)
    unanswered = sum(r["outcome"] == "MODEL ERROR" for r in records)
    note = f" {unanswered} got no answer from the model, so run those again." if unanswered else ""
    print(f"\n{summary['passed']} of {summary['total']} passed.{note} Details: {path}")


def answer(case, backend, system, t):
    """Ask one question and return a record of what happened."""
    rec = {"id": case["id"], "tag": case["tag"], "question": case["question"],
           "expected": case.get("expected", case.get("expected_any")),
           "outcome": None, "compiles": None, "generate_s": None, "query_s": None,
           "sql": None, "rows": None, "error": None, "trace": t.id,
           "probes": case.get("probes"), "known_mistake": False}

    start = time.perf_counter()
    try:
        with t.step("model") as step:
            raw = backend.generate(system, case["question"])
            step.update(backend.stats, reply=raw)
        rec["sql"] = extract_sql(raw)
    except requests.RequestException as e:
        rec.update(outcome="MODEL ERROR", error=str(e))
    waited = getattr(backend, "waited", 0)      # do not count rate-limit pauses as model time
    rec["generate_s"] = round(time.perf_counter() - start - waited, 2)
    if rec["outcome"]:
        return rec

    if rec["sql"].upper().rstrip(";.").strip() == "UNKNOWN":
        rec["outcome"] = "PASS" if case.get("expected") == "UNKNOWN" else "SAID UNKNOWN"
        return rec
    with t.step("check") as step:
        clean, problem = validate(rec["sql"])
        step.update(sql=rec["sql"], result=problem or "allowed")
    if problem:
        rec.update(outcome="BLOCKED", error=problem)
        return rec

    start = time.perf_counter()
    try:
        with t.step("database") as step:
            rows = query("chinook_cryptic", clean)
            step.update(rows=len(rows), sample=rows[:SAMPLE_ROWS])
    except psycopg2.OperationalError as e:
        if e.pgcode is None:            # lost the connection: a setup problem, not a wrong answer
            raise
        rec.update(outcome="DATABASE ERROR", compiles=True, error=str(e).strip())
        return rec
    except psycopg2.Error as e:
        # Codes starting with 42 are syntax errors or unknown names: it did not compile.
        # Anything else (a divide by zero, say) compiled and then failed.
        rec.update(outcome="DATABASE ERROR", compiles=not (e.pgcode or "42").startswith("42"),
                   error=str(e).strip())
        return rec
    rec["query_s"] = round(time.perf_counter() - start, 3)
    rec["compiles"] = True
    rec["rows"] = rows

    if case.get("expected") == "UNKNOWN":
        rec["outcome"] = "SHOULD BE UNKNOWN"
    else:
        rec["outcome"] = "PASS" if is_correct(case, rows) else "WRONG RESULT"
        if rec["outcome"] != "PASS" and "wrong_answer" in case:
            rec["known_mistake"] = is_correct({"expected": case["wrong_answer"]}, rows)
    return rec


def test_answer_key(case):
    """The saved answer still matches the original database."""
    rows = query("chinook_original", case["key_sql"])
    assert is_correct(case, rows), f"saved answer is out of date, key SQL returned {rows[:5]}"


def test_known_mistake(case):
    """The likely mistake still gives its saved answer, and the evaluation marks it wrong."""
    rows = query("chinook_cryptic", case["wrong_sql"])
    assert is_correct({"expected": case["wrong_answer"]}, rows), f"wrong_sql returned {rows[:5]}"
    assert not is_correct(case, rows), "the mistake gives the right answer, so it tests nothing"


def test_meanings(case):
    """Each possible meaning of an undefined term still gives its saved answer."""
    for m in case["meanings"]:
        rows = query("chinook_original", m["key_sql"])
        assert is_correct(m, rows), f"{m['meaning']}: key SQL returned {rows[:5]}"


def test_not_in_examples(case):
    """AGENTS.md rule 7: test questions stay out of the semantic layer examples."""
    examples = yaml.safe_load(Path(YAML_PATH).read_text(encoding="utf-8")).get("examples", [])
    assert case["question"].lower() not in [e["question"].lower() for e in examples]


def test_agent(case, run):
    """Ask the model, run its SQL, compare the result with the saved answer."""
    backend, system, records = run
    with Trace(case["question"], backend, system, source="eval", case=case["id"]) as t:
        rec = answer(case, backend, system, t)
        t.data["expected"] = rec["expected"]
        t.finish(rec["outcome"])
    records.append(rec)
    if rec["outcome"] != "PASS":
        hint = ""
        if "if_wrong" in case:
            mistake = "This is the mistake saved as wrong_sql.\n" if rec["known_mistake"] else ""
            hint = f"\n{mistake}tests: {case['probes']}\nlook at: {case['if_wrong']}"
        pytest.fail(f"{rec['outcome']}: {case['question']}\n"
                    f"SQL: {rec['sql']}\n"
                    f"error: {rec['error']}\n"
                    f"expected: {str(rec['expected'])[:300]}\n"
                    f"got: {str(rec['rows'])[:300]}{hint}", pytrace=False)
