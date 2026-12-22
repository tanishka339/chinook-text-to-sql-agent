import os
import re
import sys

import psycopg2

from agent_trace import SAMPLE_ROWS, Trace
from llm_backend import get_backend
from semantic_layer import load_layer, keep_verified, build_context

YAML_PATH = "semantic/semantic_layer_postgres.yaml"
SKILL_PATH = "skills/chinook-sql/SKILL.md"
ROW_LIMIT = 50

SYSTEM_TEMPLATE = """You are a careful SQL assistant for a PostgreSQL database.
Write exactly ONE SQL SELECT statement that answers the user's question.
Use only the tables, columns and joins described below. Never invent names.
Only the tables listed under TABLES exist.
If the question cannot be answered from this description, reply exactly: UNKNOWN
Return only the SQL, no explanation.

POSTGRES NOTES (written by us, not from the YAML)
- Money columns are integer cents. Divide by 100.0 for dollars and use ROUND(x::numeric, 2).
- inv_dt is a TIMESTAMP. Filter dates with inv_dt >= DATE '2025-01-01' or EXTRACT(YEAR FROM inv_dt).
- "Last year" means relative to (SELECT MAX(inv_dt) FROM inv), not today's date.
- Join text with ||. Do not use SQLite functions such as strftime.

{context}
"""

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|call)\b", re.I)


def load_skill(path=SKILL_PATH):
    """Return the instructions in a SKILL.md, without the YAML block at the top.
    Ollama does not know about skills, so we add this text to the prompt ourselves."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    _, _front_matter, body = text.split("---\n", 2)
    return body.strip()


def build_system(allowed=("verified",), use_skill=False):
    """Build the system prompt: rules + semantic layer, plus the skill if asked for."""
    layer = load_layer(YAML_PATH)
    system = SYSTEM_TEMPLATE.format(context=build_context(keep_verified(layer, allowed)))
    if use_skill:
        system += "\nHOW TO WORK\n" + load_skill() + "\n"
    return system


def extract_sql(text):
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, re.S | re.I)
    return (m.group(1) if m else text).strip()


def validate(sql):
    """Return (clean_sql, None) if allowed, else (None, reason)."""
    s = sql.strip().rstrip(";").strip()
    if ";" in s:
        return None, "more than one statement"
    if not re.match(r"(?is)^(select|with)\b", s):
        return None, "not a SELECT"
    if FORBIDDEN.search(s):
        return None, "contains a forbidden keyword"
    return s, None


def run_query(sql):
    conn = psycopg2.connect(host="localhost", port=5432, dbname="chinook_cryptic",
                            user="agent_ro", password=os.environ["AGENT_RO_PASSWORD"])
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT * FROM ({sql}) AS q LIMIT {ROW_LIMIT}")
            cols = [d[0] for d in cur.description]
            return cols, cur.fetchall()
    finally:
        conn.close()


def show(cols, rows):
    print(" | ".join(cols))
    print("-" * 40)
    for r in rows:
        print(" | ".join(str(v) for v in r))
    print(f"({len(rows)} rows, limit {ROW_LIMIT})")


def ask(question, backend, system, trace=True):
    """Answer one question. Every step goes in the trace log (see agent_trace.py)."""
    with Trace(question, backend, system, enabled=trace) as t:
        with t.step("model") as step:
            raw = backend.generate(system, question)
            step.update(backend.stats, reply=raw)
        print("\nMODEL OUTPUT:\n" + raw)

        with t.step("check") as step:
            sql = extract_sql(raw)
            step["sql"] = sql
            unknown = sql.upper().rstrip(";").strip() == "UNKNOWN"
            clean, problem = (None, None) if unknown else validate(sql)
            step["result"] = "model said UNKNOWN" if unknown else problem or "allowed"
        if unknown:
            print("\nThe model says it cannot answer this from the semantic layer.")
            t.finish("SAID UNKNOWN")
            return
        if problem:
            print(f"\nBLOCKED ({problem}):\n{sql}")
            t.finish("BLOCKED")
            return
        print("\nSQL:\n" + clean)

        try:
            with t.step("database") as step:
                cols, rows = run_query(clean)
                step.update(rows=len(rows), row_limit=ROW_LIMIT, columns=cols,
                            sample=rows[:SAMPLE_ROWS])
        except psycopg2.Error as e:
            print("\nDATABASE ERROR:", e.pgerror or e)
            t.finish("DATABASE ERROR")
            return
        print()
        show(cols, rows)
        t.finish("ANSWERED")


if __name__ == "__main__":
    dev = "--include-draft" in sys.argv
    if dev:
        print("WARNING: draft entries included. Development only, not reviewed.")
    allowed = ("verified", "draft") if dev else ("verified",)
    system = build_system(allowed, use_skill="--skill" in sys.argv)
    backend = get_backend("gemini" if "--gemini" in sys.argv else "ollama")
    while True:
        q = input("\nQuestion (blank to quit): ").strip()
        if not q:
            break
        ask(q, backend, system, trace="--no-trace" not in sys.argv)