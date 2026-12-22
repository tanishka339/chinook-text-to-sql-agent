import os
from decimal import Decimal

import psycopg2

from agent import SYSTEM_TEMPLATE, ROW_LIMIT, YAML_PATH, extract_sql, validate
from llm_backend import get_backend
from semantic_layer import load_layer, keep_verified, build_context

# Development smoke tests. NOT the gold set. Keys run on the ORIGINAL database.
TESTS = [
    ("codes", "How many invoices were billed to Brazil?",
     "SELECT COUNT(*) FROM invoice WHERE billingcountry = 'Brazil'"),
    ("media code", "How many video tracks are there?",
     "SELECT COUNT(*) FROM track t JOIN mediatype m ON m.mediatypeid = t.mediatypeid "
     "WHERE m.name = 'Protected MPEG-4 video file'"),
    ("role join", "How many customers does each sales rep have?",
     "SELECT e.firstname || ' ' || e.lastname AS rep, COUNT(*) AS customers "
     "FROM customer c JOIN employee e ON e.employeeid = c.supportrepid "
     "GROUP BY e.firstname, e.lastname"),
    ("units", "What is the average track length in minutes?",
     "SELECT AVG(milliseconds) / 60000.0 FROM track"),
    ("fan-out", "What is the total revenue from invoices billed to Germany?",
     "SELECT SUM(total) FROM invoice WHERE billingcountry = 'Germany'"),
]


def connect(dbname):
    try:
        return psycopg2.connect(host="localhost", port=5432, dbname=dbname, user="agent_ro",
                                password=os.environ["AGENT_RO_PASSWORD"])
    except psycopg2.OperationalError as e:
        reason = str(e).strip()
    # Raised out here so the traceback leaves out psycopg2's frame, which holds the password.
    raise ConnectionError(f"Cannot connect to {dbname} as agent_ro: {reason}")


def query(dbname, sql):
    conn = connect(dbname)
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT * FROM ({sql}) AS q LIMIT {ROW_LIMIT}")
            return cur.fetchall()
    finally:
        conn.close()


def numbers(rows):
    """Last numeric value of each row, rounded to 2 decimals, sorted."""
    vals = []
    for r in rows:
        nums = [v for v in r if isinstance(v, (int, float, Decimal))]
        if nums:
            vals.append(round(float(nums[-1]), 2))
    return sorted(vals)


def main():
    layer = load_layer(YAML_PATH)
    context = build_context(keep_verified(layer, ("verified", "draft")))
    system = SYSTEM_TEMPLATE.format(context=context)
    backend = get_backend("ollama")
    tally = []

    for tag, question, key_sql in TESTS:
        print(f"\n[{tag}] {question}")
        sql = extract_sql(backend.generate(system, question))
        clean, problem = validate(sql)
        if problem:
            print(f"  NO VALID SQL ({problem}): {sql[:200]}")
            tally.append((tag, "NO SQL"))
            continue
        print("  agent SQL:", " ".join(clean.split()))
        try:
            got = query("chinook_cryptic", clean)
        except psycopg2.Error as e:
            print("  DATABASE ERROR:", (e.pgerror or str(e)).strip())
            tally.append((tag, "ERROR"))
            continue
        want = query("chinook_original", key_sql)
        ok = numbers(got) == numbers(want)
        print("  agent result:", got[:5])
        print("  key result:  ", want[:5])
        print("  ->", "PASS" if ok else "FAIL")
        tally.append((tag, "PASS" if ok else "FAIL"))

    print("\nSUMMARY")
    for tag, outcome in tally:
        print(f"  {tag:<12} {outcome}")


if __name__ == "__main__":
    main()