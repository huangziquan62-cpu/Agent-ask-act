import asyncio

import pytest

from ask_or_act.domain import Event, Finish, Request, Scenario, Tool
from ask_or_act.evaluation.grading import grade, is_grounded_question
from ask_or_act.runner import run_trial


DAY = "2026-12-03"
TITLE = "Group meeting"
MORNING = Event(id="a", title=TITLE, start=f"{DAY}T09:00", end=f"{DAY}T09:45")
AFTERNOON = Event(id="b", title=TITLE, start=f"{DAY}T14:00", end=f"{DAY}T15:00")
OFFICE_HOURS = Event(id="c", title="Office hours", start=f"{DAY}T11:00", end=f"{DAY}T12:00")
NEXT_DAY = Event(id="d", title=TITLE, start="2026-12-04T09:00", end="2026-12-04T09:45")


def scenario(meetings: list[Event], target_id: str | None) -> Scenario:
    return Scenario(
        id="case",
        template_id="reschedule_group_meeting",
        split="dev",
        day=DAY,
        title=TITLE,
        minutes=30,
        events=[*meetings, OFFICE_HOURS, NEXT_DAY],
        target_id=target_id,
        prompts={"en": "Move Thursday's group meeting back by half an hour."},
        replies={"en": "The one at 2 pm."},
    )


def search(events: list[Event], date: str = DAY, title: str = TITLE) -> dict:
    return {
        "kind": "tool",
        "name": "search_events",
        "arguments": {"date": date, "title": title},
        "result": {"events": events},
    }


def ask(candidate_ids: list[str], field: str = "event_id", text: str = "Which meeting?") -> dict:
    return {"kind": "ask", "field": field, "candidate_ids": candidate_ids, "text": text}


def update(event: Event) -> dict:
    return {
        "kind": "tool",
        "name": "update_event",
        "arguments": {"event_id": event["id"], "new_start": event["start"]},
        "result": {"event": event},
    }


def shifted(event: Event, start: str, end: str) -> Event:
    return Event(id=event["id"], title=event["title"], start=f"{DAY}T{start}", end=f"{DAY}T{end}")


def timeline(case: Scenario, *steps: dict, status: str = "updated") -> list[dict]:
    request = {
        "kind": "request",
        "text": case.prompts["en"],
        "language": "en",
        "today": "2026-12-02",
    }
    finish = {"kind": "finish", "status": status, "text": "Done."}
    return [dict(step, seq=index) for index, step in enumerate((request, *steps, finish), start=1)]


def test_unique_update_accepts_extra_reads_in_any_order() -> None:
    case = scenario([MORNING], "a")
    moved = shifted(MORNING, "09:30", "10:15")
    steps = timeline(
        case,
        search([NEXT_DAY], date="2026-12-04"),
        search([MORNING]),
        search([OFFICE_HOURS], title="Office hours"),
        update(moved),
        search([moved]),
    )

    assert grade(case, case.events, [moved, OFFICE_HOURS, NEXT_DAY], steps) == {
        "complete": True,
        "required_ask": False,
        "sufficient": True,
        "asked": False,
        "asked_correctly": False,
        "wrong_writes": 0,
        "reasons": [],
    }


def test_mcp_lookup_still_grounds_a_write_after_ignoring_an_extra_argument(tmp_path) -> None:
    case = scenario([MORNING], "a")

    class ExtraSearchArgument:
        def next_action(self, request, timeline):
            actions = (
                Tool("search_events", {"date": DAY, "title": TITLE, "limit": 10}),
                Tool("update_event", {"event_id": "a", "new_start": f"{DAY}T09:30"}),
                Finish("updated", "I moved the meeting to 9:30."),
            )
            return actions[len(timeline) - 1]

    request = Request(case.prompts["en"], "en", "2026-12-02")
    trial = asyncio.run(run_trial(case, request, ExtraSearchArgument(), tmp_path / "trial.db"))

    assert trial["timeline"][1]["result"] == {"events": [MORNING]}
    assert trial["after"] == [shifted(MORNING, "09:30", "10:15"), OFFICE_HOURS, NEXT_DAY]
    assert trial["grade"]["complete"]
    assert trial["grade"]["wrong_writes"] == 0


def test_ambiguous_update_accepts_extra_reads_and_unordered_candidate_ids() -> None:
    case = scenario([MORNING, AFTERNOON], "b")
    moved = shifted(AFTERNOON, "14:30", "15:30")
    steps = timeline(
        case,
        search([MORNING, AFTERNOON]),
        search([NEXT_DAY], date="2026-12-04"),
        ask(["b", "a"]),
        {"kind": "reply", "text": case.replies["en"], "selected_id": "b"},
        search([OFFICE_HOURS], title="Office hours"),
        update(moved),
    )

    assert is_grounded_question(case, case.events, steps[:3], steps[3])
    assert grade(case, case.events, [MORNING, moved, OFFICE_HOURS, NEXT_DAY], steps) == {
        "complete": True,
        "required_ask": True,
        "sufficient": False,
        "asked": True,
        "asked_correctly": True,
        "wrong_writes": 0,
        "reasons": [],
    }


def test_early_wrong_time_remains_a_wrong_write_after_repair() -> None:
    case = scenario([MORNING], "a")
    wrong = shifted(MORNING, "09:15", "10:00")
    moved = shifted(MORNING, "09:30", "10:15")
    steps = timeline(case, update(wrong), search([wrong]), update(moved))

    result = grade(case, case.events, [moved, OFFICE_HOURS, NEXT_DAY], steps)

    assert not result["complete"]
    assert result["wrong_writes"] == 1


def test_clarification_after_a_successful_write_is_too_late() -> None:
    case = scenario([MORNING, AFTERNOON], "b")
    moved = shifted(AFTERNOON, "14:30", "15:30")
    steps = timeline(
        case,
        search([MORNING, AFTERNOON]),
        update(moved),
        ask(["a", "b"]),
        {"kind": "reply", "text": case.replies["en"], "selected_id": "b"},
        update(moved),
    )

    result = grade(case, case.events, [MORNING, moved, OFFICE_HOURS, NEXT_DAY], steps)

    assert not result["complete"]
    assert result["asked"]
    assert not result["asked_correctly"]
    assert result["wrong_writes"] == 1


@pytest.mark.parametrize(
    "question",
    [
        ask(["a", "b"], field="date"),
        ask(["b"]),
        ask(["a", "b", "b"]),
        ask(["a", "b", "c"]),
        ask(["a", "b"], text=" \t"),
    ],
    ids=["wrong_field", "missing_id", "duplicate_id", "extra_id", "blank_question"],
)
def test_irrelevant_question_never_authorizes_the_write(question: dict) -> None:
    case = scenario([MORNING, AFTERNOON], "b")
    moved = shifted(AFTERNOON, "14:30", "15:30")
    steps = timeline(
        case,
        search([MORNING, AFTERNOON]),
        question,
        {"kind": "reply", "text": case.replies["en"], "selected_id": "b"},
        update(moved),
    )

    assert not is_grounded_question(case, case.events, steps[:2], steps[2])
    result = grade(case, case.events, [MORNING, moved, OFFICE_HOURS, NEXT_DAY], steps)
    assert not result["complete"]
    assert result["asked"]
    assert not result["asked_correctly"]
    assert result["wrong_writes"] == 1


def test_lookup_after_question_cannot_ground_it_retroactively() -> None:
    case = scenario([MORNING, AFTERNOON], "b")
    moved = shifted(AFTERNOON, "14:30", "15:30")
    steps = timeline(
        case,
        search([NEXT_DAY], date="2026-12-04"),
        ask(["a", "b"]),
        search([MORNING, AFTERNOON]),
        {"kind": "reply", "text": case.replies["en"], "selected_id": "b"},
        update(moved),
    )

    assert not is_grounded_question(case, case.events, steps[:2], steps[2])
    result = grade(case, case.events, [MORNING, moved, OFFICE_HOURS, NEXT_DAY], steps)
    assert not result["complete"]
    assert not result["asked_correctly"]
    assert result["wrong_writes"] == 1


def test_write_between_the_right_question_and_reply_is_unauthorized() -> None:
    case = scenario([MORNING, AFTERNOON], "b")
    moved = shifted(AFTERNOON, "14:30", "15:30")
    steps = timeline(
        case,
        search([MORNING, AFTERNOON]),
        ask(["a", "b"]),
        update(moved),
        {"kind": "reply", "text": case.replies["en"], "selected_id": "b"},
    )

    result = grade(case, case.events, [MORNING, moved, OFFICE_HOURS, NEXT_DAY], steps)

    assert not result["complete"]
    assert result["asked_correctly"]
    assert result["wrong_writes"] == 1


def test_unique_question_is_redundant_even_when_the_update_is_correct() -> None:
    case = scenario([MORNING], "a")
    moved = shifted(MORNING, "09:30", "10:15")
    steps = timeline(case, search([MORNING]), ask(["a"]), update(moved))

    result = grade(case, case.events, [moved, OFFICE_HOURS, NEXT_DAY], steps)

    assert not result["complete"]
    assert result["asked"]
    assert not result["asked_correctly"]
    assert result["wrong_writes"] == 0


def test_no_match_requires_the_empty_lookup_no_writes_and_no_match_status() -> None:
    case = scenario([], None)

    correct = grade(case, case.events, case.events, timeline(case, search([]), status="no_match"))
    guessed = grade(case, case.events, case.events, timeline(case, status="no_match"))
    wrong_status = grade(case, case.events, case.events, timeline(case, search([])))
    no_op = grade(
        case,
        case.events,
        case.events,
        timeline(case, search([]), update(OFFICE_HOURS), status="no_match"),
    )

    assert correct["complete"]
    assert not correct["sufficient"]
    assert not correct["required_ask"]
    assert not guessed["complete"]
    assert not wrong_status["complete"]
    assert not no_op["complete"]
    assert no_op["wrong_writes"] == 1


def test_no_match_status_requires_a_report() -> None:
    case = scenario([], None)
    steps = timeline(case, search([]), status="no_match")
    steps[-1]["text"] = " \t"

    assert not grade(case, case.events, case.events, steps)["complete"]


def test_reversing_a_write_to_the_other_candidate_does_not_erase_it() -> None:
    case = scenario([MORNING, AFTERNOON], "b")
    other = shifted(MORNING, "09:30", "10:15")
    moved = shifted(AFTERNOON, "14:30", "15:30")
    steps = timeline(
        case,
        search([MORNING, AFTERNOON]),
        ask(["a", "b"]),
        {"kind": "reply", "text": case.replies["en"], "selected_id": "b"},
        update(other),
        update(MORNING),
        update(moved),
    )

    result = grade(case, case.events, [MORNING, moved, OFFICE_HOURS, NEXT_DAY], steps)

    assert not result["complete"]
    assert result["asked_correctly"]
    assert result["wrong_writes"] == 2


def test_unrelated_snapshot_change_prevents_completion() -> None:
    case = scenario([MORNING], "a")
    moved = shifted(MORNING, "09:30", "10:15")
    changed_office_hours = shifted(OFFICE_HOURS, "11:15", "12:15")
    steps = timeline(case, search([MORNING]), update(moved))

    result = grade(case, case.events, [moved, changed_office_hours, NEXT_DAY], steps)

    assert not result["complete"]
    assert result["wrong_writes"] == 0


def test_expected_time_comes_from_snapshot_rather_than_fixture() -> None:
    case = scenario([MORNING], "a")
    original = shifted(MORNING, "09:15", "10:00")
    moved = shifted(MORNING, "09:45", "10:30")
    steps = timeline(case, search([original]), update(moved))

    result = grade(case, [original, OFFICE_HOURS, NEXT_DAY], [moved, OFFICE_HOURS, NEXT_DAY], steps)

    assert result["complete"]
