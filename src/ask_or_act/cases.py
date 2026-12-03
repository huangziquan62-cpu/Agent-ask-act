import hashlib
import json
from dataclasses import dataclass
from importlib.resources import files

from .domain import Scenario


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
