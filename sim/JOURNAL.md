# Test run journal

A recorded run of the coding teacher on this machine: the dad and the kid
played by two separate agents, the app driven in a real browser (Playwright),
real Claude AI for suggestions and reviews. Nothing installed; everything in
`sim/`. Commands: `sim/COMMANDS.md`. Screenshots: `sim/screenshots/`.

- App: `uv run teacher serve` on 127.0.0.1:8765, database `sim/sim.db`.
- Start: users `dad` and `kid`; level L1 marked known.
- A "day" ends with `sim/next_day.py` (every stored date one day back).

## Day 1

**Dad.** Next step: L2 Decisions · f-strings · Predict. Wish: "About trains. Keep each
program 3 to 5 lines. Use only one f-string per print. No tricks: the output should be
easy to check line by line." The AI suggested two Predict exercises (1 AI call):
1. *Read a train with an f-string*: `engine = "Blue Comet"`, `print(f"Engine {engine} is ready.")`, a second plain print.
2. *Read a train with two values*: `cars = 6`, `platform = 4`, `print(f"Platform {platform} has {cars} cars.")`, a plain print.

Both programs and answers were right; both came with a value table. The dad caught a
literal-reading trap: suggestion 1 prints two lines but its step 2 said "Write on paper
**the line**" (singular). He changed it to "the two lines" and "your lines" in both, then
added them one by one (he avoided "Add all" because it would drop his edit).
Screenshots: day1-07, day1-09 … day1-11.

> Harness note: the page text the agents get did not include field values (titles,
> tasks, programs in the draft boxes). `sim/browser.py` now prints filled fields too.

**Kid.** Exercise 1: he did not open "Words and an example"; the Help line was enough.
He predicted both lines exactly ("I'm a bit unsure whether the f or the braces get
printed, but the Help says the name is replaced"). The page showed the side-by-side
comparison and the value table; he ran it on his computer and pressed "Yes, the same".
Exercise 2: right again; he took care with the order (platform first, then cars).
Both show "Finished. Well done." on Today. Mood: calm and proud, not tired.
Screenshots: day1-12 … day1-20.

AI calls on day 1: **1** (the suggestion). Predict needs no review, so nothing
reached "Needs you".

## Day 2

**Dad.** Next step: L2 · f-strings · Change it. Wish: "Still about trains … Ask for exactly
one change, said literally … and tell him the exact line he should see after the change."
The AI suggested (1 AI call):
3. *Change the number of cars*: change `cars = 6` to 8; expected "The Blue Line train has 8 cars."
4. *Add the platform to the sentence*: add `from platform {platform}` to an f-string.

Both programs were right. The dad edited both tasks:
- "1. Copy this program." → "Copy this program into your code box." and added "4. Send your
  changed program." (He could not tell from his side whether the kid's box is pre-filled.
  It is: the program appears three times on the kid's page — in the task, under "The
  program", and in the code box.)
- Suggestion 4 handed the kid the whole finished print line to type. The dad replaced it
  with a description of what to add and where, so it is not copy-typing.

**Kid.** Exercise 3: the box already held the program, so he changed 6 to 8, ran it, sent it.
Exercise 4: his first run printed `…leaves from platform4.` (no space). He compared it with
the expected line, added the space himself and sent the correct program — **his first
debugging, unaided**, invisible to Dad and to the AI (only the final code is sent).

**Reviews** (2 AI calls). Both: praise only, "no change". The dad rewrote each praise in
plainer words ("That is exactly right. Well done." / "You do not need to change anything.
This exercise is finished.").

**Friction found:**
- A correct first try has no "send praise and finish" choice. To get the praise to the kid
  the dad had to press "Send to the kid (round 1 of 2)" — the status turned to **"Kid is
  fixing"** with nothing to fix — and then "Mark as done…" separately. Mark as done alone
  sends nothing ("The kid sees 'Finished. Well done.'").
- No "Solved on his own?" for Change it (by design: only Make it counts), which the dad
  found surprising.
- On the kid's finished page, "The program" shows the *starting* program, not his version,
  and Dad's praise is inside a closed section titled **"Dad's messages (you already did
  these)"** — a title meant for changes, odd for praise. The kid: "I think it shows the
  starting program, not mine. That's fine, because Dad's message says my version was right."
- Operator slip: in one message to the dad I mentioned the kid's private space fix, then
  told him to disregard it; his decision did not use it.

AI calls on day 2: **3**. Screenshots: day2-*.

## Day 3

**Dad.** Next step: L2 · f-strings · Make it. Wish: very small, name the variables and
values in numbered steps, show the exact output, no input/if/loops. The AI suggested
(1 AI call) *Print a train with an f-string* (train_name, platform → "The Express leaves
from platform 4.") and *Print two lines about a train* (cars, colour, destination → two lines).
Both right. The dad changed the print steps from "prints the train name and the platform"
to "must print exactly the sentence shown at the bottom", fearing the kid would invent his
own sentence and then feel he failed.

**Kid.** First programs from a blank box. Exercise 5 correct first time. Exercise 6: his first
run printed `It goes to {destination}.` — he had left out the `f` on the second print. He
compared the two print lines, saw the missing `f`, fixed it and sent the correct program.
Second self-found bug; again invisible to Dad and the AI.

**Reviews** (2 AI calls): both praise only, no change. The dad rewrote both praises to
credit the whole program ("You wrote all five lines yourself"), sent them and marked both
done, **"Solved on his own?" Yes** — honest from what he saw, but he noted he answers
"from what I didn't see". f-strings now has two Make-it on his own, but on the **same day**.

**Dad's wishes for day 4:** a Fix the bug on f-strings (start the debugging goal) and one
more Make it. He is puzzled that "L2 Decisions" has given nothing about `if` yet, and asks
for a single "Send praise and finish" button.

**Observation:** three days, six exercises, zero suggested changes, so no picture (Phase E)
has been offered yet. The kid's two real mistakes were caught by himself before sending;
the app only ever sees his final code.

AI calls on day 3: **3**.

## Day 4

**Dad on the Plan page.** He read that f-strings needs a second Make-it on his own on a
*different* day; he marked nothing known. He noticed f-strings has no Fix the bug step and
that "Suggest" always gives two of one skill and kind, so to get one Make it and one Fix the
bug he spent two suggestion calls and discarded one draft from each.
Plan page oddity: the L2 project shows **"[now] Milestone 1"** while no skill of L2 is done
(the kid's My path shows "[next]" correctly).

**Suggestions (2 AI calls).**
- Make it: *Write a train sentence* (discarded: "almost a copy of yesterday") and *Write a
  station sentence* (destination/hour/seats → "The train to Paris leaves at 9 and has 120 seats.").
  The dad again pointed step 4 at the exact sentence and rewrote the Help.
- Fix the bug (he had to open the closed "Choose another skill or kind" section to pick it):
  *Fix the train sentence* (missing `f`; discarded because its debug step — print `name` —
  shows a correct value and leads nowhere) and *Fix the platform sentence*
  (`{platform}` where `{city}` belongs). The AI's debug help was `print(f"{x=}")` — syntax
  the kid has never seen, and he would type `x` literally. The dad replaced it with
  `print(city)`, said "from the code box to your computer" instead of "into your editor",
  and added "Remove the line print(city)".

**Kid.**
- *Station sentence*: sent `…has {seats} seats")` without the full stop, not noticing.
  **First review with a change** (formatting, line 4) and **the first picture**: his code
  with line 4 marked "← look here". The dad kept the picture, softened the change ("One
  small thing: …") and sent it. The kid: "I didn't know it counted, but 'exactly' means every
  letter, so it does. I feel fine about it." Round 2 correct.
- *Fix the platform sentence* — his first Fix the bug: he did every step in order (ran it,
  added `print(city)`, saw Oslo, changed the first `{platform}` to `{city}`, removed the
  check line) and sent the right program. "I feel curious and calm."

**Reviews** (3 AI calls): station r1 (1 change + picture), station r2 (no change), fix r1
(no change; the AI noticed he removed the test line). Dad's praises: "You checked it
carefully." / "You fixed your first bug! …"
Marked done; station: **on his own = Yes** (one formatting change only).

**Result: f-strings → "Can do it"** (two Make-it on his own, days 3 and 4). Next step:
L2 · elif · Predict. Kid's My path: [done] f-strings, "Things I can do" gained
"I can put values inside text with an f-string."

**Friction:** the round-2 note "The kid's next code finishes the exercise" made the dad
fear the kid would think he must send again; he marks done straight after sending.
The kid's badge reads "4 new messages" after both exercises were finished.

AI calls on day 4: **5**. Running total: 12.

## Day 5

**Dad on the Plan page.** Scenario fact given to both roles: Dad taught elif, `or`/`not`
and an if inside an if at home on paper. He marked **elif, and/or/not and an if inside
an if known one by one** (not "Mark the whole level known", fearing it would also skip the
project). Next step became **L2 · Project · Milestone 1 of 4** (Ticket price calculator).
He spotted: "f-strings — Can do since 2026-12-07. **Next review: 2026-12-14**" — 7 days,
while the page says the first review comes after 2.

> **Bug found (pre-existing, Phase B/C), not fixed during the run.**
> `curriculum.skill_states` counts *every* exercise of a skill finished after its can-do day
> as a spaced review. The Fix the bug exercise finished on day 4, minutes after the second
> Make-it, so it counted as review 1 (on_own None → not "needs practice") and the next
> review jumped to the 7-day gap. The 2-day review is lost.

**Milestone 1** (1 AI call). Both drafts were the same milestone, "the second with more
help. Add one." (no "Add all"). Draft 1's task numbered steps 1–7 while its skeleton said
"Step 1 … Step 4" with different meanings; it also asked him to write his plan as comments
although the skeleton already was the plan. The dad renumbered task and skeleton to match
(Step 1–3), gave the exact print text and added a run with age 12 (the edge). He *dropped
the "write your plan" step* (the substitute for the plan's Milestone 0).
Adding one draft left the other waiting ("Suggestion 1 of 1"); the dad discarded it so the
same milestone could not be added twice.

**Kid, milestone 1.** Wrote under each Step comment, kept the comments, ran ages 8/30/12 —
all right first time. Review (1 AI call): no change; the AI praised the age-12 edge.
Dad: "Your ticket program works. … This milestone is finished." Done.

**Milestone 2** (1 AI call). **His version was carried**: both skeletons started from his
milestone-1 program. But draft 1's box had **two "Step 2" and two "Step 3" comments** (new
ones plus his old ones), and both tasks began "Copy your program from the code box". The
dad rewrote task and skeleton: one price table, five Steps matching five task steps, the
`day == "Saturday" or day == "Sunday"` hint (to head off `== "Saturday" or "Sunday"`),
"type the day with a capital first letter", three check runs. Discarded draft 2.

**Kid: "Not today".** "This one has seven steps with an if inside an if, and I have to move
old code with 4 more spaces … my head feels full … I know I can do it, but not now."
His page: '"Add the day of the week" is moved to tomorrow. That is OK.'
Dad's page shows the exercise as "Assigned 2026-12-09 · Waiting for the kid's code";
**nothing tells the dad his son pressed Not today.**

AI calls on day 5: **3**. Running total: 15.

## Day 6

**Dad.** Home still offered "Suggest 2 exercises" for *Milestone 2*, which was already
assigned and waiting — it would only make a duplicate. He suggested nothing, and asked his
son in person whether he would do it today. Friction: an open exercise does not show
whether the kid opened it, started it or pressed Not today.

**Kid, milestone 2 (after yesterday's Not today).** Rested. First run:
`SyntaxError: expected ':'` with the caret under `elif day == "Wednesday"` — he had left
off the colon. He read the error, added the colon, ran Saturday/8, Wednesday/30, Monday/30
and got 7, 9, 10 euros. Sent the correct program: `or` with `day ==` twice, elif, an if
inside each branch, his old code indented under else. **His third self-fixed bug, and the
first from a Python error message.**

**Review** (1 AI call): no change; praised line 8. The dad, who learned about the
SyntaxError only at dinner, wrote: "… You also told me Python said "expected ':'" and you
added the colon yourself. That is real debugging. … This milestone is finished."
No second exercise: "I'd rather he stops on that win."

**Spaced review:** none came. With the bug found on day 5, the f-strings review is set
for 2026-12-14, so the 2-day review that should have arrived today did not.

Friction (dad): the app only ever sees the final code, so the review "praised the wrong
thing"; a way for the kid to say "I got an error and fixed it" would help.

AI calls on day 6: **1**. Running total: 16.

## Day 7

**Dad, milestone 3.** His wish spelled out the order of changes (prices into a `price`
variable, one f-string print at the end, then a member question and a 2-euro discount for
members or age ≥ 65), asked for Step comments renumbered from 1 and four example runs
(1 AI call). The AI **ignored both**: draft 1 kept his old Step 1–5 comments and
"# Your old code:" and put three "# New:" comments at the bottom (one saying "put this near
the top"); draft 2 ("more help") **silently changed his discount rule** to 1 euro off on
Wednesdays for members. The dad discarded draft 2 and rewrote draft 1's box and task by
hand (Step 1–6, task labelled by Step, his four checks) — "the parent doing the AI's work,
for the third day running".

**Kid, round 1.** He worked through all six Steps; converting the six prints he copied the
5 from the line below into the Wednesday child branch (`price = 5`, should be 4). All four
checks passed — **none of them covers a child on Wednesday**, so he could not see it.

**Review r1** (1 AI call): the AI caught it — "One number changed while he converted the
prints: line 18 … None of the four tests checks that case." Change (logic, line 18) asked
him to *run that case* and compare with his old program, rather than giving the number;
picture: all 32 lines with line 18 marked "← look here". The dad kept the picture and owned
the gap: "My four checks did not test a child on Wednesday, so they missed it. That was my
mistake, not yours."

**Kid, round 2.** "I see it was my number … I feel a bit embarrassed, then fine." Changed
only line 18 to 4, ran five checks (the new one first), all right.
**Review r2** (1 AI call): no change. Dad: "You found the number with a test, like real
programmers do. … This milestone is finished." No second exercise today.

AI calls on day 7: **3**. Running total: 19.

## Day 8

**Dad, milestone 4.** His wish was the most exact yet: keep the code, add one comment, Step 1–7,
the rule (if age < 12 ask "Front seat? "; if yes, price + 1; adults never asked), six exact
checks, "Do not change any price or rule" (1 AI call). **Both boxes were clean this time**
(his milestone-3 program with price = 4, Step 1–7, no stale comments). But draft 1 again
**changed the rule** ("print the sentence Front seat saved.", no +1) and draft 2 dropped his
six checks; both still said "Copy the program into your editor". He discarded draft 1 and
rewrote draft 2's task (Step 6 a–d, his six checks).

**Kid.** Counted the spaces (0, 4, 8), wrote four lines under Step 6, ran all six checks —
right first time (7, 8, 3, 5, 10, 7; no front-seat question at 30 and 70).
**Review** (1 AI call): no change ("He is ready for the next milestone" — though it was the
last). Dad: "… Your ticket calculator is finished. You built it yourself, step by step: the
age, the days, the members, and now the front seat. … Well done." Marked done.

**After the project.** Next step: **L3 Repeat until · counting and adding up · Predict**.
Kid's My path: Repeat until, and "Your next project: My game, version 1" (3 milestones).
Dad's Progress: "His programs — L2 · Ticket price calculator · 32 lines"; L2 on his own
3 of 3; review rounds 1.3 on average; changes sent: formatting 1, logic 1; "Reviews: No
reviews yet" (the f-strings review is not due until 2026-12-14 because of the day-5 bug).

AI calls on day 8: **2**. **Total for the run: 21** (9 suggestions, 12 reviews; database
`llm_calls` agrees: generate 9, review 12; 55.8k input / 18.6k output tokens).

## End of run

**Numbers.** 8 days · 12 exercises finished (2 Predict, 2 Change it, 3 Make it, 1 Fix the
bug, 4 project milestones) · 1 Not today · 12 submissions (2 second rounds) · 2 changes sent
(1 formatting, 1 logic), both with a picture · 18 drafts (6 discarded) · f-strings "can do"
on day 4 · elif, and/or/not, nested if marked known by the dad on day 5 · L2 project
finished on day 8 · 0 spaced reviews (see the day-5 bug).
`sim/sim.db`: `PRAGMA integrity_check` = ok; all 12 exercises `done`.

**The kid's bugs.** Five real mistakes: missing space (d2), missing `f` (d3), missing full
stop (d4, *sent*, caught by review), missing colon → SyntaxError (d6), wrong number copied
(d7, *sent*, caught by review because the checks missed it). Three he found and fixed
himself before sending; the app saw none of those three.

**The kid, at the end (in role).** "My ticket calculator is finished and I built it myself.
I'm proud … My path shows a game next. I like games."
**Out of role, the kid agent's honest notes:**
- Helped most: Step comments that say where to write; "it prints this line" and run tables
  to check himself; one change with the marked line ("Change 1 of 1").
- Tired/confused: day-5 milestone 2 (7 steps, nested ifs, re-indenting) — "Not today" was
  right; the finished page showing the *starting* program; a step that hides two edits.
- What a real child might struggle with that the role did not show: exact text and spaces
  (a full stop as "a small thing" may still feel like "I was wrong"); error messages felt as
  scolding, with no "I'm stuck" button except Not today; switching between the page and the
  computer (wrong window, forgetting to paste the final version); fixing one thing and
  breaking another; needing Dad two or three times for one thing. **His mistakes were
  probably too clean.**

**The dad, at the end — his own list of friction** (abridged, in his order):
1. Correct first try needs "Send" then "Mark as done"; in between the status says "Kid is
   fixing", and the round-2 note sounds like he must send again. Wants "Praise and finish".
2. Finished page shows the starting program; praise sits under "(you already did these)".
3. For milestones the AI often ignored parts of his wish (Step renumbering, exact checks,
   even the price rule); the "more help" draft changed rules silently; he rewrote the code
   box by hand twice.
4. "Copy the program into your editor" keeps appearing although the box is pre-filled; the
   AI used `{x=}` syntax the kid never saw.
5. Unadded milestone drafts stay waiting (same milestone could be added twice); Home offers
   to suggest a milestone that is already open.
6. The app cannot see errors fixed before sending (the day-6 SyntaxError).
7. The f-strings review is set 7 days out while the page says 2 (the day-5 bug).
8. "Solved on his own?" only for Make it, and answered "from what I didn't see".
9. The skill/kind dropdowns are hidden in a closed section.

> **Found after the run (critic review, verified by the operator).** The dad's "Extra wish"
> is cut to its first **300 characters** before it reaches the AI (`service.py:28`
> `MAX_TOPIC = 300`, used at `service.py:689`), with no warning on the page. His milestone
> wishes were longer (day 7: 803 characters, day 8: 1,100), so the discount rule, the
> front-seat +1 rule and his exact checks were cut off. Much of "the AI ignored my wish"
> on days 5, 7 and 8 is this cut, not the AI.

> **Caveat on "messages not seen" (progress review).** `feedback.seen_by_kid_at` is empty
> on 8 of 12 messages. Part of this is the harness: the operator sometimes passed the kid
> agent his finished pages' text from an earlier visit without opening each one in the
> browser again. But the app also does not mark praise seen when it sits inside the closed
> "Dad's messages" section of a finished exercise, so the badge grows (UX finding 2).
