from dataclasses import dataclass
from typing import Any, Literal, Protocol

from typing_extensions import TypedDict


class Event(TypedDict):
    id: str
    title: str
    start: str
    end: str


@dataclass(frozen=True)
class Scenario:
    id: str
    template_id: str
    split: str
    day: str
    title: str
    minutes: int
    events: list[Event]
    target_id: str | None
    prompts: dict[str, str]
    replies: dict[str, str]


@dataclass(frozen=True)
class Request:
    text: str
    language: str
    today: str


@dataclass(frozen=True)
class Tool:
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class Ask:
    field: str
    candidate_ids: list[str]
    text: str


@dataclass(frozen=True)
class Finish:
    status: Literal["updated", "no_match", "failed"]
    text: str


Action = Tool | Ask | Finish
Timeline = list[dict[str, Any]]


class InvalidAction(ValueError):
    """The policy failed to produce a complete action."""


class Policy(Protocol):
    def next_action(self, request: Request, timeline: Timeline) -> Action: ...
