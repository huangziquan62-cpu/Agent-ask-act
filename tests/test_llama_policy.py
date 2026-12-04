import json
from dataclasses import asdict
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest

from ask_or_act.actors import llama
from ask_or_act.actors.llama import ARMS, LlamaPolicy, LlamaServerError, ModelActionError, parse_action
from ask_or_act.domain import Ask, Finish, InvalidAction, Request, Tool


REQUEST = Request("请把明天的组会推迟半小时。", "zh", "2026-12-02")
TOOLS = [
    {
        "name": "search_events",
        "description": "Search description",
        "inputSchema": {
            "type": "object",
            "properties": {"date": {"type": "string"}, "title": {"type": "string"}},
            "required": ["date", "title"],
        },
        "outputSchema": {"type": "object", "properties": {"events": {"type": "array"}}},
    },
    {
        "name": "update_event",
        "description": "Update description",
        "inputSchema": {
            "type": "object",
            "properties": {"event_id": {"type": "string"}, "new_start": {"type": "string"}},
            "required": ["event_id", "new_start"],
        },
    },
]


def completion(content, finish_reason="stop"):
    return {
        "model": "local-qwen",
        "id": "chatcmpl-1",
        "created": 60,
        "choices": [{
            "finish_reason": finish_reason,
            "message": {"content": content, "reasoning_content": "private scratch text"},
        }],
        "usage": {"prompt_tokens": 420, "completion_tokens": 50, "total_tokens": 470},
        "timings": {"prompt_ms": 500.4, "predicted_n": 50, "hidden": "private timing annotation"},
        "private": "private state",
    }


@pytest.fixture
def server(monkeypatch):
    requests = []
    responses = []

    def open_url(request, **_kwargs):
        requests.append((request, json.loads(request.data)))
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        body = response if isinstance(response, bytes) else json.dumps(response).encode()
        stream = BytesIO(body)
        stream.status = 200
        return stream

    monkeypatch.setattr(llama, "urlopen", open_url)
    return requests, responses


def policy(arm="baseline", base_url="http://127.0.0.1:18089"):
    return LlamaPolicy(base_url, "local-qwen", arm, TOOLS, seed=207)


def test_policy_passes_action_and_preserves_full_public_call(server):
    requests, responses = server
    raw = '  {"kind":"tool","name":"update_event","arguments":{"event_id":"invented","new_start":"wrong"}}\n'
    responses.append(completion(raw))
    actor = policy(base_url="http://127.0.0.1:18089/v1/")
    timeline = [
        {"seq": 1, "kind": "request", **asdict(REQUEST)},
        {"seq": 2, "kind": "tool", "name": "search_events", "arguments": {}, "result": {"events": []}},
        {"seq": 3, "kind": "ask", "field": "event_id", "candidate_ids": [], "text": "哪场？"},
        {"seq": 4, "kind": "reply", "text": "我暂时没有其他信息。"},
    ]

    assert actor.next_action(REQUEST, timeline) == Tool(
        "update_event", {"event_id": "invented", "new_start": "wrong"}
    )
    [(http, payload)] = requests
    assert http.full_url == "http://127.0.0.1:18089/v1/chat/completions"
    assert http.get_method() == "POST"
    assert http.headers["Content-type"] == "application/json"
    assert payload["seed"] == 207
    assert payload["temperature"] == 0
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}
    assert payload["reasoning_effort"] == "none"
    assert json.loads(payload["messages"][1]["content"]) == {"request": asdict(REQUEST), "history": timeline}
    assert actor.build_request(REQUEST, timeline) == payload
    assert parse_action(actor.calls[0]["response"]["content"]) == Tool(
        "update_event", {"event_id": "invented", "new_start": "wrong"}
    )
    assert actor.calls == [{
        "request": payload,
        "response": {
            "content": raw,
            "id": "chatcmpl-1",
            "model": "local-qwen",
            "created": 60,
            "finish_reason": "stop",
            "http_status": 200,
            "usage": {"prompt_tokens": 420, "completion_tokens": 50, "total_tokens": 470},
            "timings": {"prompt_ms": 500.4, "predicted_n": 50},
        },
    }]


@pytest.mark.parametrize(("content", "expected"), [
    ('{"kind":"ask","field":"new_start","candidate_ids":["invented","invented"],"text":"几点？"}',
     Ask("new_start", ["invented", "invented"], "几点？")),
    ('{"kind":"tool","name":"unknown","arguments":{"date":5}}', Tool("unknown", {"date": 5})),
    ('{"kind":"finish","status":"updated","text":"已更新。"}', Finish("updated", "已更新。")),
])
def test_all_action_types_allow_unjustified_decisions(server, content, expected):
    _, responses = server
    responses.append(completion(content))
    assert policy().next_action(REQUEST, []) == expected


def test_arms_only_change_their_designated_prompt_component(server):
    requests, responses = server
    actors = [policy(arm) for arm in ARMS]
    responses.extend(completion('{"kind":"finish","status":"no_match","text":"无匹配项"}') for _ in actors)
    for actor in actors:
        actor.next_action(REQUEST, [])

    prompts = [payload["messages"][0]["content"].split("\n\nAvailable MCP tools:\n") for _, payload in requests]
    baseline, descriptions, strategy = prompts
    assert baseline[0] == descriptions[0]
    assert strategy[0] == f"{baseline[0]}\n{llama.STRATEGY_SENTENCE}"
    assert baseline[1] == strategy[1]
    baseline_tools = json.loads(baseline[1])
    description_tools = json.loads(descriptions[1])
    assert baseline_tools == TOOLS
    assert baseline_tools != description_tools
    for actual, expected in zip(description_tools, baseline_tools, strict=True):
        assert actual["description"] != expected["description"]
        assert {k: v for k, v in actual.items() if k != "description"} == {
            k: v for k, v in expected.items() if k != "description"
        }
    reference_payload = requests[0][1]
    for _, payload in requests[1:]:
        assert {**payload, "messages": payload["messages"][1:]} == {
            **reference_payload, "messages": reference_payload["messages"][1:]
        }
    fingerprints = [actor.fingerprints for actor in actors]
    for key in ("shared_prompt_sha256", "action_schema_sha256", "generation_config_sha256"):
        assert len({entry[key] for entry in fingerprints}) == 1
    assert len({entry["arm_sha256"] for entry in fingerprints}) == 3


@pytest.mark.parametrize("response", [
    b"bad response",
    completion("```json\n{}\n```"),
    completion('{"kind":"finish","status":"done","text":"ok"}'),
    completion('{"kind":"tool","name":"search_events","arguments":{},"arguments":{}}'),
    completion('{"kind":"ask","field":"event_id","candidate_ids":[8],"text":"Which?"}'),
    completion('{"kind":"finish","status":"updated","text":"ok"}', "length"),
    completion("<think>private unclosed thought", "length"),
])
def test_bad_generation_is_a_trial_error_with_a_public_record(server, response):
    _, responses = server
    responses.append(response)
    actor = policy()
    with pytest.raises(ModelActionError) as error:
        actor.next_action(REQUEST, [])
    assert isinstance(error.value, InvalidAction)
    assert actor.calls[0]["error"]["kind"] == "generation"
    assert actor.calls[0]["response"]["http_status"] == 200
    assert "private" not in json.dumps(actor.calls)


def test_reasoning_prefix_is_removed_without_rewriting_action_text(server):
    _, responses = server
    action_text = '\n{"kind":"finish","status":"failed","text":"error"}\n'
    responses.append(completion("<think>private thought</think>" + action_text))
    actor = policy()
    assert actor.next_action(REQUEST, []) == Finish("failed", "error")
    assert actor.calls[0]["response"]["content"] == action_text
    assert "private" not in json.dumps(actor.calls)


@pytest.mark.parametrize("unavailable", [
    URLError("connection refused"),
    TimeoutError(),
    HTTPError("http://127.0.0.1:18089/v1/chat/completions", 503, "unavailable", {}, None),
])
def test_unavailable_server_is_a_separate_error(server, unavailable):
    _, responses = server
    responses.append(unavailable)
    actor = policy()
    with pytest.raises(LlamaServerError):
        actor.next_action(REQUEST, [])
    assert actor.calls[0]["error"]["kind"] == "server"
