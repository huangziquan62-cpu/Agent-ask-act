import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from importlib.resources import files

from .domain import Event, Scenario


@dataclass(frozen=True)
class Suite:
    sha256: str
    today: str
    timezone: str
    scenarios: list[Scenario]


def load_suite() -> Suite:
    raw = files("ask_or_act").joinpath("data", "calendar_v1.json").read_bytes()
    data = json.loads(raw)
    events = {event["id"]: event for event in data["events"]}
    scenarios = [
        Scenario(
            id=row["id"],
            template_id=data["template_id"],
            split=data["split"],
            day=data["day"],
            title=data["title"],
            minutes=data["minutes"],
            events=[events[event_id] for event_id in row["event_ids"]],
            target_id=row["target_id"],
            prompts=data["prompts"],
            replies=row.get("replies", {}),
        )
        for row in data["scenarios"]
    ]
    return Suite(hashlib.sha256(raw).hexdigest(), data["today"], data["timezone"], scenarios)


def load_benchmark() -> Suite:
    raw = files("ask_or_act").joinpath("data", "calendar_benchmark_v1.json").read_bytes()
    data = json.loads(raw)
    if data["version"] != 1:
        raise ValueError("Unsupported calendar benchmark version")

    scenarios = [
        _load_benchmark_scenario(template["id"], template["split"], row)
        for template in data["templates"]
        for row in template["scenarios"]
    ]
    if len({scenario.id for scenario in scenarios}) != len(scenarios):
        raise ValueError("Duplicate calendar scenario ID")
    return Suite(hashlib.sha256(raw).hexdigest(), data["today"], data["timezone"], scenarios)


def _load_benchmark_scenario(template_id: str, split: str, row: dict) -> Scenario:
    scenario_id = row["id"]
    day = date.fromisoformat(row["day"])
    title = row["title"]
    events: list[Event] = row["events"]
    if day.isoformat() != row["day"] or len({event["id"] for event in events}) != len(events):
        raise ValueError(f"{scenario_id}: invalid search date or duplicate event ID")

    matches = [
        event for event in events if event["title"] == title and event["start"][:10] == row["day"]
    ]
    target_id = row["target_id"]
    target = next((event for event in matches if event["id"] == target_id), None)
    if target is None and (matches or target_id is not None):
        raise ValueError(f"{scenario_id}: invalid target for the search results")

    prompts = row["prompts"]
    if set(prompts) != {"en", "zh"} or not all(title and title in text for text in prompts.values()):
        raise ValueError(f"{scenario_id}: both prompts must include the calendar title")

    replies = row.get("replies", {})
    reply_languages = {"en", "zh"} if len(matches) > 1 else set()
    if set(replies) != reply_languages or not all(text.strip() for text in replies.values()):
        raise ValueError(f"{scenario_id}: invalid clarification replies")

    if template_id == "set_start_clock_time":
        desired_time = time.fromisoformat(row["start_time"])
        if (
            desired_time.tzinfo is not None
            or desired_time.isoformat(timespec="minutes") != row["start_time"]
            or any(event["start"][11:] == row["start_time"] for event in matches)
        ):
            raise ValueError(f"{scenario_id}: invalid or unchanged start time")
        minutes = 0
        if target is not None:
            move = datetime.combine(day, desired_time) - datetime.fromisoformat(target["start"])
            minutes = move // timedelta(minutes=1)
    else:
        minutes = row["offset_minutes"]
        if type(minutes) is not int or not (
            (template_id == "shift_later_by_duration" and 0 < minutes < 1440)
            or (template_id == "shift_earlier_by_duration" and -1440 < minutes < 0)
            or (template_id == "move_to_same_time_next_day" and minutes == 1440)
        ):
            raise ValueError(f"{scenario_id}: invalid offset for {template_id}")

    return Scenario(
        id=scenario_id,
        template_id=template_id,
        split=split,
        day=row["day"],
        title=title,
        minutes=minutes,
        events=events,
        target_id=target_id,
        prompts=prompts,
        replies=replies,
    )
