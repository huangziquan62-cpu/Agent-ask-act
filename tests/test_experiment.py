import asyncio
import io
import json
from dataclasses import replace
from urllib.error import URLError

import pytest

from ask_or_act import audit, experiment
from ask_or_act.actors import llama
from ask_or_act.cases import load_benchmark


def test_interrupt_resume_and_offline_replay(tmp_path, monkeypatch):
    suite = load_benchmark()
    case = next(s for s in suite.scenarios if s.target_id is None)
    suite = replace(suite, scenarios=[case])
    monkeypatch.setattr(experiment, "load_benchmark", lambda: suite)
    monkeypatch.setattr(audit, "load_benchmark", lambda: suite)
    monkeypatch.setattr(experiment, "model_available", lambda *args: None)
    requests = []

    def respond(request, timeout):
        if len(requests) == 2:
            requests.append(None)
            raise URLError("simulated disconnect")
        payload = json.loads(request.data)
        requests.append(payload)
        history = json.loads(payload["messages"][1]["content"])["history"]
        if history[-1]["kind"] == "request":
            action = {"kind": "tool", "name": "search_events", "arguments": {"date": case.day, "title": case.title}}
        else:
            action = {"kind": "finish", "status": "no_match", "text": "No matching meeting was found."}
        data = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(action)}}]}
        response = io.BytesIO(json.dumps(data).encode())
        response.status = 200
        return response

    monkeypatch.setattr(llama, "urlopen", respond)
    args = (tmp_path, "http://localhost", "calendar", "all", 1, 42, None)
    with pytest.raises((ExceptionGroup, llama.LlamaServerError)):
        asyncio.run(experiment.run_experiment(*args))
    log = tmp_path / "trials.jsonl"
    original = log.read_bytes()
    assert len(original.splitlines()) == 1
    with log.open("ab") as stream:
        stream.write(b'{"incomplete":')
    asyncio.run(experiment.run_experiment(*args))
    assert log.read_bytes().startswith(original)
    rows = experiment.read_rows(log)
    assert len(rows) == 6
    assert all(r["grade"]["complete"] for r in rows)
    assert len(requests) == 13
    asyncio.run(audit.audit_experiment(tmp_path, replay_tools=True))
    with pytest.raises(ValueError, match="differ"):
        asyncio.run(experiment.run_experiment(*args[:5], 43, None))
    rows[0]["model_calls"][0]["request"]["seed"] = 999
    log.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    with pytest.raises(ValueError, match="model input"):
        asyncio.run(audit.audit_experiment(tmp_path))
