"""Load a SQLite database into Postgres.
Usage: python scripts\\load_to_postgres.py <sqlite_file> <pg_database> [--lowercase]
Needs the PGPASSWORD environment variable. Re-runnable: drops and rebuilds the database.
"""
import argparse
import os
import sqlite3
import sys

import psycopg2
from psycopg2 import sql
from psycopg2.extras import execute_values

PG_HOST, PG_PORT, PG_USER = "localhost", 5432, "postgres"

# SQLite stores these as TEXT; in Postgres they should be real timestamps.
TYPE_OVERRIDES = {("inv", "inv_dt"): "TIMESTAMP", ("emp", "hire_dt"): "TIMESTAMP"}


def connect(dbname):
    pw = os.environ.get("PGPASSWORD")
    if not pw:
        sys.exit("Set your password first:  set PGPASSWORD=your_password")
    return psycopg2.connect(host=PG_HOST, port=PG_PORT, user=PG_USER,
                            password=pw, dbname=dbname)


def recreate_database(dbname):
    conn = connect("postgres")          # connect to the default admin database
    conn.autocommit = True              # CREATE DATABASE can't run inside a transaction
    with conn.cursor() as cur:
        cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(dbname)))
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
    conn.close()


def pg_type(table, column, sqlite_type):
    if (table, column) in TYPE_OVERRIDES:
        return TYPE_OVERRIDES[(table, column)]
    t = sqlite_type.upper()
    if t.startswith("INT"):
        return "INTEGER"
    if t.startswith(("NUMERIC", "DECIMAL")):
        return sqlite_type              # keeps e.g. NUMERIC(10,2)
    if t.startswith("DATETIME"):
        return "TIMESTAMP"
    return "TEXT"                       # NVARCHAR(120), TEXT, ... all become TEXT


def load(sqlite_path, dbname, lowercase):
    fix = (lambda s: s.lower()) if lowercase else (lambda s: s)
    src = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    recreate_database(dbname)
    pg = connect(dbname)
    cur = pg.cursor()

    tables = [r[0] for r in src.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]

    for t in tables:
        cols = src.execute(f'PRAGMA table_info("{t}")').fetchall()  # (cid,name,type,notnull,default,pk)
        defs = []
        for _, cname, ctype, notnull, _, _pk in cols:
            d = sql.SQL("{} {}").format(sql.Identifier(fix(cname)),
                                        sql.SQL(pg_type(t, cname, ctype)))
            defs.append(d + sql.SQL(" NOT NULL") if notnull else d)
        pk_cols = [c[1] for c in sorted((c for c in cols if c[5]), key=lambda c: c[5])]
        if pk_cols:
            defs.append(sql.SQL("PRIMARY KEY ({})").format(
                sql.SQL(", ").join(sql.Identifier(fix(c)) for c in pk_cols)))
        cur.execute(sql.SQL("CREATE TABLE {} ({})").format(
            sql.Identifier(fix(t)), sql.SQL(", ").join(defs)))

        rows = src.execute(f'SELECT * FROM "{t}"').fetchall()
        if rows:
            insert = sql.SQL("INSERT INTO {} VALUES %s").format(sql.Identifier(fix(t)))
            execute_values(cur, insert.as_string(pg), rows)
    pg.commit()

    print(f"Loaded into Postgres database '{dbname}':")
    for t in tables:
        a = src.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        cur.execute(sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(fix(t))))
        b = cur.fetchone()[0]
        print(f"  {t:<14} sqlite {a:>6}  postgres {b:>6}  {'ok' if a == b else 'MISMATCH'}")
    pg.close()
    src.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("sqlite_file")
    p.add_argument("pg_database")
    p.add_argument("--lowercase", action="store_true")
    a = p.parse_args()
    if not os.path.exists(a.sqlite_file):
        sys.exit(f"Not found: {a.sqlite_file}")
    load(a.sqlite_file, a.pg_database, a.lowercase)