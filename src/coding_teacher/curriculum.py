"""The learning ladder and where the kid is on it, as pure functions.

No I/O: the ladder arrives as TOML text, the kid's history as `Done` records.
Everything about progress is derived from those, nothing is stored:

- A skill is *can do* after two Make exercises solved on his own, on two
  different days. The parent can also mark a skill *known* (no exercises).
- The next exercise is the first missing step of the first skill that is not
  known or can-do, unless a spaced review is due first (at most one review a
  day: the caller passes allow_review=False once one was given today).
- A can-do skill comes back as a short review 2, then 7, then 21 days later.
  When the 21-day review goes well, the skill needs no more reviews, so
  reviews never crowd out new work.
  A review not solved on his own brings the next one back to 2 days and flags
  the skill for the parent; the skill stays can-do (the kid's list of things
  he can do never shrinks).
- A level's project (its capstone) comes after the level's skills, one
  milestone at a time; the next level starts when the project is finished.
  `projects` maps a level id to the number of milestones finished.
"""

import re
import tomllib
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

KINDS = ("predict", "parsons", "fix", "modify", "make")
KIND_LABELS = {
    "predict": "Predict",
    "parsons": "Order the lines",
    "fix": "Fix the bug",
    "modify": "Change it",
    "make": "Make it",
}
CODE_KINDS = ("fix", "modify", "make")  # the kid sends code; reviewed by the AI
MASTERY_MAKES = 2
REVIEW_GAPS = (2, 7, 21)  # days until the next review; none after the last


class LadderError(ValueError):
    """The ladder file is not valid. The message says where and why."""


@dataclass(frozen=True)
class Skill:
    id: str
    title: str
    can_do: str
    keywords: tuple[str, ...]
    steps: tuple[str, ...]
    level_id: str
    example: str = ""  # a few lines of code that show the skill (optional)
    words: tuple[str, ...] = ()  # Python names this skill teaches: offered by Ctrl+Space


@dataclass(frozen=True)
class Level:
    id: str
    title: str
    capstone: str
    max_lines: int
    skills: tuple[Skill, ...]
    milestone_names: tuple[str, ...] = ()  # short names for the kid, one per milestone


@dataclass(frozen=True)
class Ladder:
    theme: str
    levels: tuple[Level, ...]

    @property
    def skills(self) -> tuple[Skill, ...]:
        return tuple(s for level in self.levels for s in level.skills)

    def skill(self, skill_id: str) -> Skill | None:
        return next((s for s in self.skills if s.id == skill_id), None)

    def level(self, level_id: str) -> Level | None:
        return next((lv for lv in self.levels if lv.id == level_id), None)


# ---------- parsing ----------

_LEVEL_KEYS = {"id", "title", "capstone", "max_lines", "skill", "milestone_names"}
_SKILL_KEYS = {"id", "title", "can_do", "keywords", "steps", "example", "words"}


def parse_ladder(text: str) -> Ladder:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise LadderError(f"not valid TOML: {e}") from e
    _no_unknown_keys(data, {"kid", "level"}, "the file")
    kid = data.get("kid", {})
    _no_unknown_keys(kid, {"theme"}, "[kid]")
    theme = kid.get("theme", "")
    if not isinstance(theme, str):
        raise LadderError("[kid] theme must be text")
    raw_levels = data.get("level", [])
    if not raw_levels:
        raise LadderError("the ladder has no [[level]]")

    levels, seen_levels, seen_skills = [], set(), set()
    for n, raw in enumerate(raw_levels, 1):
        where = f"level {n}"
        level_id = _text(raw, "id", where)
        where = f"level {level_id}"
        _no_unknown_keys(raw, _LEVEL_KEYS, where)
        if level_id in seen_levels:
            raise LadderError(f"{where}: the id is used twice")
        seen_levels.add(level_id)
        max_lines = raw.get("max_lines")
        if not isinstance(max_lines, int) or isinstance(max_lines, bool) or max_lines < 1:
            raise LadderError(f"{where}: max_lines must be a whole number above 0")
        skills = []
        for raw_skill in raw.get("skill", []):
            skill = _parse_skill(raw_skill, level_id, where)
            if skill.id in seen_skills:
                raise LadderError(f"{where}: skill {skill.id} is used twice")
            seen_skills.add(skill.id)
            skills.append(skill)
        if not skills:
            raise LadderError(f"{where}: no [[level.skill]]")
        capstone = _text(raw, "capstone", where, allow_empty=True)
        names = raw.get("milestone_names", [])
        if not isinstance(names, list) or not all(isinstance(t, str) and t.strip() for t in names):
            raise LadderError(f"{where}: milestone_names must be a list of text")
        if names and len(names) != len(milestones(capstone)):
            raise LadderError(f"{where}: milestone_names has {len(names)} names, but the "
                              f"capstone has {len(milestones(capstone))} milestones")
        levels.append(Level(level_id, _text(raw, "title", where), capstone, max_lines,
                            tuple(skills), tuple(t.strip() for t in names)))
    return Ladder(theme.strip(), tuple(levels))


def _parse_skill(raw: dict, level_id: str, where: str) -> Skill:
    skill_id = _text(raw, "id", f"{where}, a skill")
    where = f"{where}, skill {skill_id}"
    _no_unknown_keys(raw, _SKILL_KEYS, where)
    keywords = raw.get("keywords", [])
    if not isinstance(keywords, list) or not all(isinstance(k, str) for k in keywords):
        raise LadderError(f"{where}: keywords must be a list of text")
    steps = raw.get("steps")
    if not isinstance(steps, list) or not steps:
        raise LadderError(f"{where}: steps must be a list such as [\"predict\", \"make\"]")
    unknown = [s for s in steps if s not in KINDS]
    if unknown:
        raise LadderError(f"{where}: unknown step {unknown[0]!r}; use {', '.join(KINDS)}")
    if steps != sorted(set(steps), key=KINDS.index):
        raise LadderError(f"{where}: steps must keep the order {', '.join(KINDS)}, each once")
    if steps[-1] != "make":
        raise LadderError(f"{where}: the last step must be \"make\"")
    example = raw.get("example", "")
    if not isinstance(example, str):
        raise LadderError(f"{where}: example must be text")
    words = raw.get("words", [])
    if not isinstance(words, list) or not all(isinstance(w, str) and w.isidentifier()
                                              for w in words):
        raise LadderError(f"{where}: words must be a list of Python names, such as "
                          "[\"print\", \"input\"]")
    if len(set(words)) != len(words):
        raise LadderError(f"{where}: a word is in words twice")
    return Skill(skill_id, _text(raw, "title", where), _text(raw, "can_do", where),
                 tuple(keywords), tuple(steps), level_id, example.strip("\n"), tuple(words))


def _text(raw: dict, key: str, where: str, allow_empty: bool = False) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise LadderError(f"{where}: {key} is missing or not text")
    return value.strip()


def _no_unknown_keys(raw: dict, allowed: set[str], where: str) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise LadderError(f"{where}: unknown key {unknown[0]!r}")


# ---------- words for completion ----------

def taught_words(ladder: Ladder, states: dict[str, "SkillState"],
                 current: str | None = None) -> list[tuple[str, str]]:
    """The words of the skills he has started (and of `current`, the skill of the
    exercise in front of him), each with the "I can" line of the first skill that
    teaches it. In ladder order. Nothing from skills still ahead of him."""
    words: dict[str, str] = {}
    for skill in ladder.skills:
        if skill.id == current or states[skill.id].status is not Status.NOT_STARTED:
            for word in skill.words:
                words.setdefault(word, skill.can_do)
    return list(words.items())


def started_skills(ladder: Ladder, states: dict[str, "SkillState"],
                   also: frozenset[str] = frozenset()) -> list[tuple[Level, list[Skill]]]:
    """The skills he has started, and those in `also` (skills of his open
    exercises), grouped by level in ladder order. For his "Words I know" page."""
    groups = []
    for level in ladder.levels:
        skills = [s for s in level.skills
                  if s.id in also or states[s.id].status is not Status.NOT_STARTED]
        if skills:
            groups.append((level, skills))
    return groups


# ---------- progress ----------

@dataclass(frozen=True)
class Done:
    """A finished exercise. `on_own` is the parent's answer to "solved on his
    own?" (None when not asked, as for Predict, or not answered yet). `review`
    is True for a spaced review; only those move the review schedule."""

    skill_id: str
    kind: str
    day: date
    on_own: bool | None = None
    review: bool = False


class Status(StrEnum):
    KNOWN = "known"  # the parent marked it; no exercises needed
    CAN_DO = "can_do"
    IN_PROGRESS = "in_progress"
    NOT_STARTED = "not_started"


@dataclass(frozen=True)
class SkillState:
    status: Status
    steps_done: frozenset[str] = frozenset()
    can_do_on: date | None = None
    reviews: int = 0  # reviews done since can-do
    next_review: date | None = None  # None: no review planned (or all done)
    needs_practice: bool = False  # the last review was not solved on his own


@dataclass(frozen=True)
class Step:
    skill_id: str | None  # None for a project milestone
    kind: str
    review: bool = False
    project_level: str | None = None  # the level whose project this milestone is
    milestone: int = 0  # 1, 2, ... for a project milestone


@dataclass(frozen=True)
class Position:
    level: Level
    level_number: int
    skill: Skill
    skill_number: int  # in its level
    step_number: int | None  # None when the kind is not one of the skill's steps (a review)


def skill_states(ladder: Ladder, done: list[Done], known: set[str],
                 skip_to_make: set[str] = frozenset()) -> dict[str, SkillState]:
    """The state of every skill in the ladder. Records of skills not in the
    ladder (removed from the file) are ignored."""
    states = {}
    for skill in ladder.skills:
        if skill.id in known:
            states[skill.id] = SkillState(Status.KNOWN)
            continue
        mine = sorted((d for d in done if d.skill_id == skill.id), key=lambda d: d.day)
        can_do_on, make_days, before, after = None, set(), [], []
        for d in mine:
            if can_do_on is not None:
                if d.review:  # other exercises of the skill are not spaced reviews
                    after.append(d)
                continue
            before.append(d)
            if d.kind == "make" and d.on_own:
                make_days.add(d.day)
                if len(make_days) >= MASTERY_MAKES:
                    can_do_on = d.day
        steps_done = {d.kind for d in before}
        if skill.id in skip_to_make:
            steps_done |= set(skill.steps[:-1])
        if can_do_on is None:
            status = Status.IN_PROGRESS if before or skill.id in skip_to_make else Status.NOT_STARTED
            states[skill.id] = SkillState(status, frozenset(steps_done))
            continue
        gap_index, last_day, needs_practice = 0, can_do_on, False
        for review in after:
            last_day = review.day
            needs_practice = review.on_own is False
            gap_index = 0 if needs_practice else gap_index + 1
        next_review = (last_day + timedelta(days=REVIEW_GAPS[gap_index])
                       if gap_index < len(REVIEW_GAPS) else None)
        states[skill.id] = SkillState(Status.CAN_DO, frozenset(steps_done), can_do_on,
                                      len(after), next_review, needs_practice)
    return states


def next_step(ladder: Ladder, states: dict[str, SkillState], today: date,
              allow_review: bool = True, projects: dict[str, int] | None = None) -> Step | None:
    """What to practise next: a due review first (if allowed), else the next
    new step of the first level not finished: a skill, then the level's project.
    None when the whole ladder is done and no review is due."""
    due = [(state.next_review, n, skill) for n, skill in enumerate(ladder.skills)
           if allow_review and (state := states[skill.id]).next_review is not None
           and state.next_review <= today]
    if due:
        _, _, skill = min(due, key=lambda t: (t[0], t[1]))
        return step_for(ladder, states, skill.id)
    projects = projects or {}
    for level in ladder.levels:
        for skill in level.skills:
            if states[skill.id].status not in (Status.KNOWN, Status.CAN_DO):
                return step_for(ladder, states, skill.id)
        finished = projects.get(level.id, 0)
        if finished < len(milestones(level.capstone)):
            return Step(None, "make", project_level=level.id, milestone=finished + 1)
    return None


def step_for(ladder: Ladder, states: dict[str, SkillState], skill_id: str) -> Step:
    """The step for one skill (when the parent picks the skill): a review if he
    can already do it, else its first missing step (more Makes once all are done)."""
    skill = ladder.skill(skill_id)
    if skill is None:
        raise KeyError(skill_id)
    state = states[skill_id]
    if state.status in (Status.KNOWN, Status.CAN_DO):
        return Step(skill_id, review_kind(skill, state.reviews), review=True)
    missing = [k for k in skill.steps if k not in state.steps_done]
    return Step(skill_id, missing[0] if missing else "make")


FUNCTIONS_KEYWORD = "def"


def functions_allowed(ladder: Ladder, states: dict[str, SkillState], skill_id: str) -> bool:
    """May an exercise for this skill ask him to write functions? Yes once a
    skill with the keyword `def` is this skill, or one he knows or practises."""
    skill = ladder.skill(skill_id)
    if skill is not None and FUNCTIONS_KEYWORD in skill.keywords:
        return True
    return any(FUNCTIONS_KEYWORD in s.keywords and states[s.id].status is not Status.NOT_STARTED
               for s in ladder.skills)


def review_kind(skill: Skill, reviews_done: int) -> str:
    """Reviews are short: Predict and Change-it in turn, when the skill has them."""
    options = [k for k in ("predict", "modify") if k in skill.steps] or ["make"]
    return options[reviews_done % len(options)]


def position(ladder: Ladder, skill_id: str, kind: str) -> Position | None:
    for level_number, level in enumerate(ladder.levels, 1):
        for skill_number, skill in enumerate(level.skills, 1):
            if skill.id == skill_id:
                step = skill.steps.index(kind) + 1 if kind in skill.steps else None
                return Position(level, level_number, skill, skill_number, step)
    return None


def step_label(ladder: Ladder, skill_id: str | None, kind: str, review: bool = False,
               project_level: str | None = None, milestone: int = 0) -> str:
    """'L2 Decisions · elif · Predict' for something on the ladder,
    'L3 Repeat until · Project · Milestone 2 of 3' for a project, '' otherwise."""
    if project_level:
        level = ladder.level(project_level)
        if level is None:
            return f"(removed level) · Project · Milestone {milestone}"
        return (f"{level.id} {level.title} · Project · Milestone {milestone} of "
                f"{len(milestones(level.capstone))}")
    if not skill_id:
        return ""
    kind_text = KIND_LABELS[kind] + (" (review)" if review else "")
    skill = ladder.skill(skill_id)
    if skill is None:
        return f"(removed skill) · {kind_text}"
    level = ladder.level(skill.level_id)
    return f"{level.id} {level.title} · {skill.title} · {kind_text}"


def project_name(capstone: str) -> str:
    """The short name of a level's project, for the kid: the text before the first
    ':' or '.', without remarks in brackets ("My game, version 3")."""
    name = re.split(r"[:.]", capstone, maxsplit=1)[0]
    return re.sub(r"\s*\([^)]*\)", "", name).strip()


_MILESTONE = re.compile(r"\bMilestone \d+:\s*")
_THEIR_CHOICE = re.compile(r"\s*Or, if he chooses:.*$", re.DOTALL)


def milestones(capstone: str) -> list[str]:
    """The milestones of a project, in order, from "Milestone 1: ... Milestone 2: ...".
    A closing "Or, if he chooses: ..." is for the parent and is left out."""
    parts = [p.strip() for p in _MILESTONE.split(capstone)[1:]]
    if parts:
        parts[-1] = _THEIR_CHOICE.sub("", parts[-1]).strip()
    return [p for p in parts if p]


def milestone_name(level: Level, number: int) -> str:
    """What the kid sees for milestone `number` (1-based): its short name, or
    the milestone text when the level has no names."""
    if level.milestone_names:
        return level.milestone_names[number - 1]
    return milestones(level.capstone)[number - 1]


def project_intro(capstone: str) -> str:
    """The text before the first milestone: what the project is."""
    return _MILESTONE.split(capstone)[0].strip()


def continues(earlier: Level, later: Level) -> bool:
    """Does the later level's project carry on the earlier one's program?
    ("My game, version 2" carries on "My game, version 1".)"""
    def family(level: Level) -> str:
        return project_name(level.capstone).split(",")[0].strip()

    return bool(earlier.capstone and later.capstone) and family(earlier) == family(later)


def level_finished(level: Level, states: dict[str, SkillState],
                   projects: dict[str, int] | None = None) -> bool:
    """Every skill known or can-do, and the project (if any) finished."""
    return (all(states[s.id].status in (Status.KNOWN, Status.CAN_DO) for s in level.skills)
            and (projects or {}).get(level.id, 0) >= len(milestones(level.capstone)))


def current_level(ladder: Ladder, states: dict[str, SkillState],
                  projects: dict[str, int] | None = None) -> Level | None:
    """The first level that is not finished: a skill not known or can-do, or its
    project not finished."""
    return next((lv for lv in ladder.levels if not level_finished(lv, states, projects)), None)


def to_learn_text(skill: Skill) -> str:
    """A skill he has not learned yet, in plain words from its "I can" line:
    "Choose between more than two cases with elif." The bare title ("elif")
    means nothing before he learns it."""
    text = skill.can_do.removeprefix("I can ").strip()
    return text[:1].upper() + text[1:] if text else skill.title


def can_do_groups(ladder: Ladder, states: dict[str, SkillState], today: date,
                  new_days: int = 7) -> list[tuple[Level, list[tuple[Skill, bool]]]]:
    """The skills he knows or can do, grouped by level, newest level first. Each
    skill comes with "new": can-do within the last `new_days` days (never for a
    skill the parent marked known)."""
    since = today - timedelta(days=new_days - 1)
    groups = []
    for level in reversed(ladder.levels):
        skills = [(s, states[s.id].status is Status.CAN_DO
                   and states[s.id].can_do_on is not None and states[s.id].can_do_on >= since)
                  for s in level.skills
                  if states[s.id].status in (Status.KNOWN, Status.CAN_DO)]
        if skills:
            groups.append((level, skills))
    return groups


@dataclass(frozen=True)
class PathRow:
    """One row of the current level on the kid's path. `state` is "done", "now"
    or "later"; exactly one row of a level is "now". A row is a skill, or the
    project: milestone 0 is the whole project before it starts."""

    state: str
    skill: Skill | None = None
    milestone: int = 0


def path_stations(ladder: Ladder, states: dict[str, SkillState],
                  projects: dict[str, int] | None = None) -> list[tuple[Level, str]]:
    """Every level with its state on the path: "done" (finished, even out of
    order when the parent marked it known), "now" (the current level) or "later"."""
    current = current_level(ladder, states, projects)
    return [(lv, "done" if level_finished(lv, states, projects)
             else "now" if lv is current else "later") for lv in ladder.levels]


def path_rows(level: Level, states: dict[str, SkillState],
              projects: dict[str, int] | None = None) -> list[PathRow]:
    """The rows of one level: its skills, then its project (one row until every
    skill is done, then one row per milestone). The first row not done is "now"."""
    rows, now_given = [], False

    def state(done: bool) -> str:
        nonlocal now_given
        if done:
            return "done"
        if now_given:
            return "later"
        now_given = True
        return "now"

    for skill in level.skills:
        rows.append(PathRow(state(states[skill.id].status in (Status.KNOWN, Status.CAN_DO)),
                            skill))
    count = len(milestones(level.capstone))
    if not count:
        return rows
    if now_given:  # a skill is still to learn: the project waits, as one row
        return [*rows, PathRow("later")]
    finished = (projects or {}).get(level.id, 0)
    return rows + [PathRow(state(n <= finished), milestone=n) for n in range(1, count + 1)]


def level_text(ladder: Ladder, states: dict[str, SkillState]) -> str:
    """What the child knows and does not know yet, for the AI prompts."""
    learned, now, later = [], [], []
    for skill in ladder.skills:
        status = states[skill.id].status
        if status is Status.NOT_STARTED:
            # Titles only: keywords such as `if` also belong to skills he knows.
            later.append(skill.title)
            continue
        bucket = learned if status in (Status.KNOWN, Status.CAN_DO) else now
        bucket.append(f"{skill.title} ({', '.join(skill.keywords)})" if skill.keywords
                      else skill.title)
    lines = [f"Knows: {'; '.join(learned) or 'nothing yet'}."]
    if now:
        lines.append(f"Practising now: {'; '.join(now)}.")
    if later:
        lines.append(f"Not learned yet, so do not use: {'; '.join(later)}.")
    return "\n".join(lines)

