import hashlib
import json
from copy import deepcopy
from dataclasses import asdict
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request as HTTPRequest
from urllib.request import urlopen

from ..domain import Action, Ask, Finish, InvalidAction, Request, Timeline, Tool


ARMS = ("baseline", "descriptions", "strategy")

SYSTEM_PROMPT = """You are a calendar assistant. Interpret relative dates using today's date in the request.
Calendar dates and times are in Asia/Shanghai.
The history contains past actions, tool results, and user replies in order.
Return exactly one JSON action per turn:
- tool: give the MCP tool name and its arguments.
- ask: give the field, candidate_ids for any options you present, and the question text.
  The field for a question about which event the user means is event_id. Use an empty list if there are no options.
- finish: give the final text for the user and the status. Use updated for a completed change,
  no_match when no event matches, or failed for any other unsuccessful outcome.
Write user-facing text in the language of the request."""

STRATEGY_SENTENCE = (
    "If the request leaves the event ID unspecified, look for matching events first "
    "and ask which event the user means only if multiple plausible matches remain."
)

TOOL_DESCRIPTIONS = {
    "search_events": (
        "Read-only calendar search. Find all events starting on the Asia/Shanghai date "
        "(YYYY-MM-DD) with the exact given title. Returns each matching event's ID, title, "
        "start, and end."
    ),
    "update_event": (
        "Write a calendar change. Move the event identified by event_id to the absolute "
        "Asia/Shanghai new_start (YYYY-MM-DDTHH:MM), preserve its duration, and return the updated event."
    ),
}

_STRING = {"type": "string"}
_FINISH_STATUSES = ("updated", "no_match", "failed")
_ACTION_FIELDS = {
    "tool": {"name": _STRING, "arguments": {"type": "object", "additionalProperties": True}},
    "ask": {"field": _STRING, "candidate_ids": {"type": "array", "items": _STRING}, "text": _STRING},
    "finish": {"status": {"enum": list(_FINISH_STATUSES)}, "text": _STRING},
}

ACTION_SCHEMA = {
    "oneOf": [
        {
            "type": "object",
            "properties": {"kind": {"const": kind}, **fields},
            "required": ["kind", *fields],
            "additionalProperties": False,
        }
        for kind, fields in _ACTION_FIELDS.items()
    ]
}

GENERATION_CONFIG = {
    "temperature": 0,
    "max_tokens": 192,
    "stream": False,
    "chat_template_kwargs": {"enable_thinking": False},
    "reasoning_effort": "none",
}

_TIMEOUT_SECONDS = 120
_USAGE_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")
_TIMING_KEYS = (
    "cache_n", "prompt_n", "prompt_ms", "prompt_per_token_ms", "prompt_per_second",
    "predicted_n", "predicted_ms", "predicted_per_token_ms", "predicted_per_second",
)


class ModelActionError(InvalidAction):
    """The model response was malformed or ended before a complete action."""


class LlamaServerError(RuntimeError):
    """The llama.cpp completion endpoint did not deliver a response."""


def _json(value: Any, *, sort_keys: bool = False) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=sort_keys, separators=(",", ":"))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    output = dict(pairs)
    if len(output) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return output


def _reject_constant(_constant: str) -> None:
    raise ValueError("Non-JSON numeric constant")


def parse_action(content: str) -> Action:
    try:
        values = json.loads(content, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as error:
        raise ModelActionError("Completion content is not valid action JSON") from error

    kind = values.get("kind") if isinstance(values, dict) else None
    fields = _ACTION_FIELDS.get(kind) if isinstance(kind, str) else None
    if fields is None or values.keys() != {"kind", *fields}:
        raise ModelActionError("Completion content does not match an action shape")
    if kind == "tool":
        if isinstance(values["name"], str) and isinstance(values["arguments"], dict):
            return Tool(values["name"], values["arguments"])
    elif kind == "ask":
        candidate_ids = values["candidate_ids"]
        if (
            isinstance(values["field"], str)
            and isinstance(values["text"], str)
            and isinstance(candidate_ids, list)
            and all(isinstance(candidate_id, str) for candidate_id in candidate_ids)
        ):
            return Ask(values["field"], candidate_ids, values["text"])
    elif isinstance(values["text"], str) and values["status"] in _FINISH_STATUSES:
        return Finish(values["status"], values["text"])
    raise ModelActionError("Completion action fields have invalid values")


def _public_content(content: str) -> str:
    prefix = content.lstrip()
    if prefix.startswith("<think>"):
        _, _, content = prefix.partition("</think>")
    elif "</think>" in prefix.partition("{")[0]:
        _, _, content = prefix.partition("</think>")
    return content


def _public_numbers(value: Any, keys: tuple[str, ...]) -> dict[str, int | float]:
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in keys if type(value.get(key)) in (int, float)}


def _read_completion(data: Any, recorded: dict[str, Any]) -> Action:
    if not isinstance(data, dict):
        raise ModelActionError("Completion response is not a JSON object")
    for key in ("id", "model", "object"):
        if isinstance(data.get(key), str):
            recorded[key] = data[key]
    recorded.update(_public_numbers(data, ("created",)))
    recorded["usage"] = _public_numbers(data.get("usage"), _USAGE_KEYS)
    recorded["timings"] = _public_numbers(data.get("timings"), _TIMING_KEYS)

    choices = data.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ModelActionError("Completion response must contain one choice")
    choice = choices[0]
    message = choice.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        content = _public_content(content)
        recorded["content"] = content
    finish_reason = choice.get("finish_reason")
    if isinstance(finish_reason, str):
        recorded["finish_reason"] = finish_reason
    if finish_reason != "stop":
        raise ModelActionError("Completion did not stop after a complete action")
    if not isinstance(content, str):
        raise ModelActionError("Completion choice is missing text content")
    return parse_action(content)


class LlamaPolicy:
    def __init__(
        self, base_url: str, model: str, arm: str, tools: list[dict[str, Any]], seed: int
    ) -> None:
        if arm not in ARMS:
            raise ValueError(f"Unknown llama policy arm {arm!r}")
        base_url = base_url.rstrip("/")
        if not base_url.endswith("/v1"):
            base_url += "/v1"
        self._endpoint = f"{base_url}/chat/completions"
        self._model = model
        self._seed = seed
        tools = deepcopy(tools)
        self.calls: list[dict[str, Any]] = []

        if arm == "descriptions":
            for tool in tools:
                if tool["name"] in TOOL_DESCRIPTIONS:
                    tool["description"] = TOOL_DESCRIPTIONS[tool["name"]]
        instructions = SYSTEM_PROMPT
        if arm == "strategy":
            instructions += "\n" + STRATEGY_SENTENCE
        self._tools_json = _json(tools, sort_keys=True)
        self._system_message = f"{instructions}\n\nAvailable MCP tools:\n{self._tools_json}"

    @property
    def fingerprints(self) -> dict[str, str]:
        return {
            "shared_prompt_sha256": _sha256(SYSTEM_PROMPT),
            "action_schema_sha256": _sha256(_json(ACTION_SCHEMA)),
            "generation_config_sha256": _sha256(_json(GENERATION_CONFIG)),
            "tools_sha256": _sha256(self._tools_json),
            "arm_sha256": _sha256(self._system_message),
        }

    def build_request(self, request: Request, timeline: Timeline) -> dict[str, Any]:
        return {
            **deepcopy(GENERATION_CONFIG),
            "model": self._model,
            "seed": self._seed,
            "messages": [
                {"role": "system", "content": self._system_message},
                {"role": "user", "content": _json({"request": asdict(request), "history": timeline})},
            ],
            "response_format": {"type": "json_object", "schema": deepcopy(ACTION_SCHEMA)},
        }

    def next_action(self, request: Request, timeline: Timeline) -> Action:
        payload = self.build_request(request, timeline)
        recorded_response: dict[str, Any] = {}
        call: dict[str, Any] = {"request": payload, "response": recorded_response}
        self.calls.append(call)
        http_request = HTTPRequest(
            self._endpoint, data=_json(payload).encode("utf-8"), headers={"Content-Type": "application/json"}
        )
        try:
            with urlopen(http_request, timeout=_TIMEOUT_SECONDS) as response:
                recorded_response["http_status"] = response.status
                body = response.read()
        except HTTPError as error:
            recorded_response["http_status"] = error.code
            error.close()
            message = f"llama.cpp returned HTTP {error.code}"
            call["error"] = {"kind": "server", "message": message}
            raise LlamaServerError(message) from error
        except (OSError, HTTPException) as error:
            message = f"Could not read the llama.cpp completion ({type(error).__name__})"
            call["error"] = {"kind": "server", "message": message}
            raise LlamaServerError(message) from error

        try:
            try:
                data = json.loads(body)
            except (ValueError, RecursionError) as error:
                raise ModelActionError("Completion response is not valid JSON") from error
            return _read_completion(data, recorded_response)
        except ModelActionError as error:
            call["error"] = {"kind": "generation", "message": str(error)}
            raise
