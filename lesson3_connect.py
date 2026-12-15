import os
import psycopg2

conn = psycopg2.connect(host="localhost", port=5432, dbname="chinook_cryptic",
                        user="agent_ro", password=os.environ["AGENT_RO_PASSWORD"])
cur = conn.cursor()

cur.execute("SELECT COUNT(*) FROM cust")
print("customers:", cur.fetchone()[0])

cur.execute("SELECT SUM(tot_cents) / 100.0 FROM inv")
print("total revenue USD:", cur.fetchone()[0])

try:
    cur.execute("DELETE FROM cust")
except psycopg2.Error as e:
    print("write blocked:", e.pgerror.strip())

conn.rollback()
conn.close()