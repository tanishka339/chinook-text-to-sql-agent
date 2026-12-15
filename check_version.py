import sqlite3
con = sqlite3.connect("data/chinook.sqlite")
print(con.execute("select count(*) from sqlite_master where type='table'").fetchone())
print(con.execute("select count(*) from Customer").fetchone())
print(con.execute("select count(*), min(InvoiceDate), max(InvoiceDate) from Invoice").fetchone())