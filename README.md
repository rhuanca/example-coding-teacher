# Coding Teacher

A small web app for teaching a kid Python. The kid sends code for an exercise,
Claude suggests exactly two improvements, the parent edits or approves them,
and only the parent's message reaches the kid. At most two review rounds; the
third send is the final version and finishes the exercise.

One Python process: FastAPI with server-rendered pages, SQLite (stdlib
`sqlite3`). The kid's code is never run on the server.

## Set up

```bash
uv sync
uv run teacher init-db                      # creates teacher.db
uv run teacher add-user dad --role parent   # asks for a password
uv run teacher add-user sam --role kid
```

There is no signup page. Users exist only if added with `add-user`.

## Run

```bash
export TEACHER_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export ANTHROPIC_API_KEY=...          # sent only to api.anthropic.com
export TEACHER_INSECURE_COOKIES=1     # only for plain-http local testing
uv run teacher serve                  # http://127.0.0.1:8000
```

| Setting | Default | Meaning |
|---|---|---|
| `TEACHER_SESSION_SECRET` | (required) | Signs the login cookie. At least 32 characters. |
| `ANTHROPIC_API_KEY` | (required) | Claude API key. |
| `TEACHER_DB` | `teacher.db` | SQLite file (or `--db`). |
| `TEACHER_REVIEW_MODEL` | `claude-opus-5-5` | Model for reviews. |
| `TEACHER_DAILY_LLM_CAP` | `12` | AI reviews allowed per day (local midnight). |
| `TEACHER_PARENT_NAME` | `Dad` | What the kid's pages call the parent. |
| `TEACHER_INSECURE_COOKIES` | unset | `1` allows the login cookie over plain http. |

Set a monthly spend limit in the Anthropic Console as a backstop to the daily cap.

## Test

```bash
uv run python -m unittest discover -s tests -t .
```
