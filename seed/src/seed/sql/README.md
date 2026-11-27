# Report queries

Standalone, read-only queries used by `python -m seed stats`, loaded by name with
`seed.queries.sql("<name>")`. Each one names its result columns; the Python side reads rows
as dicts.

Run them by hand in psql (`docker compose exec postgres psql -U people`). Files that take
parameters list them in a `-- params:` header; in psql, replace the `%(name)s` placeholder
with a literal (example given in each file).

Short or dynamic statements (COPY per table, TRUNCATE, setval, API/worker queries) stay
inline next to the code that runs them.
