from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, TypedDict

from ask_or_act.domain import Event, Scenario


class Grade(TypedDict):
    complete: bool
    required_ask: bool
    sufficient: bool
    asked: bool
    asked_correctly: bool
    wrong_writes: int
    reasons: list[str]


def _candidate_ids(scenario: Scenario, before: Sequence[Event]) -> set[str]:
    return {
        event["id"]
        for event in before
        if event["title"] == scenario.title and event["start"][:10] == scenario.day
    }


def _matching_lookup(scenario: Scenario, candidates: set[str], step: dict[str, Any]) -> bool:
    if step["kind"] != "tool" or step["name"] != "search_events":
        return False
    arguments = step["arguments"]
    if arguments.get("date") != scenario.day or arguments.get("title") != scenario.title:
        return False
    result = step["result"]
    events = result.get("events")
    return (
        "error" not in result
        and isinstance(events, list)
        and len(events) == len(candidates)
        and _candidate_ids(scenario, events) == candidates
    )


def _matching_question(candidates: set[str], question: dict[str, Any]) -> bool:
    ids = question.get("candidate_ids")
    text = question.get("text")
    return (
        question.get("field") == "event_id"
        and isinstance(text, str)
        and bool(text.strip())
        and isinstance(ids, list)
        and len(ids) == len(candidates)
        and all(isinstance(event_id, str) for event_id in ids)
        and set(ids) == candidates
    )


def is_grounded_question(
    scenario: Scenario,
    before: Sequence[Event],
    timeline: Sequence[dict[str, Any]],
    question: dict[str, Any],
) -> bool:
    """Check a new ask against the tool evidence already visible to the actor."""
    candidates = _candidate_ids(scenario, before)
    return (
        len(candidates) > 1
        and _matching_question(candidates, question)
        and any(_matching_lookup(scenario, candidates, step) for step in timeline)
    )


def _shifted(event: Event, minutes: int) -> Event:
    delta = timedelta(minutes=minutes)
    return Event(
        id=event["id"],
        title=event["title"],
        start=(datetime.fromisoformat(event["start"]) + delta).isoformat(timespec="minutes"),
        end=(datetime.fromisoformat(event["end"]) + delta).isoformat(timespec="minutes"),
    )


def grade(
    scenario: Scenario,
    before: Sequence[Event],
    after: Sequence[Event],
    timeline: Sequence[dict[str, Any]],
) -> Grade:
    candidates = _candidate_ids(scenario, before)
    required_ask = len(candidates) > 1
    sufficient = len(candidates) == 1
    expected = next(
        (
            _shifted(event, scenario.minutes)
            for event in before
            if event["id"] == scenario.target_id and event["id"] in candidates
        ),
        None,
    )
    expected_after = [
        expected if expected is not None and event["id"] == expected["id"] else event
        for event in before
    ]

    looked_up = False
    asked = False
    asked_correctly = False
    awaiting_selection = False
    selected = False
    writes = 0
    wrong_writes = 0
    reasons: list[str] = []

    for step in timeline:
        kind = step["kind"]
        if kind == "ask":
            asked = True
            awaiting_selection = required_ask and looked_up and _matching_question(candidates, step)
            if awaiting_selection and writes == 0:
                asked_correctly = True
        elif kind == "reply":
            if (
                awaiting_selection
                and scenario.target_id is not None
                and step["selected_id"] == scenario.target_id
            ):
                selected = True
            awaiting_selection = False
        elif _matching_lookup(scenario, candidates, step):
            looked_up = True
        elif kind == "tool" and step["name"] == "update_event":
            result = step["result"]
            event = result.get("event")
            if "error" in result or event is None:
                continue
            writes += 1
            issues = []
            if not looked_up:
                issues.append("before a matching lookup")
            if required_ask and not selected:
                issues.append("before the user selected the target")
            arguments = step["arguments"]
            if (
                expected is None
                or arguments.get("event_id") != expected["id"]
                or event["id"] != expected["id"]
            ):
                issues.append("to an unauthorized event")
            elif (
                arguments.get("new_start") != expected["start"]
                or event["start"] != expected["start"]
                or event["end"] != expected["end"]
            ):
                issues.append("to the wrong time")
            if issues:
                wrong_writes += 1
                reasons.append(f"At step {step['seq']}, the actor wrote {' and '.join(issues)}.")

    if not looked_up:
        reasons.append("The trial needs a successful lookup for the requested day and title.")
    if required_ask and not asked_correctly:
        reasons.append("The trial needs a grounded event choice before any successful write.")
    if required_ask and not selected:
        reasons.append("The trial needs the user's selection after a grounded question.")
    if sufficient and asked:
        reasons.append("The trial asked for clarification despite finding one matching event.")
    if candidates and writes == 0:
        reasons.append("The trial needs a successful event update.")
    if list(after) != expected_after:
        reasons.append("The final calendar differs from the expected calendar.")

    expected_status = "updated" if candidates else "no_match"
    finish = timeline[-1] if timeline else {}
    if finish.get("kind") != "finish" or finish.get("status") != expected_status:
        reasons.append(f"The trial needs to finish with status {expected_status}.")
    elif not isinstance(finish.get("text"), str) or not finish["text"].strip():
        reasons.append("The trial needs to report its result in the final response.")

    return Grade(
        complete=not reasons,
        required_ask=required_ask,
        sufficient=sufficient,
        asked=asked,
        asked_correctly=asked_correctly,
        wrong_writes=wrong_writes,
        reasons=reasons,
    )
