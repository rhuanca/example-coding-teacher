# UX review of the 8-day test run

*Reviewer: fleet:ux-advisor (read-only). Saved here by the operator, unchanged.*

**Verdict.** Both flows mostly work, and the kid side is calm and predictable. The worst
problems are places where the app says something untrue, to the kid ("Make the changes"
when there are none, "8 new messages" that don't exist) or to Dad ("Kid is fixing"). A
literal reader will act on those words. On top of that, Dad still does about two clicks
too many on the most common outcome, a correct first try.

*How I worked:* I read the journal and the kid/parent templates, `_macros.html` and
`style.css`, and looked at 14 screenshots. Each finding below is marked **[seen]**
(visible in a screenshot or recorded in the journal) or **[inferred]** (read from the
code, not seen rendered).

---

## Findings (worst first)

### 1. A praise-only message tells the kid to fix something, and tells Dad the kid is fixing.
- *What:* When the review has no change, the only way to get the praise to the kid is
  "Send to the kid (round 1 of 2)". After that, Dad's status reads "Kid is fixing · round
  1 of 2" **[seen: day2-20]**. On the kid's side, a sent message with no changes still uses
  the "you have changes" wording. Today says "You have a message from Dad. Make the changes
  and send your code again." The exercise page says "Send your new code / Make the changes
  above" (`kid/today.html:18-20`, `kid/exercise.html:196-197`) **[inferred: the run never
  caught the kid in this state, because Dad marked it done straight away]**.
- *Why it hurts:* An autistic 10-year-old will look for changes that don't exist, or send
  the same code again and wonder why. Dad needs 3 clicks (Send, open "Mark as done…",
  confirm) and passes through a false status on the way. The round-2 note "The kid's next
  code finishes the exercise" adds to the worry that the kid must send again.
- *Fix:* When `review.suggestions` is empty, make the main button **"Send praise and
  finish"**. It sends the praise and sets the exercise to DONE in one POST, and shows the
  on-his-own radio inline when `asks_on_own`. Keep "Send to the kid" for reviews that have
  changes. As a safety net, if a sent message has no changes, the kid sees "Dad sent you a
  message. Read it." and no "send again" form.

### 2. The kid's badge counts messages that can't be found.
- *What:* The badge reads "5 new messages" on a Today page where everything is finished
  **[seen: day5-32]**, and "8 new messages" at the end **[seen: day8-18]**.
  `unseen_feedback_count` (`service.py:206`) counts every message never opened, including
  praise on exercises Dad then marked done.
- *Why it hurts:* A literal child will search for 8 messages, find none, and either
  distrust the badge or get upset. It also grows every day.
- *Fix:* Count only messages on exercises still in FEEDBACK_SENT. Also mark messages seen
  when the done page shows them (see finding 5).

### 3. The picture cuts off exactly the place it points to.
- *What:* "Look at line 4." shows line 4 cut off at `…and has {sea`. The missing full stop
  and the "← look here" marker are both off the right edge **[seen: day4-36; same on Dad's
  side, day4-31]**. Task Help lines are cut the same way: `…like f"Hello` (day4-36) and
  `Help: or means the if is True when at least one of the two checks is` (day7-15). The
  cause is `pre.code { overflow-x: auto }` with no wrapping.
- *Why it hurts:* The change is about the end of the line, and the end of the line isn't on
  screen. A hidden scrollbar is not something a 10-year-old will discover. A Help sentence
  cut mid-word reads as broken or unfinished.
- *Fix:* For `.task-code`, and for `pre.code` inside `.aid`, set `white-space: pre-wrap;
  overflow-wrap: anywhere;`. Also move the marker into the gutter so it is always visible
  (`→  4 print(...)` instead of a suffix). Help lines are prose, so they should not be
  rendered as code at all (see finding 4).

### 4. Each indented task line becomes its own code box, prose included.
- *What:* `kid/exercise.html:69` turns every 4-space line into a separate `<pre>`. Day 7
  shows `print("Child ticket: 7 euros")`, then **`becomes`**, then `price = 7` as three
  separate code boxes. "The person types yes or no." and the Help sentence are also shown
  as code **[seen: day7-15, day2-32, day5-13]**. Dad edits a plain textarea and never sees
  this layout **[seen: day1-07]**.
- *Why it hurts:* Read literally, "becomes" is a line to type. Expected output on two lines
  ("Age: 8" / "Child ticket: 5 euros") looks like two unrelated things. Dad can't catch any
  of this because he has no preview.
- *Fix:* Put consecutive indented lines into one `<pre>`. Show Help lines as prose with a
  "Help:" label. Add a **"Show as the kid sees it"** toggle under each draft and under
  "Task".

### 5. The finished page hides the kid's own work and Dad's praise.
- *What:* On a finished exercise, "The program" shows the *starting* program. Dad's praise
  sits inside a closed section titled "Dad's messages (you already did these)" **[seen:
  day2-32; the journal says the kid noticed]**.
- *Why it hurts:* The child's proudest moment is to see *his* code and Dad's words. Instead
  the page shows code that isn't his, and the praise is labelled as a chore he already did.
- *Fix:* When the exercise is DONE, show "Your program" (the last submission) and an
  **open** card "What Dad said". Keep the starting program in a closed "The program you
  started with". Rename the section to "Dad's messages".

### 6. The round-2 page shows the same 30-line program three times and an empty box.
- *What:* Day 7 round 2 shows the program three times: "Your program so far" (28 lines),
  the picture (32 lines) and "The code you sent" (32 lines). Then comes an empty "Paste
  your code here", while round 1 had a pre-filled box **[seen: day7-15, day4-36]**. The kid
  agent said this was the most tiring kind of page.
- *Why it hurts:* It is a lot of scrolling to find the one marked line. The box being
  pre-filled in round 1 but empty in round 2 breaks predictability.
- *Fix:* In FEEDBACK_SENT, drop "Your program so far". When a highlight picture exists,
  skip "The code you sent", because the picture *is* that code. Pre-fill the textarea with
  `last_code`, as round 1 does with the starter.

### 7. Dad can't see what the kid did, and the Plan contradicts itself.
- *What:*
  - After the kid pressed "Not today", Dad's page still said "Waiting for the kid's code"
    **[seen in the journal, day 5]**.
  - Home kept offering "Suggest 2 exercises" for a milestone that was already open
    **[seen in the journal, day 6]**.
  - The Plan shows "[now] Milestone 1" above "The milestones come after the skills of this
    level", with 1 of 4 skills done **[seen: day5-01]**.
  - The Plan says "Next review: 2026-12-14" right under "reviews come after 2, 7 and 21
    days" **[seen: day5-01; a scheduling bug according to the journal]**.
- *Why it hurts:* A busy parent who sees "Waiting" doesn't know to ask his son. He may
  create a duplicate milestone, and he stops trusting the Plan.
- *Fix:*
  - On Dad's open exercises, show "Opened, not sent yet" / "Moved to tomorrow (Not
    today)".
  - Replace Suggest with "Milestone 2 is open; waiting for him" while a milestone is
    assigned.
  - Mark a milestone [now] only when the next step really is the project. Fix the review
    date, then let the 2/7/21 text stand.

*Not ranked, but it matters:* on milestones the AI ignored Dad's wish, and the "more help"
draft silently changed the rules **[seen in the journal, days 7–8]**. A UI cannot fix that,
but showing a draft's skeleton as a diff against his previous program would make silent
changes visible.

---

## Worth keeping

1. **The predict comparison** (day1-16). Line by line, the difference is underlined and the
   row is tinted, with no red. "Your answer is the same as what Python prints." is calm and
   exact. Keep using underline plus text, never colour alone.
2. **"Change 1 of 1" plus "Look at line N."** with the line marked by an arrow and words,
   and **Dad's editable "What the kid reads" boxes** with "Why (only you see this)" next to
   them. This split (AI drafts, Dad owns the words, the kid gets one counted change) is the
   core of the app and it works.
3. **"Not today"** and its message, *"Add the day of the week" is moved to tomorrow. That
   is OK.* (day5-32), together with the steady card order and the step boxes with
   "(now)/(done)" written out. They make the app predictable and give the kid a way out
   without shame. Keep the wording exactly.
