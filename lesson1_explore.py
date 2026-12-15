import sqlite3

con = sqlite3.connect("data/chinook.sqlite")

print("== Tables, row counts, columns ==")
for (t,) in con.execute("select name from sqlite_master where type='table' order by name"):
    n = con.execute(f'select count(*) from "{t}"').fetchone()[0]
    cols = [c[1] for c in con.execute(f'pragma table_info("{t}")')]
    print(f"{t}: {n} rows")
    print("   ", cols)

print("\n== Declared foreign keys ==")
for t in ["Invoice", "InvoiceLine", "Customer"]:
    print(t, con.execute(f'pragma foreign_key_list("{t}")').fetchall())

print("\n== Two sample invoices ==")
for row in con.execute("select * from Invoice limit 2"):
    print(row)

print("\n== Money check ==")
print(con.execute("select round(sum(Total), 2) from Invoice").fetchone())
print(con.execute("select round(sum(UnitPrice * Quantity), 2) from InvoiceLine").fetchone())

print("\n== Country values ==")
print(con.execute("select distinct Country from Customer order by Country limit 8").fetchall())

print("\n== Media types ==")
print(con.execute("select * from MediaType").fetchall())