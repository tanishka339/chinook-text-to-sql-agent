---
name: chinook-sql
description: Writes one read-only PostgreSQL SELECT that answers a business question about the Chinook music store (customers, invoices, revenue, tracks, genres, playlists, employees). Use for any question that needs a number, list or ranking from the Chinook database. Do not use for general knowledge, or for requests to change data.
metadata:
  status: draft
---

# Answering Chinook questions with SQL

The table descriptions, joins, metrics and vocabulary come from the semantic
layer. This skill says how to use them. Work through these steps silently, then
return only the SQL.

## 1. Settle the meaning first

- Match each business word to METRICS or VOCABULARY and use that definition exactly.
- If a word has no definition there and could be measured in more than one way,
  reply UNKNOWN. Do not pick a meaning.
- If the answer needs a table or column that is not listed, reply UNKNOWN.

## 2. Decide what one row of the answer is

- "How many" and "what is the total" return one row.
- "For each X" and "by X" return one row per X: GROUP BY the id of X as well as
  its name, because names can repeat.

## 3. Use the fewest tables

- Start from the table that holds the number being asked for.
- Join another table only if you select, filter or group by one of its columns.
- Copy joins from JOINS. Define every alias before you use it.

## 4. Do not count rows twice

- A join from one row to many rows repeats the "one" side. Never SUM an
  invoice-level amount after joining to invoice lines.
- Use line amounts when the question breaks sales down by track or genre.
  Use invoice amounts alone when it does not.
- Count things with COUNT(DISTINCT id) if a join can repeat them.

## 5. Common shapes

- "Never" or "without": use NOT EXISTS.
- "Which X has the most": return the name and the number, and keep ties by
  using RANK() and filtering to rank 1.
- "The top X in each Y": aggregate in a CTE, then RANK() OVER (PARTITION BY y
  ORDER BY total DESC), then filter to rank 1 outside the CTE.
- "Running total": aggregate per period in a CTE, then
  SUM(total) OVER (ORDER BY period).
- "Percentage": 100.0 * part / NULLIF(whole, 0).

## 6. Check before answering

- One SELECT (it may start with WITH), PostgreSQL syntax only.
- Every table and column appears in the description.
- Money is in dollars, not cents.
- No email addresses. Person names only if the question asks for people.
