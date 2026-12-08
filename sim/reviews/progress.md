# Progress review: the 8-day test run

**Verdict.** The kid met the goal on "learn to program": 12 exercises finished in 8 days, one L2 project finished, and f-strings at "can do". He met it partly on "debug": 5 real mistakes and 1 Fix-the-bug exercise, but the app saw only 2 of the 5. Nothing tested "improve his code". Every role did its job, and the journal matches the database exactly. But on milestones the dad did much of the AI's work. The run also skipped the spaced review, Order the lines and the project plan (milestone 0), and it ran at L2, not L3.

Sources: `sim/JOURNAL.md`, `sim/sim.db` (read-only), `sim/COMMANDS.md`, the plan, commits `2a2ce3f` (E) and `bed0e88` (F).

## 1. The kid against the goal

| Day | Finished | Kind | AI calls |
|---|---|---|---|
| 1 | 2 | Predict ×2 | 1 |
| 2 | 2 | Change it ×2 | 3 |
| 3 | 2 | Make it ×2 | 3 |
| 4 | 2 | Make it, Fix the bug | 5 |
| 5 | 1 (+1 Not today) | Milestone 1 | 3 |
| 6–8 | 1 a day | Milestones 2–4 | 1, 3, 2 |

- **Pace:** two a day on days 1–4. Days 5–8 had one milestone a day, but each was bigger (247 → 886 characters, a 32-line program). The dad chose one a day.
- **Mistakes:** five, all different (a space, an `f`, a full stop, a colon, a copied number), so no bug recurred. One theme did: **exact text and punctuation** caused 3 of the 5. Day 7 was new: he broke working code while refactoring it.
- **Debugging:** he fixed 3 himself before sending, the last one from a SyntaxError. Reviews caught 2, and on day 7 he found the fix by running a test. His one Fix-the-bug exercise went step by step and came out right.
- **Independence:** "on his own" is Yes for 3 of 3 Make-its, including exercise 7, which needed one formatting change. Review rounds average 1.3.
- **What the numbers can't show:**
  - Only his final code is stored, so his 3 self-fixes are invisible to the review and the stats.
  - The kid agent says his mistakes were "probably too clean": he never got stuck or broke one thing while fixing another.
  - **Dad's praise mostly went unread:** `seen_by_kid_at` is NULL for 8 of 12 feedback rows, including day 6's "That is real debugging". The journal doesn't mention this.
  - No change ever asked him to improve working code. There were 10 reviews with no change; the 2 changes were fixes.

## 2. Did every role do its job?

**The dad: yes.**
- He answered all 12 reviews and rewrote every praise (`parent_action` = `own_text`).
- He answered "on his own?" honestly, noting he answers "from what I didn't see".
- He edited almost every draft and discarded 6 of 18 for good reasons.
- On day 7 he owned the test case he had missed.

**The AI: partly.**
- *Followed the rules:*
  - Every review had specific praise and 0–1 changes.
  - Pictures came only with the 2 changes, as `highlight` on lines 4 and 18. That suited one wrong line.
  - Predict exercises 1–2 and Fix exercise 8 came with value tables.
  - His version was carried between all milestones. Milestone 4's drafts hold his round-2 code (`price = 4`).
  - The day-7 review caught a slip that the dad's checks missed.
- *Ignored the dad on milestones:*
  - Day 5: duplicated Step comments.
  - Day 7: the Step numbering and checks were ignored, and the "more help" draft silently changed the discount rule.
  - Day 8: one draft changed the rule, and the other dropped his checks.
- *Wrote for the wrong reader:* "Copy into your editor" when the box is pre-filled, and `{x=}` syntax he has never seen.

**The operator: yes, with small slips.**
- **Logging:** every command is in `COMMANDS.md` with time and description. The one command run before the hook was active is noted at the top. Each day is journalled, and the 7 `next_day.py` runs match the stored dates 12-01 → 12-08.
- **Ground rules kept:**
  - Nothing installed: no apt, pip or systemd.
  - Nothing written outside this folder except the scratchpad.
  - `teacher.db` never named.
  - The API key never read; the smoke test used a dummy.
  - No `src/` edits after Phase F.
  - The database changed only through the app and `next_day.py`.
  - 21 AI calls, at most 5 a day, against a cap of 40.
- **Separate pages:** `browser.py kid` never opened `/parent`, and `browser.py dad` never opened `/kid`.
- **Slip, self-reported:** on day 2 he told the dad about the kid's private fix.
- **Not done yet:** the server is still listening on 8765, and `sim/` is uncommitted. Both are planned for after the reviews.

**Cross-check: no number disagrees.**
- **AI calls:** 9 generate and 12 review. Tokens 55,764 in and 18,648 out, which the journal rounds to 55.8k and 18.6k.
- **Counts:** 12 exercises done, 12 submissions, 18 drafts with 6 discarded, `on_own` set on exercises 5–7, and `integrity_check` ok.
- **The day-5 bug:** exercise 8 finished one second after exercise 7, as the journal says.
- **A date that only looks wrong:** "Assigned 2026-12-09" against 12-06 in the database comes from the date shift plus Not today.
- **Left out of the journal:** the unread praise, and that the run took about 25 real minutes.

## 3. Plan completeness

| Plan item | Status | Evidence |
|---|---|---|
| Scripts, personas, hook, two persistent agents | Done | `sim/`, journal |
| Two a day for ~8 days | Partly | Days 1–4 only |
| Predict, Fix, Change it, Make it | Done | Exercises 1–8 |
| Order the lines | **Not done** | No `parsons` exercise |
| Pictures | Partly | `highlight` only; none on Change it or Order the lines |
| "On his own?" | Done | Exercises 5–7 |
| Spaced review | **Not done** | Day-5 bug: the next review is 12-14 |
| Day 5: mark L2 and most of L3 known | Partly | L2 only |
| L3 project | **Changed** | The project was L2; L3 was never reached |
| Milestone 0 (his plan) | **Not done** | Folded into milestone 1 by Phase F, then removed by the dad |
| Carrying his version | Done | All four milestones |
| Not today | Done | Day 5 |
| Only one today | **Not done** | Never pressed |
| Reviews, commit, stop the server | In progress | |

- **Phase E: done.** Everything planned is built:
  - `visuals.py` is pure.
  - Every change has a required `aid`.
  - Predict and Fix come with value tables.
  - Schema 6 adds `feedback.visuals`.
  - Each picture has a checkbox, and the bot says which change has one.
  - Tests: 407 → 440.
  - The run used only `highlight`.
- **Phase F: done, with deviations.**
  - Built: milestones, `next_step` and `current_level` with projects, `previous_version`, help that fades by level, "Add all" hidden, the path checklist, "not needed", the portfolio. Tests: 440 → 469.
  - Milestone 0 became comment lines inside milestone 1.
  - F's columns went into schema 7, not the shared schema 6.
  - Two existing tests were changed on purpose, and the commit says so.
  - The Plan page shows "[now] Milestone 1" before L2's skills are done, and no test covers it.

## 4. What to test next time

1. **Spaced review:** fix the counting bug, then run until a 2-day review and a 7-day review actually arrive.
2. **The missing kinds and pictures:** Order the lines, Change it with a picture, a 2-change review, and the trace, before/after and grid pictures.
3. **An L3 project:** start from a milestone-0 plan, and carry a "version 2" from the previous level.
4. **The unused buttons:** Only one today, "not needed" for a project, "Mark the whole level known".
5. **A messier kid:** stuck, a fix that breaks something else, the wrong version sent, Not today twice, a Make-it that was not on his own.
6. **Praise reaching the kid:** check that `seen_by_kid_at` gets set.
7. **Improving code:** an "improve your code" task, and a review that suggests an improvement.
8. **Milestone drafts:** both must keep the dad's rules and checks.
9. **Telling the dad:** that Not today was pressed, and whether the kid opened an exercise.
