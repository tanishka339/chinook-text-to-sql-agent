"""Trace log: a record of what the agent did for each question.

agent.py and the evaluation write the traces. Read them from the repo folder:

    python agent_trace.py              list the latest 20
    python agent_trace.py --all        list every trace
    python agent_trace.py --failed     only the ones that did not give an answer
    python agent_trace.py last         show the latest one, step by step
    python agent_trace.py a1b2c3       show one, using the id from the list
    python agent_trace.py last --prompt    also print the full prompt the model saw

Each question is one line of JSON in traces/<date>.jsonl. The prompt is long and
rarely changes, so its text is saved once in traces/prompts/ and the trace holds its id.
Traces hold questions and query results, so they stay on this computer (see .gitignore).
"""
import hashlib
import json
import os
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

TRACE_DIR = Path(__file__).parent / "traces"
SAMPLE_ROWS = 5         # result rows kept in a trace
SECRETS = ("AGENT_RO_PASSWORD", "PGPASSWORD", "GEMINI_API_KEY")
GOOD = ("ANSWERED", "PASS")


def hide_secrets(x):
    """Replace any password or key with [hidden], everywhere in the trace."""
    if isinstance(x, dict):
        return {k: hide_secrets(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [hide_secrets(v) for v in x]
    if x is None or isinstance(x, (bool, int, float)):
        return x
    text = str(x)       # also turns dates and Decimals into text
    for name in SECRETS:
        for secret in {os.environ.get(name, ""), os.environ.get(name, "").strip()}:
            if secret:
                text = text.replace(secret, "[hidden]")
    return text


class Trace:
    """Use as `with Trace(...) as t:`. It is saved at the end, even after a crash."""

    def __init__(self, question, backend, system, source="agent", enabled=True, **extra):
        self.enabled = enabled
        self.system = system
        self.clock = time.perf_counter()
        self.data = {
            "id": uuid.uuid4().hex[:6],
            "started": datetime.now().isoformat(timespec="seconds"),
            "source": source,
            "question": question,
            "model": backend.model,
            "prompt_id": hashlib.sha256(system.encode("utf-8")).hexdigest()[:10],
            "prompt_chars": len(system),
            **extra,
            "outcome": None,
            "seconds": None,
            "steps": [],
        }

    @property
    def id(self):
        return self.data["id"]

    def finish(self, outcome):
        self.data["outcome"] = outcome

    @contextmanager
    def step(self, name):
        """Time one step. Put what is worth keeping in the dictionary it gives you."""
        info = {"step": name, "seconds": None}
        self.data["steps"].append(info)
        start = time.perf_counter()
        try:
            yield info
        except BaseException as e:
            info["error"] = f"{type(e).__name__}: {e}".strip()
            raise
        finally:
            info["seconds"] = round(time.perf_counter() - start, 3)

    def __enter__(self):
        return self

    def __exit__(self, kind, error, _traceback):
        if error is not None:
            self.data["outcome"] = "STOPPED" if kind is KeyboardInterrupt else "CRASHED"
            self.data["error"] = f"{kind.__name__}: {error}"
        self.data["seconds"] = round(time.perf_counter() - self.clock, 3)
        if self.enabled:
            try:
                self.save()
            except OSError as e:    # a full disk must not stop the agent from answering
                print(f"(trace not saved: {e})")
        return False                # let any error carry on as normal

    def save(self):
        prompt = TRACE_DIR / "prompts" / f"{self.data['prompt_id']}.txt"
        prompt.parent.mkdir(parents=True, exist_ok=True)
        if not prompt.exists():
            prompt.write_text(hide_secrets(self.system), encoding="utf-8")
        line = json.dumps(hide_secrets(self.data), ensure_ascii=False)
        with open(TRACE_DIR / f"{self.data['started'][:10]}.jsonl", "a", encoding="utf-8") as f:
            f.write(line + "\n")


def load_traces():
    """Every saved trace, oldest first."""
    traces = []
    for path in sorted(TRACE_DIR.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").split("\n"):
            try:
                traces.append(json.loads(line))
            except json.JSONDecodeError:
                pass                # an empty line, or one cut short by a power loss
    return traces


def print_list(traces):
    print(f"{'id':<7} {'started':<19} {'source':<6} {'outcome':<17} {'seconds':>7}  question")
    for t in traces:
        print(f"{t['id']:<7} {t['started'].replace('T', ' '):<19} {t['source']:<6} "
              f"{t['outcome'] or '?':<17} {t['seconds']:>7.1f}  {t['question']}")


def print_trace(t, with_prompt=False):
    print(f"QUESTION  {t['question']}")
    print(f"OUTCOME   {t['outcome']}  ({t['seconds']:.1f} s)")
    skip = {"question", "outcome", "seconds", "steps", "prompt_chars"}
    for key, value in t.items():
        if key not in skip:
            print(f"{key:<9} {value}")
    prompt = TRACE_DIR / "prompts" / f"{t['prompt_id']}.txt"
    print(f"prompt    {t['prompt_chars']} characters, saved in {prompt}")
    if with_prompt:
        print("\n" + prompt.read_text(encoding="utf-8"))
    for n, s in enumerate(t["steps"], 1):
        print(f"\n{n}. {s['step'].upper()}  ({s['seconds']} s)")
        for key, value in s.items():
            if key in ("step", "seconds"):
                continue
            if key == "sample":
                print("   sample:")
                for row in value:
                    print("      " + " | ".join(str(v) for v in row))
            elif isinstance(value, str) and "\n" in value:
                print(f"   {key}:")
                print("\n".join("      " + line for line in value.splitlines()))
            else:
                print(f"   {key}: {value}")


def main(args):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")    # old Windows terminals lack some letters
    known = {"--all", "--failed", "--prompt"}
    flags = {a for a in args if a.startswith("-")}
    ids = [a for a in args if not a.startswith("-")]
    if flags - known or len(ids) > 1:
        sys.exit(__doc__)
    traces = load_traces()
    if "--failed" in flags:
        traces = [t for t in traces if t["outcome"] not in GOOD]
    if not traces:
        sys.exit("No traces found. Ask a question with agent.py first.")
    if not ids:
        print_list(traces if "--all" in flags else traces[-20:])
        return
    found = traces[-1:] if ids[0] == "last" else [t for t in traces if t["id"] == ids[0]]
    if not found:
        sys.exit(f"No trace with id {ids[0]}. Run python agent_trace.py --all to see them.")
    print_trace(found[-1], "--prompt" in flags)


if __name__ == "__main__":
    main(sys.argv[1:])
