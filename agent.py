import os
import re
import sys

import psycopg2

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


def ask(question, backend, system):
    raw = backend.generate(system, question)
    print("\nMODEL OUTPUT:\n" + raw)
    sql = extract_sql(raw)
    if sql.upper().rstrip(";").strip() == "UNKNOWN":
        print("\nThe model says it cannot answer this from the semantic layer.")
        return
    clean, problem = validate(sql)
    if problem:
        print(f"\nBLOCKED ({problem}):\n{sql}")
        return
    print("\nSQL:\n" + clean)
    try:
        cols, rows = run_query(clean)
    except psycopg2.Error as e:
        print("\nDATABASE ERROR:", e.pgerror or e)
        return
    print()
    show(cols, rows)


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
        ask(q, backend, system)