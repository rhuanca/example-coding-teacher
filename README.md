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

To change a password: `uv run teacher set-password sam` (works while the app
runs; no restart needed).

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
| `TEACHER_GENERATE_MODEL` | `claude-sonnet-5-5` | Model for exercise suggestions. |
| `TEACHER_DAILY_LLM_CAP` | `12` | AI calls allowed per day, reviews and suggestions together (local midnight). |
| `TEACHER_PARENT_NAME` | `Dad` | What the kid's pages call the parent. |
| `TEACHER_WAITING_TEXT` | "Dad is looking at your code…" | What the kid reads while his code waits for you, such as "Dad reads your code in the evening." |
| `TEACHER_INSECURE_COOKIES` | unset | `1` allows the login cookie over plain http. |
| `TEACHER_PUBLIC_URL` | unset | `https://…` address; the app then answers only to that host. |
| `TEACHER_ACCESS_TEAM_DOMAIN` | unset | Cloudflare Access team domain, bare. With the next one, every page needs a valid Access sign-in. |
| `TEACHER_ACCESS_AUD` | unset | The Access application's AUD tag. |

Set a monthly spend limit in the Anthropic Console as a backstop to the daily cap.

## Exercise suggestions

On the parent page, "Suggest 2 exercises" asks the AI for two exercises for
the next step on the learning path (shown above the button). You can pick
another skill or kind, and add an extra wish such as "about trains". The AI
sees what the kid has learned, past exercise titles and your recent messages
to the kid. Suggestions wait under "Suggested by the AI" until you edit and
add them (one by one, or "Add all"), or discard them; nothing reaches the kid
before that. In Telegram, `/new` (or `/new trains`) does the same, with Add
and Discard buttons.

Reviews start with one line on what works well, then zero, one or two changes.
You can edit or drop each part before sending.

## The kid's pages

- Every exercise on the path starts the same way: the level and skill, the
  steps of the skill as boxes (done, now), "Today you practise: …", and
  "Words and an example" (folded).
- **Predict**: he writes what the program prints, then sees his answer next to
  what Python prints, with the first difference underlined (never "wrong").
  Then he runs it on his computer and says whether it printed the same; a
  "no" tells you to check the stored answer. No AI, no step for you.
- **Order the lines**: the lines come mixed up (always the same way); he picks
  the line for each place. "4 of 7 lines are in the right place"; after 3
  checks the page shows the right order.
- **Fix the bug** and **Change it** start with the program in the code box.
- **My path**: the current level, the next project, "Things I can do" (it
  never shrinks), and all levels behind a button. No points or streaks.
- **Not today** moves an exercise to tomorrow; **Only one today** keeps one.
  You get a quiet Telegram message.
- **Coming next** on Today shows the next new skill with an example.
- **Pictures**: a change can come with one picture, drawn from data and never
  by running code: his lines marked ("← look here"), a before/after (only for
  names and layout, never the fix of logic), a value table, or a grid. You see
  it before sending and can untick "Show this picture to the kid" (on the web;
  Telegram says which change has one and sends it).
- **Value tables**: Predict and Fix the bug exercises come with a table of how
  the variables change. Predict shows it after he answers; Fix the bug has it
  folded as help. Untick "Keep the value table" on the draft to leave it out.

## Learning path

`src/coding_teacher/curriculum.toml` is the ladder: levels in order, each with
skills, the kinds of exercise per skill (predict, order the lines, fix the bug,
change it, make it) and an "I can …" sentence. The comments at its top explain
the rules. After editing it, check it and redeploy:

```bash
uv run teacher check-curriculum
```

`teacher serve` refuses to start with an invalid ladder.

Tell the app what the kid already knows, so suggestions start at the right
step (level ids such as `L1`, or skill ids such as `elif`):

```bash
uv run teacher mark-known L1
uv run teacher mark-known --undo elif   # remove a mark
```

You can also mark skills on the **Plan** page. The parent menu has:

- **Plan**: each level and skill (not started, working on it, can do it,
  knows it), the next step, and buttons to mark a skill known or skip to
  Make it.
- **History**: finished exercises, with review rounds, the kinds of change
  sent, and whether he solved it on his own.
- **Progress**: "on his own" per level, the kinds of change that come back
  often, how spaced reviews went, and exercises per week.

When a Make-it exercise or a review finishes, you answer "Did he solve it on
his own?" (pre-filled; also asked in Telegram). Two Make-its on his own, on
different days, make a skill "can do".

## Level projects

After the skills of a level come its project (the `capstone` in
`curriculum.toml`), one milestone at a time; the next level starts when the
project is finished. `teacher check-curriculum` lists the milestones.

- A milestone is a Make-it exercise. "Suggest" gives the same milestone twice:
  the second with more help. Add one ("Add all" is hidden).
- Help fades as he climbs: L2–L5 get a skeleton (comment lines, empty
  functions), L6–L9 the names of the functions, L10 only the goal. Milestone 1
  starts with writing his plan as comment lines.
- Each milestone starts from his last version, shown as "Your program so far"
  and already in his code box. "My game, version 2" starts from version 1.
- Milestones do not ask "solved on his own?".
- The Plan page shows each project's milestones (done, now, next) and can mark
  a project not needed. My path shows it as a checklist; Progress keeps his
  finished programs under "His programs".

## Telegram (optional)

The bot sends the parent each review when it is ready (the kid's code as a
`.py` file, then the two suggestions) with buttons: Send, Edit, Drop / Bring
back, Ask the AI again, Mark as done. It also says when a review failed and
when the kid sent the final version. `/today` lists the day's exercises and
re-sends reviews and suggestions that wait for you; `/cancel` stops an edit;
`/new` asks the AI for two new exercises. It answers only
you, in your private chat with it, and ignores everyone else.

What you see is what the kid gets: a button pressed on an older copy of a
review (after an edit, or after a server restart) does nothing and the bot
sends the current version. Edits typed in Telegram are kept in memory, so a
restart brings back the AI's drafts.

1. In Telegram, talk to @BotFather: `/newbot`, then copy the token.
   Also send it `/setjoingroups` → Disable, so nobody can add the bot to a group.
2. Send your new bot any message, then (with `teacher serve` stopped):
   ```bash
   export TELEGRAM_BOT_TOKEN=...
   uv run teacher telegram-chat-id      # prints your chat id
   ```
3. Add both to `.env` and start `teacher serve` as usual:

| Setting | Meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | From @BotFather. Sent only to api.telegram.org. |
| `TELEGRAM_PARENT_CHAT_ID` | Your own chat id (a positive number; groups are refused). |
| `TEACHER_PUBLIC_URL` | Optional, `https://…`. Adds an "Open in web" button. |

Without these settings the app runs without the bot.

## Deploy

See [DEPLOY.md](DEPLOY.md): a systemd user service (`./deploy.sh`), nightly
backups (`teacher backup`), and Cloudflare Tunnel + Access in front.

## Test

```bash
uv run python -m unittest discover -s tests -t .
```
