#!/usr/bin/env python3
"""
Build chinook_cryptic.sqlite from the original Chinook SQLite database.

The cryptic copy imitates an undocumented client database:
  - short, cryptic table and column names
  - no declared foreign keys (primary keys stay)
  - countries stored as ISO 3166-1 alpha-2 codes
  - media types stored as short codes (MediaType table dropped)
  - money stored as integer cents

The original database is opened read-only and never changed. It stays the
answer key: gold SQL runs against the original, system SQL against the copy.

Usage:
    python make_cryptic_chinook.py Chinook_Sqlite.sqlite chinook_cryptic.sqlite

Re-runnable: the output file is deleted and rebuilt each time. The script
stops with an error on any unmapped country or media type, and verifies row
counts and money totals at the end.
"""
import argparse
import os
import sqlite3
import sys

COUNTRY_TO_ISO = {
    "Argentina": "AR", "Australia": "AU", "Austria": "AT", "Belgium": "BE",
    "Brazil": "BR", "Canada": "CA", "Chile": "CL", "Czech Republic": "CZ",
    "Denmark": "DK", "Finland": "FI", "France": "FR", "Germany": "DE",
    "Hungary": "HU", "India": "IN", "Ireland": "IE", "Italy": "IT",
    "Netherlands": "NL", "Norway": "NO", "Poland": "PL", "Portugal": "PT",
    "Spain": "ES", "Sweden": "SE", "USA": "US", "United Kingdom": "GB",
}

MEDIA_TO_CODE = {
    "MPEG audio file": "MP3",
    "AAC audio file": "AAC",
    "Purchased AAC audio file": "PAAC",
    "Protected AAC audio file": "PRAAC",
    "Protected MPEG-4 video file": "PRM4V",
}

SCHEMA = """
CREATE TABLE art      (art_id INTEGER PRIMARY KEY, art_nm TEXT);
CREATE TABLE alb      (alb_id INTEGER PRIMARY KEY, alb_ttl TEXT NOT NULL, art_id INTEGER NOT NULL);
CREATE TABLE gnr      (gnr_id INTEGER PRIMARY KEY, gnr_nm TEXT);
CREATE TABLE trk      (trk_id INTEGER PRIMARY KEY, trk_nm TEXT NOT NULL, alb_id INTEGER,
                       mdtp_cd TEXT NOT NULL, gnr_id INTEGER, dur_ms INTEGER NOT NULL,
                       unit_prc_cents INTEGER NOT NULL);
CREATE TABLE plst     (plst_id INTEGER PRIMARY KEY, plst_nm TEXT);
CREATE TABLE plst_trk (plst_id INTEGER NOT NULL, trk_id INTEGER NOT NULL,
                       PRIMARY KEY (plst_id, trk_id));
CREATE TABLE emp      (emp_id INTEGER PRIMARY KEY, lst_nm TEXT NOT NULL, fst_nm TEXT NOT NULL,
                       ttl TEXT, rpt_to INTEGER, hire_dt TEXT);
CREATE TABLE cust     (cust_id INTEGER PRIMARY KEY, fst_nm TEXT NOT NULL, lst_nm TEXT NOT NULL,
                       co_nm TEXT, cty TEXT, st_cd TEXT, cntry_cd TEXT, eml TEXT NOT NULL,
                       sup_rep_id INTEGER);
CREATE TABLE inv      (inv_id INTEGER PRIMARY KEY, cust_id INTEGER NOT NULL, inv_dt TEXT NOT NULL,
                       bill_cntry_cd TEXT, tot_cents INTEGER NOT NULL);
CREATE TABLE inv_ln   (inv_ln_id INTEGER PRIMARY KEY, inv_id INTEGER NOT NULL, trk_id INTEGER NOT NULL,
                       unit_prc_cents INTEGER NOT NULL, qty INTEGER NOT NULL);
"""

# cryptic table -> (original table, SELECT that produces the cryptic rows)
# Python-side transforms (codes, cents) are applied by name in TRANSFORMS.
COPY = [
    ("art", "Artist", "SELECT ArtistId, Name FROM Artist"),
    ("alb", "Album", "SELECT AlbumId, Title, ArtistId FROM Album"),
    ("gnr", "Genre", "SELECT GenreId, Name FROM Genre"),
    ("trk", "Track",
     "SELECT t.TrackId, t.Name, t.AlbumId, m.Name, t.GenreId, t.Milliseconds, t.UnitPrice "
     "FROM Track t JOIN MediaType m ON m.MediaTypeId = t.MediaTypeId"),
    ("plst", "Playlist", "SELECT PlaylistId, Name FROM Playlist"),
    ("plst_trk", "PlaylistTrack", "SELECT PlaylistId, TrackId FROM PlaylistTrack"),
    ("emp", "Employee",
     "SELECT EmployeeId, LastName, FirstName, Title, ReportsTo, HireDate FROM Employee"),
    ("cust", "Customer",
     "SELECT CustomerId, FirstName, LastName, Company, City, State, Country, Email, SupportRepId "
     "FROM Customer"),
    ("inv", "Invoice",
     "SELECT InvoiceId, CustomerId, InvoiceDate, BillingCountry, Total FROM Invoice"),
    ("inv_ln", "InvoiceLine",
     "SELECT InvoiceLineId, InvoiceId, TrackId, UnitPrice, Quantity FROM InvoiceLine"),
]


class MappingError(Exception):
    pass


def to_cents(value):
    if value is None:
        return None
    return int(round(float(value) * 100))


def to_iso(value):
    if value is None:
        return None
    if value not in COUNTRY_TO_ISO:
        raise MappingError(f"Unmapped country: {value!r}. Add it to COUNTRY_TO_ISO.")
    return COUNTRY_TO_ISO[value]


def to_media(value):
    if value not in MEDIA_TO_CODE:
        raise MappingError(f"Unmapped media type: {value!r}. Add it to MEDIA_TO_CODE.")
    return MEDIA_TO_CODE[value]


# cryptic table -> {column position: transform}
TRANSFORMS = {
    "trk": {3: to_media, 6: to_cents},
    "cust": {6: to_iso},
    "inv": {3: to_iso, 4: to_cents},
    "inv_ln": {3: to_cents},
}


def build(src_path, dst_path):
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    if os.path.exists(dst_path):
        os.remove(dst_path)
    dst = sqlite3.connect(dst_path)
    dst.executescript(SCHEMA)

    for table, _orig, sql in COPY:
        rows = src.execute(sql).fetchall()
        fns = TRANSFORMS.get(table, {})
        out = []
        for r in rows:
            r = list(r)
            for pos, fn in fns.items():
                r[pos] = fn(r[pos])
            out.append(r)
        marks = ",".join("?" * len(out[0])) if out else ""
        if out:
            dst.executemany(f"INSERT INTO {table} VALUES ({marks})", out)
    dst.commit()
    return src, dst


def verify(src, dst):
    problems = []

    def one(conn, sql):
        return conn.execute(sql).fetchone()[0]

    # 1. Row counts
    for table, orig, _ in COPY:
        a, b = one(src, f'SELECT COUNT(*) FROM "{orig}"'), one(dst, f"SELECT COUNT(*) FROM {table}")
        status = "ok" if a == b else "MISMATCH"
        print(f"  {orig:<14} {a:>6}  ->  {table:<9} {b:>6}  {status}")
        if a != b:
            problems.append(f"Row count {orig} {a} vs {table} {b}")

    # 2. Money totals, compared in cents
    checks = [
        ("Invoice totals",
         "SELECT CAST(ROUND(SUM(Total) * 100) AS INTEGER) FROM Invoice",
         "SELECT SUM(tot_cents) FROM inv"),
        ("Line revenue",
         "SELECT CAST(ROUND(SUM(UnitPrice * Quantity) * 100) AS INTEGER) FROM InvoiceLine",
         "SELECT SUM(unit_prc_cents * qty) FROM inv_ln"),
        ("Track list prices",
         "SELECT CAST(ROUND(SUM(UnitPrice) * 100) AS INTEGER) FROM Track",
         "SELECT SUM(unit_prc_cents) FROM trk"),
    ]
    for name, a_sql, b_sql in checks:
        a, b = one(src, a_sql), one(dst, b_sql)
        status = "ok" if a == b else "MISMATCH"
        print(f"  {name:<18} {a:>8} cents  vs {b:>8} cents  {status}")
        if a != b:
            problems.append(f"{name}: {a} vs {b}")

    # 3. Each invoice total equals the sum of its lines (catches per-row rounding drift)
    bad = one(dst, """
        SELECT COUNT(*) FROM inv i
        JOIN (SELECT inv_id, SUM(unit_prc_cents * qty) s FROM inv_ln GROUP BY inv_id) l
          ON l.inv_id = i.inv_id
        WHERE l.s <> i.tot_cents""")
    print(f"  Invoices whose total != sum of lines: {bad}  {'ok' if bad == 0 else 'MISMATCH'}")
    if bad:
        problems.append(f"{bad} invoices where tot_cents != sum of lines")

    # 4. No declared foreign keys
    fks = sum(len(dst.execute(f"PRAGMA foreign_key_list({t})").fetchall()) for t, _, _ in COPY)
    print(f"  Declared foreign keys in copy: {fks}  {'ok' if fks == 0 else 'MISMATCH'}")
    if fks:
        problems.append("Copy has declared foreign keys")

    # 5. Same answer to a sample question on both databases
    a = src.execute("""
        SELECT g.Name, ROUND(SUM(l.UnitPrice * l.Quantity), 2)
        FROM InvoiceLine l JOIN Track t ON t.TrackId = l.TrackId
        JOIN Genre g ON g.GenreId = t.GenreId
        GROUP BY g.Name ORDER BY 2 DESC, 1""").fetchall()
    b = dst.execute("""
        SELECT g.gnr_nm, ROUND(SUM(l.unit_prc_cents * l.qty) / 100.0, 2)
        FROM inv_ln l JOIN trk t ON t.trk_id = l.trk_id
        JOIN gnr g ON g.gnr_id = t.gnr_id
        GROUP BY g.gnr_nm ORDER BY 2 DESC, 1""").fetchall()
    same = a == b
    print(f"  Revenue by genre, original vs cryptic: {'same' if same else 'DIFFERENT'}")
    if not same:
        problems.append("Revenue by genre differs between databases")

    return problems


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("source", help="Original Chinook SQLite file (read only)")
    p.add_argument("output", help="Cryptic SQLite file to create")
    args = p.parse_args()

    if not os.path.exists(args.source):
        sys.exit(f"Source not found: {args.source}")
    if os.path.abspath(args.source) == os.path.abspath(args.output):
        sys.exit("Output must be a different file from the source.")

    try:
        src, dst = build(args.source, args.output)
    except MappingError as e:
        if os.path.exists(args.output):
            os.remove(args.output)
        sys.exit(f"Stopped: {e}")

    lo, hi = dst.execute("SELECT MIN(inv_dt), MAX(inv_dt) FROM inv").fetchone()
    print(f"Built {args.output}")
    print(f"Invoice dates in this copy: {lo} to {hi}")
    print("Verification:")
    problems = verify(src, dst)
    src.close()
    dst.close()
    if problems:
        print("\nFAILED:")
        for x in problems:
            print("  -", x)
        sys.exit(1)
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
