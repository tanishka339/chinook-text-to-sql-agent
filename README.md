# Chinook Text-to-SQL Agent

A prototype that turns an English question into SQL, validates it, and runs it
read-only against a cryptic Postgres copy of the Chinook database. A YAML
semantic layer tells the model what the cryptic columns mean.

## How it works

question -> semantic layer text -> local LLM (Ollama) -> extract SQL ->
validate (single SELECT) -> run as read-only role (10 s timeout, 50-row cap) -> result

- `semantic/semantic_layer_postgres.yaml`: working copy of the semantic layer. Only `status: verified` entries should reach the model. `--include-draft` is a development-only switch.
- `semantic_layer.py`: loads the YAML, filters by status, resolves join labels, builds the prompt context.
- `llm_backend.py`: swappable model backend (Ollama with qwen2.5-coder:3b at temperature 0 by default, or Gemini).
- `agent.py`: system prompt, SQL extraction, validator, read-only execution.
- `smoke_tests.py`: my own development tests (not the gold set). Compares results against the original Chinook.
- `skills/chinook-sql/SKILL.md`: instructions for writing Chinook SQL. Ollama does not load skills, so `agent.py --skill` adds the text to the prompt.
- `eval/`: automated evaluation with pytest. `questions.yaml` holds the development questions and saved answers, `held_out.yaml` holds our own held-out questions.
- `agent_trace.py`: records what the agent did for each question, and shows it.
- `scripts/make_cryptic_chinook.py`: builds the cryptic SQLite from the original.
- `scripts/load_to_postgres.py`: loads a SQLite file into Postgres.

## Setup

1. Install Python 3.11, PostgreSQL, and Ollama. Run `ollama pull qwen2.5-coder:3b`.
2. `pip install psycopg2-binary pyyaml requests pytest`
3. Put the original `Chinook.Sqlite` in `data/` (not included in this repo).
4. Build and load (set `PGPASSWORD` to your Postgres admin password first):

```
python scripts\make_cryptic_chinook.py data\Chinook.Sqlite data\chinook_cryptic.sqlite
python scripts\load_to_postgres.py data\chinook_cryptic.sqlite chinook_cryptic
python scripts\load_to_postgres.py data\Chinook.Sqlite chinook_original --lowercase
```

5. Create the read-only role (run as the admin user; repeat the GRANTs in each database):

```sql
CREATE ROLE agent_ro LOGIN PASSWORD 'choose-a-password';
ALTER ROLE agent_ro SET default_transaction_read_only = on;
ALTER ROLE agent_ro SET statement_timeout = '10s';
GRANT CONNECT ON DATABASE chinook_cryptic TO agent_ro;
GRANT USAGE ON SCHEMA public TO agent_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO agent_ro;
```

6. Set the password for the session (never commit it): `set AGENT_RO_PASSWORD=...`

## Run

```
python agent.py --include-draft
python agent.py --include-draft --skill
python smoke_tests.py
```

### See what the agent did

Every question to `agent.py`, and every question in the evaluation, is saved as a trace: the model and prompt used, the model's full reply, the SQL, the validator's decision, the database result or error, and the time each step took.

```
python agent_trace.py                 list the latest 20 traces
python agent_trace.py --failed        only the ones that did not give an answer
python agent_trace.py last            show the latest one, step by step
python agent_trace.py a1b2c3          show one, using its id from the list
python agent_trace.py last --prompt   also print the full prompt the model saw
```

`ANSWERED` means the SQL ran, not that the answer is right. Only the evaluation checks answers, and shows `PASS` or `WRONG RESULT`. In the evaluation's JSON files, `trace` is the id of the matching trace.

Traces are files in `traces/`, which git ignores. They include questions and the first 5 result rows, so treat them like the data itself. The database passwords and Gemini key are replaced with `[hidden]`. Nothing deletes old traces, so delete the folder when you want to. `python agent.py --no-trace` turns them off.

### Optional: Gemini

`python agent.py --include-draft --gemini` uses Google's Gemini API instead of the local model. Create a key in [Google AI Studio](https://aistudio.google.com/apikey) in a project with billing off, then run `set GEMINI_API_KEY=...` (never commit it). The question and the semantic layer text go to Google; query results do not. Google may use free-tier content to improve its products, so use it with Chinook only, never client data.

## Evaluate

`agent_ro` needs the GRANTs in both databases, because the saved answers are checked against `chinook_original`.

```
pytest -k answer_key                  check the saved answers, no model needed
pytest --label baseline               run the development questions
pytest --skill --label with-skill     same questions, with the skill in the prompt
pytest --model qwen2.5-coder:7b       another local model
pytest --backend gemini               Gemini, needs GEMINI_API_KEY
pytest --semantic                     the semantic layer question bank
pytest --held-out                     held-out questions, only after tuning
pytest --semantic --held-out          the bank's own held-out questions, only after tuning
```

Each run saves the SQL, whether it compiled, the timings and the result of every question to a JSON file in `eval/results/`, and adds one line to `eval/results/history.csv`. Change one thing between runs. Only compare the scores of two runs that have the same `questions_version`; `yaml_version` and `skill_version` show what else changed.

### Semantic layer question bank

`eval/semantic_questions.yaml` has 45 questions that each test one part of the semantic layer, and `eval/semantic_held_out.yaml` has 12 more on the same gaps. Each question names the YAML entry it tests (`probes`) and what to look at when the agent fails (`if_wrong`). Most also save a likely mistake and the number it returns, so a failed run can say "this is the mistake saved as wrong_sql".

To use it: run `pytest --semantic`, pick one failure, change the one YAML entry it points to (as `draft`), and run both sets again. For an undocumented table or undefined term the right answer is UNKNOWN until the layer covers it. `meanings` holds the answers for later.

Three definitions cannot be tested by comparing results on Chinook, because the right and wrong columns hold the same values: billing country and customer country never differ, the price on every invoice line equals the list price, and every line has a quantity of 1.

## Status

- Smoke tests: 4 of 5 pass. The failure is a loud join error, not a silent wrong number.
- All semantic layer tables, columns and joins are still `draft`, so verified-only mode gives the model no schema.
- Known gaps: crude validator, no retry loop, gold set not run yet.