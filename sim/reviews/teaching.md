# Teaching review: the 8-day run

This review is written from a special-education point of view (structured teaching, TEACCH). It judges the material and the app's approach. It does not judge the simulated child. One caveat first: the kid agent said his mistakes were "probably too clean" (JOURNAL, end of run). A real 10-year-old will make more and messier mistakes, such as IndentationError, typing in the wrong window, or fixing one thing and breaking another. Read every "it went well" below as a best case.

## What works

- **The base is sound.** The order Predict, then Change it, then Make it moves from reading code to writing it, and each step is small. Programs were 3–5 lines (days 1–4) and every task said exactly what the output should be. That suits a literal learner. In his out-of-role notes the kid said these helped most: Step comments that say where to write, "it prints this line" with a run table, and a single change with its line marked ("Change 1 of 1").
- **The praise is specific.** The reviewer prompt asks for praise that names a line or an idea, and the run delivered it. "Line 8" and "the age-12 edge" were praised (days 5–6). The Dad's wording "That is real debugging" (day 6) names a skill, which is better than "good job".
- **The review on day 7 was good teaching.** It did not give the answer. It asked him to *run the case* that was missed and compare it with his old program. That teaches testing, not copying.
- **Choosing not to work was respected.** The kid page answered "Not today" with "is moved to tomorrow. That is OK." He came back rested and succeeded (days 5–6).
- **The order of the levels fits this age.** Decisions, then loops, then a game of his own that grows over several levels is a good spine for a 10-year-old.

## Problems, by impact

### 1. Debugging happens, but nobody sees it and so nobody teaches it
The kid made five real mistakes. He fixed three himself before sending: a missing space (d2), a missing `f` (d3) and a missing colon from a SyntaxError (d6). The app saw none of them, because it only receives the final code. Dad learned about the SyntaxError "at dinner", and the review "praised the wrong thing" (d6). Fix the bug was not even a step for f-strings, although a missing `f` is the classic f-string bug, and Dad had to dig it out of a closed section (d4). The curriculum and the generator also tell the AI to suggest `print(f"{x=}")`. He had never seen that syntax and might type `x` literally. Dad replaced it by hand (d4). On top of that, one of the AI's fix drafts had a debug step that showed a correct value and so led nowhere.

### 2. No "stuck" signal, and "Not today" is the only exit
The only way out was "Not today". Dad was not told that his son had pressed it (d5–6). Nothing lets the kid say "I tried and I am stuck" without giving up the whole day. The kid agent named this himself: error messages can feel like scolding, and he might need Dad "two or three times for one thing".

### 3. Milestone 2 asked for too much at once
Milestone 2 had seven steps. It combined `elif`, `or`, an if inside every branch, and re-indenting old code by four spaces. "My head feels full" (d5). None of these three skills had been practised in the app, because Dad had marked them known after teaching them on paper. Knowing an idea on paper is not the same as typing correct indentation. The classic bug `== "Saturday" or "Sunday"` is the exact Fix-the-bug drill the curriculum lists for `and, or, not`. Here it was skipped, and Dad had to head it off with a hint.

### 4. "Exact output" and "your own idea" are not told apart
Every task so far has had an exact output. That is right for now. But nothing tells a literal reader the rule up front. He learned it from a correction: "'exactly' means every letter, so it does" (d4). The change message called the missing full stop "One small thing". To a literal reader that is either false (it counted) or confusing (why fix a small thing?). On the screenshot `day4-36`, the "Look at line 4" picture **cuts off line 4 before its end**, right where the full stop is missing. The Help line is cut off too. As project work grows, there will be tasks with no single right output, and he will need to know which kind of task he has.

### 5. Dad's well-meant wording does not match the facts
On day 7 Dad wrote: "That was my mistake, not yours". The kid answered: "I see it was my number … a bit embarrassed, then fine." A literal child notices the contradiction. It also teaches him that every error must be blamed on someone. The model to teach is that an error is information: "The checks did not test a child on Wednesday. Line 18 has 5. Run age 8 on a Wednesday and compare." There are other literal-reading traps:
- "You will send your code up to 3 times. After the first 2 times, Dad sends you changes." This reads as a promise that there will be changes.
- The badge says "4 new messages" after the work is finished.
- Praise sits under "Dad's messages (you already did these)".
- The finished page shows the *starting* program, not his own (d2, d4).
- "Copy the program into your editor" appears although the code box is already filled (d2, d8).

### 6. The AI changed project rules
The drafts ignored parts of the parent's wish. Worse, they **silently changed the price rules**: a discount moved to Wednesdays (d7), and "Front seat saved" replaced +1 euro (d8). If a fixed rule changes without warning, an autistic learner can lose trust in the whole task. Dad caught both changes, but he was "doing the AI's work, for the third day running".

### 7. Spaced review never happened
A bug in the app made a Fix exercise, finished minutes after the second Make it, count as review 1. That pushed the review from 2 days to 7 (d5). The result was 0 spaced reviews in 8 days. The skills marked known (elif, and/or/not, nested if) got no in-app practice at all. Their reviews were not exercised in this run.

### 8. Structure missing for an autistic learner
- **Visual schedule and predictable session.** Two exercises a day became one on days 6–8. That was Dad's good judgement, but the kid could not see the plan in advance. The Today page has no "first, then, finished" strip.
- **Regulation breaks.** No break is planned, apart from leaving for the day.
- **Special interest.** Trains came only from Dad's typed wish each day. `[kid] theme = ""` is empty, and the ticket project is not about trains. He said "I like games", which fits L3.
- **Generalisation.** Every task stays in one context. He is never asked to use a skill in a new setting, or to explain it to Dad.
- **Switching windows.** He has to move between the page and his editor. That is a known risk: the wrong window, or forgetting to paste the final version. No fixed routine covers it.

## Recommendations, ranked by impact

1. **Add a "How did it go?" choice to every send.** The options: "worked first time", "I got an error and fixed it" (with a box to paste the error), or "I'm stuck". Show his answer to Dad and pass it to the reviewer, so praise can name his debugging. Use it for "Solved on his own?" instead of Dad guessing "from what I didn't see".
2. **Add an "I need help" button that is not "Not today".** It notifies Dad, saves his code and keeps the exercise open. When he presses "Not today", tell Dad, and offer a smaller version tomorrow, for example the milestone split in two.
3. **Cap project milestones.** At most 4 steps per milestone, and at most one new structure. Split L2 milestone 2 into "add the day with elif" and then "put the old code inside a branch" (an Order-the-lines exercise on indentation would fit well). Treat "marked known" as "skip the teaching, not the checking": give one Predict and one Fix in the app first, and then start the review schedule.
4. **Make debugging a taught routine.** Add `fix` to f-strings. Remove `print(f"{x=}")` from `curriculum.toml` and from `KIND_RULES["fix"]` and use `print(name)`. Add one rule to the generator: the debug step must print the variable whose value shows the bug. Teach one fixed sequence every time: read the error line, look at the line number, check the value, change one thing, run again.
5. **Label each task as exact or free, and say what exact means.** Show a fixed line on exact tasks, such as "Exact: every letter, space and full stop must match." In changes, drop words that judge size ("small thing"). State the fact and the action. Wrap long lines in the code pictures so the marked spot can be seen.
6. **Lock the project rules.** Add a prompt rule that the AI never changes a price or rule from `<project>` or the parent wish, and that it keeps the parent's checks word for word. Have the server reject a draft whose expected outputs differ from the wish.
7. **Give one wording guide for Dad and the AI.** Use neutral, factual phrases about errors and no blame either way. Show his own final program on the finished page. Put praise under "Dad says", not under "you already did these". Remove "editor" and "copy" when the box is filled. Rephrase the round count as "If Dad sends a change, you send again."
8. **Show a session strip on Today.** Use the same shape every time: warm-up (a 2-minute review Predict), then the main task, then a finish message, then free time. Show the count left ("1 of 2") and a planned "break" card between exercises. Keep the send routine in the same words on every page: "Run, compare, paste, send."
9. **Fix the spaced-review count, and make reviews visible.** Count only exercises finished on a later day as reviews. Show the review that is coming on the kid's My path.
10. **Use his interests and train transfer.** Set `theme` to trains (and games for L3). After a skill reaches "can do", add one "same idea, new world" exercise and a short "tell Dad how it works" step, so that generalisation is checked, not assumed.
