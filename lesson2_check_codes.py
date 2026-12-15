import sqlite3

conn = sqlite3.connect("data/chinook_cryptic.sqlite")

print(conn.execute("SELECT DISTINCT cntry_cd FROM cust ORDER BY 1").fetchall())
print(conn.execute("SELECT DISTINCT mdtp_cd FROM trk").fetchall())
print(conn.execute("SELECT tot_cents FROM inv LIMIT 3").fetchall())

conn.close()